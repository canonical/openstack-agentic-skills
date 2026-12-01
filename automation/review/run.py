"""Report-only CI adapter for the shared packet-only review engine."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import subprocess
import signal
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'reviewskill/engine/tools'))
import review_runner as runner
from artifacts import private_directory, write_private
from routing_policy import visibility

MAX_REPORT_BYTES = 128 * 1024


class ReportTooLarge(ValueError):
    pass


class PartialRerunNotSupported(ValueError):
    pass


def require_current_preparation():
    current = os.environ.get('GITHUB_RUN_ATTEMPT', '')
    prepared = os.environ.get('REVIEW_PREPARATION_ATTEMPT', '')
    if not re.fullmatch(r'[1-9][0-9]*', current) or current != prepared:
        raise PartialRerunNotSupported('Preparation must run in the current workflow attempt')


def target(repository, number, head, profile):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
        raise ValueError('Expected an OWNER/REPO repository')
    if any(part in {'.', '..'} for part in repository.split('/')):
        raise ValueError('Invalid repository')
    if not re.fullmatch(r'[1-9][0-9]*', number):
        raise ValueError('Expected a positive PR number')
    if not re.fullmatch(r'[0-9a-f]{40}', head):
        raise ValueError('Expected a full lowercase head SHA')
    if profile != 'public-default':
        raise ValueError('Only the public-default profile is supported')
    return f'https://github.com/{repository}/pull/{number}'


def preflight(url, head):
    info = runner.metadata(url)
    if visibility(info) != 'public':
        raise runner.ReviewRefused('pr_visibility_rejected',
                                  'CI review requires affirmatively public base and head repositories')
    if info['head']['sha'] != head:
        raise runner.ReviewRefused('pr_head_changed', 'PR head does not match the requested revision')


def execute(repository, number, head, profile, report, check_only=False):
    url = target(repository, number, head, profile)
    preflight(url, head)
    if check_only:
        return 0
    if not os.environ.get('OPENROUTER_API_KEY'):
        raise runner.ReviewRefused('provider_credentials_missing', 'OPENROUTER_API_KEY is required')
    # The model needs only provider credentials. The public evidence collector
    # uses anonymous GitHub access; no repository token reaches its subprocesses.
    allowed = {'PATH', 'LANG', 'LC_ALL', 'TMPDIR', 'OPENROUTER_API_KEY',
               'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
               'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy',
               'SSL_CERT_FILE', 'SSL_CERT_DIR', 'REQUESTS_CA_BUNDLE', 'NODE_EXTRA_CA_CERTS'}
    previous = os.environ.copy()
    try:
        os.environ.clear()
        os.environ.update({k: v for k, v in previous.items() if k in allowed})
        with tempfile.TemporaryDirectory(prefix='public-review-') as directory:
            home = Path(directory) / 'home'
            private_directory(home)
            os.environ['HOME'] = str(home)
            for kind in ('CONFIG', 'DATA', 'CACHE', 'STATE'):
                os.environ[f'XDG_{kind}_HOME'] = str(home / kind.lower())
            results, checked = runner.review_pr(url, Path(directory) / 'evidence',
                                               public_only=True, expected_head=head, isolated=True,
                                               structured_output=True)
            complete = (checked.get('unchanged') is True
                        and checked.get('comparison_unchanged') is True and len(results) == len(runner.ROLES)
                        and {r['personality'] for r in results} == set(runner.ROLES)
                        and all(r['status'] == 'valid' for r in results))
            roles = []
            for result in results:
                role = {key: result[key] for key in ('personality', 'model', 'status')}
                if result['status'] == 'valid':
                    role['assessment'] = runner.read(Path(result['artifact_dir']) / 'assessment.json')
                else:
                    # Classification is assigned by the trusted runner, never copied
                    # from model text or exception messages containing source data.
                    role['failure'] = {'code': result.get('failure_code', 'unclassified_failure'),
                                       'exception_type': result.get('error_type', 'UnknownError')}
                    status = result.get('provider_http_status')
                    if type(status) is int and 400 <= status <= 599:
                        role['failure']['http_status'] = status
                roles.append(role)
            value = {'repository': repository, 'pr': int(number), 'head_sha': head,
                     'profile': profile, 'complete': complete,
                     'head_unchanged': checked.get('unchanged'),
                     'base_sha': checked['comparison']['base_sha'],
                     'merge_base_sha': checked['comparison']['merge_base_sha'],
                     'base_ref': checked['comparison']['base_ref'],
                     'base_repository': checked['comparison']['base_repository'],
                     'comparison_unchanged': checked.get('comparison_unchanged'),
                     'current_comparison': checked.get('current_comparison'), 'roles': roles,
                     'verification_boundary': 'Model inspection of a pinned source packet; '
                     'PR code and tests were not executed. Findings require human review.'}
            content = json.dumps(value, indent=2, ensure_ascii=False) + '\n'
            if len(content.encode()) > MAX_REPORT_BYTES:
                raise ReportTooLarge('Report exceeds 128 KiB; refusing artifact publication')
            private_directory(report.parent, exist_ok=True)
            write_private(report, content)
            for role in roles:
                if role['status'] != 'valid':
                    failure = role['failure']
                    detail = failure['exception_type']
                    if 'http_status' in failure:
                        detail += f", HTTP {failure['http_status']}"
                    print(f"{role['personality']}: {failure['code']} ({detail})", file=sys.stderr)
            return 0 if complete else 1
    finally:
        os.environ.clear()
        os.environ.update(previous)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', default=os.environ.get('REVIEW_REPOSITORY'))
    parser.add_argument('--number', default=os.environ.get('REVIEW_NUMBER'))
    parser.add_argument('--head', default=os.environ.get('REVIEW_HEAD'))
    parser.add_argument('--profile', default=os.environ.get('REVIEW_PROFILE', 'public-default'))
    parser.add_argument('--report', type=Path, default=Path('/tmp/gh-aw/agent/review-report.json'))
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--gh-aw-completion', action='store_true',
                        help='Submit the report-only terminal signal through gh-aw safeoutputs')
    parser.add_argument('workflow_prompt', nargs='?', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not all((args.repository, args.number, args.head)):
        parser.error('Repository, PR number and expected head SHA are required')
    status = None
    phase = 'review_execution'
    try:
        if args.gh_aw_completion and not args.check_only:
            phase = 'retry_validation'
            require_current_preparation()
        phase = 'review_execution'
        status = execute(args.repository, args.number, args.head, args.profile,
                         args.report, args.check_only)
        if status == 0 and args.gh_aw_completion and not args.check_only:
            phase = 'completion_submission'
            subprocess.run(
                ['safeoutputs', 'noop', json.dumps({'message': 'Review report written; findings are in the report artifact.'})],
                check=True, capture_output=True)
    except Exception as error:
        # Provider responses and source-bearing exceptions must stay out of logs.
        print(f'Review failed during {phase} ({type(error).__name__}); no successful review claimed.',
              file=sys.stderr)
        if isinstance(error, PartialRerunNotSupported):
            print('Choose Re-run all jobs or post a fresh /review <full head SHA> command; '
                  'partial reruns are rejected before inference.', file=sys.stderr)
        if isinstance(error, runner.ReviewRefused):
            print(f'Review refused: {error.code}.', file=sys.stderr)
        if status is None and not args.check_only:
            try:
                target(args.repository, args.number, args.head, args.profile)
                code = 'review_cancelled' if runner.STOP.is_set() else 'review_execution_failed'
                if isinstance(error, PartialRerunNotSupported):
                    code = 'partial_rerun_not_supported'
                if isinstance(error, runner.ReviewRefused):
                    code = error.code
                failure = {'repository': args.repository, 'pr': int(args.number),
                           'head_sha': args.head, 'profile': args.profile,
                           'complete': False, 'roles': [],
                           'failure': {'code': code,
                                       'exception_type': type(error).__name__}}
                http_status = getattr(error, 'code', None)
                if type(http_status) is int and 100 <= http_status <= 599:
                    failure['failure']['http_status'] = http_status
                    headers = getattr(error, 'headers', None) or {}
                    remaining = headers.get('X-RateLimit-Remaining', '')
                    if isinstance(remaining, str) and re.fullmatch(r'[0-9]{1,10}', remaining):
                        failure['failure']['rate_limit_remaining'] = int(remaining)
                content = json.dumps(failure, indent=2) + '\n'
                if len(content.encode()) > MAX_REPORT_BYTES:
                    raise ValueError('Failure report exceeds the report limit')
                private_directory(args.report.parent, exist_ok=True)
                write_private(args.report, content)
            except Exception as report_error:
                print(f'Failure report unavailable ({type(report_error).__name__}).', file=sys.stderr)
        return 1
    if args.check_only:
        print('Public PR preflight passed.')
    else:
        print('Review report written.' if status == 0 else
              'Incomplete review report written; assessments failed or the comparison changed.')
    return status


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, runner.request_stop)
    signal.signal(signal.SIGINT, runner.request_stop)
    sys.exit(main())
