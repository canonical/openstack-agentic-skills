"""CI adapter for packet-only assessments and native gh-aw PR reviews."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import subprocess
import signal
import tempfile
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'reviewskill/engine/tools'))
import review_runner as runner
from artifacts import private_directory, write_private
from routing_policy import visibility

MAX_REPORT_BYTES = 128 * 1024
MAX_INLINE_COMMENTS = 10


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


def write_usage(results, expected_roles, path):
    """Publish complete OpenCode session totals, including rejected assessments."""
    if (len(results) != len(expected_roles)
            or {result['personality'] for result in results} != set(expected_roles)):
        return
    records = []
    for result in results:
        cost = result.get('cost')
        # OpenCode can report zero when pricing is unavailable. It is not proof
        # of free inference. Missing or partial totals keep gh-aw's maximum estimate.
        if type(cost) not in (int, float) or not math.isfinite(cost) or cost <= 0:
            return
        credits = cost * 100  # gh-aw defines one AI credit as USD 0.01.
        if not math.isfinite(credits):
            return
        records.append({'ai_credits': credits})
    if not records or not math.isfinite(sum(record['ai_credits'] for record in records)):
        return
    private_directory(path.parent, exist_ok=True)
    pending = path.with_suffix('.pending')
    write_private(pending, ''.join(json.dumps(record) + '\n' for record in records))
    pending.replace(path)


def write_failure_diagnostics(results, report, repository, number, head):
    """Retain rejected public assessments separately from publishable feedback."""
    failures = []
    for result in results:
        if result['status'] == 'valid':
            continue
        record = {key: result[key] for key in ('personality', 'model', 'status')}
        if result.get('failure_code') in {'invalid_assessment', 'invalid_assessment_json'}:
            record['validation_error'] = result.get('error')
        for key in ('failure_code', 'error_type', 'validation_code'):
            if key in result:
                record[key] = result[key]
        if result.get('artifact_dir'):
            source = Path(result['artifact_dir'])
            for name, key in [('response.txt', 'response'), ('assessment.json', 'assessment'),
                              ('schema.json', 'schema')]:
                path = source / name
                if path.is_file():
                    record[key] = path.read_bytes().decode('utf-8') if name == 'response.txt' else runner.read(path)
        failures.append(record)
    if failures:
        private_directory(report.parent, exist_ok=True)
        write_private(report.with_name('review-failures.json'), json.dumps({
            'repository': repository, 'pr': int(number), 'head_sha': head, 'roles': failures},
            indent=2, ensure_ascii=False) + '\n')
    else:
        report.with_name('review-failures.json').unlink(missing_ok=True)


def execute(repository, number, head, profile, report, check_only=False, usage_report=None,
            review_patches=None):
    if usage_report is not None and not check_only:
        usage_report.unlink(missing_ok=True)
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
                                               structured_output=True, review_patches=review_patches)
            write_failure_diagnostics(results, report, repository, number, head)
            expected_roles = checked.get('expected_roles', list(runner.ROLES))
            if usage_report is not None:
                write_usage(results, expected_roles, usage_report)
            complete = (checked.get('unchanged') is True
                        and checked.get('comparison_unchanged') is True
                        and checked.get('policy_unchanged', True) is True
                        and len(results) == len(expected_roles)
                        and {r['personality'] for r in results} == set(expected_roles)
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
                    validation = result.get('validation_code')
                    if isinstance(validation, str) and validation in runner.ASSESSMENT_CODES:
                        role['failure']['validation_code'] = validation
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
            run_id = previous.get('GITHUB_RUN_ID', '')
            if re.fullmatch(r'[1-9][0-9]*', run_id):
                value['workflow_run_id'] = run_id
            if 'expected_roles' in checked:
                value['expected_roles'] = expected_roles
                value['policy_unchanged'] = checked.get('policy_unchanged')
            for key in ['repository_policy', 'policy_rules']:
                if key in checked:
                    value[key] = checked[key]
            if 'maintainer_checks' in checked:
                value['maintainer_checks'] = [{k: v for k, v in check.items() if k != 'message'}
                                               for check in checked['maintainer_checks']]
            content = json.dumps(value, indent=2, ensure_ascii=False) + '\n'
            if len(content.encode()) > MAX_REPORT_BYTES:
                raise ReportTooLarge('Report exceeds 128 KiB; refusing artifact publication')
            private_directory(report.parent, exist_ok=True)
            write_private(report, content)
            for role in roles:
                if role['status'] != 'valid':
                    failure = role['failure']
                    detail = failure['exception_type']
                    if 'validation_code' in failure:
                        detail += ', ' + failure['validation_code']
                    if 'http_status' in failure:
                        detail += f", HTTP {failure['http_status']}"
                    print(f"{role['personality']}: {failure['code']} ({detail})", file=sys.stderr)
            return 0 if complete else 1
    finally:
        os.environ.clear()
        os.environ.update(previous)


def _patch_locations(patch):
    """Yield GitHub review coordinates only for complete unified diff hunks."""
    for hunk in re.split(r'(?m)^@@ ', patch)[1:]:
        header, _, body = hunk.partition('\n')
        match = re.fullmatch(r'-(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@.*', header)
        if not match:
            continue
        old, old_count, new, new_count = map(int, match.groups('1'))
        left, right = old, new
        deleted = []
        for line in body.removesuffix('\n').split('\n'):
            if line.startswith('-'):
                deleted.append(left)
                left += 1
            elif line.startswith('+'):
                right += 1
            elif line.startswith(' '):
                left += 1
                right += 1
            elif line != r'\ No newline at end of file':
                break
        else:
            # A truncated patch may still contain earlier complete hunks.
            if left == old + old_count and right == new + new_count:
                for line in deleted:
                    yield 'base', line
                for line in range(new, right):
                    yield 'head', line


def review_outputs(value, repository, number, head, patches):
    """Format validated assessments for gh-aw's buffered review publisher."""
    roles = value.get('roles', [])
    entries = runner.registry()
    expected = value.get('expected_roles', list(runner.ROLES))
    if (value.get('repository') != repository or value.get('pr') != int(number)
            or value.get('head_sha') != head
            or value.get('head_unchanged') is not True or value.get('comparison_unchanged') is not True
            or value.get('policy_unchanged', True) is not True
            or len(set(expected)) != len(expected) or not set(runner.ROLES) <= set(expected)
            or any(r not in entries or 'pr-review' not in entries[r]['tasks'] for r in expected)
            or len(roles) != len(expected)
            or {r['personality'] for r in roles} != set(expected)
            or any(r['status'] not in {'valid', 'failed'} for r in roles)
            or any(r['assessment']['head_sha'] != head
                   or r['assessment']['personality'] != r['personality']
                   for r in roles if r['status'] == 'valid')
            or value.get('complete') is not all(r['status'] == 'valid' for r in roles)):
        raise ValueError('Only a fresh review with the admitted reviewer inventory can be published')
    labels = {r: definition['label'] for r, definition in entries.items()}
    verdicts = {'request_changes': 'Changes recommended', 'needs_more_evidence': 'More evidence needed',
                'no_blocking_findings': 'No blocking findings'}
    valid = [r for r in roles if r['status'] == 'valid']
    conclusions = {r['assessment']['conclusion'] for r in valid}
    url = f'https://github.com/{repository}'
    if value['complete']:
        verdict = next(v for v in verdicts if v in conclusions)
        heading = f"**{verdicts[verdict]}.**"
    else:
        heading = (f'**Incomplete automated review: {len(valid)}/{len(roles)} assessments valid.**\n\n'
                   'Failed reviewers were excluded; no overall review conclusion is available.')
        if not valid:
            heading += '\n\nNo valid reviewer assessments were produced.'
        run_id = str(value.get('workflow_run_id', ''))
        if re.fullmatch(r'[1-9][0-9]*', run_id):
            heading += f'\n\nSee the [workflow run and diagnostic artifacts]({url}/actions/runs/{run_id}).'
        heading += '\n\nRetry with Re-run all jobs or a fresh `/review FULL_HEAD_SHA` command.'
    lines = [f'Automated review of [{head[:12]}]({url}/commit/{head}).',
             '', heading, '', '| Reviewer | Assessment | Findings |',
             '| --- | --- | --- |']
    findings = {}
    policy_findings = []
    for role in roles:
        if role['status'] != 'valid':
            code = role.get('failure', {}).get('validation_code')
            detail = f' (`{code}`)' if code in runner.ASSESSMENT_CODES else ''
            lines.append(f"| {labels[role['personality']]} | Assessment failed{detail} | — |")
            continue
        assessment = role['assessment']; label = labels[role['personality']]
        runner.validate_review_comments(assessment)
        count = (len(assessment['findings']) + len(assessment.get('feedback', []))
                 + len(assessment.get('policy_findings', [])))
        lines.append(f"| {label} | {verdicts[assessment['conclusion']]} | {count} |")
        for finding in assessment.get('policy_findings', []):
            checks = {c['id']: c for c in value.get('maintainer_checks', [])}
            if (finding['rule_id'] not in value.get('policy_rules', {})
                    or not set(finding['check_ids']) <= set(checks)):
                raise ValueError('Policy findings must cite collected rules and checks')
            refs = []
            for identifier in finding['check_ids']:
                check = checks[identifier]; revision = check.get('sha', check.get('candidate', head))
                refs.append(f'[{identifier}]({url}/commit/{revision})')
            discussion = runner.comment_discussion(finding, 'recommendation').replace('\n', '\n  ')
            policy_findings.append(f"- **{runner.comment_title(finding, finding['summary'])}** "
                                   + f"({label}; `{finding['rule_id']}`).\n\n  " + discussion
                                   + '\n\n  Evidence: ' + ', '.join(refs) + '.')
        for finding in [*assessment['findings'], *assessment.get('feedback', [])]:
            key = tuple(finding.get(name) for name in ('label', 'path', 'side', 'line', 'title',
                         'trigger', 'mechanism', 'consequence', 'evidence', 'verification_needed',
                         'explanation', 'requested_change', 'missing_context_reference'))
            if key not in findings:
                findings[key] = {**finding, 'reviewers': []}
            if label not in findings[key]['reviewers']:
                findings[key]['reviewers'].append(label)
            if finding['blocking']:
                findings[key].update(blocking=True, merge_reason=finding['merge_reason'])
    ordered = sorted(findings.values(), key=lambda f: (not f['blocking'], f['path'], f['line'], f['side']))
    locations = {}
    for finding in ordered:
        locations.setdefault(finding['path'], set()).add((finding['side'], finding['line']))
    for path, wanted in locations.items():
        wanted.intersection_update(_patch_locations(patches.get(path, '')))
    comments = []
    if ordered:
        lines += ['', 'Findings (model recommendations requiring human review):', '']
    for finding in ordered:
        title = runner.comment_title(finding)
        revision = head if finding['side'] == 'head' else value['merge_base_sha']
        link = f"{url}/blob/{revision}/{quote(finding['path'], safe='/')}#L{finding['line']}"
        reviewers = ', '.join(finding['reviewers'])
        discussion = runner.comment_discussion(finding)
        lines.append(f"- **{title}** — [{finding['path']}:{finding['line']}]({link}) ({reviewers})."
                     + '\n\n  ' + discussion.replace('\n', '\n  '))
        if (len(comments) < MAX_INLINE_COMMENTS
                and (finding['side'], finding['line']) in locations[finding['path']]):
            body = (f"{title}\n\n{discussion}"
                    f"\n\n_Reported by {reviewers}; static inspection, not reproduced._")
            comments.append(('create_pull_request_review_comment', {
                'pull_request_number': int(number), 'path': finding['path'], 'line': finding['line'],
                'side': 'RIGHT' if finding['side'] == 'head' else 'LEFT', 'body': body}))
    lines += ['', 'PR code and tests were not executed. Findings require human review.']
    if policy_findings:
        lines[-2:-2] = ['', 'Repository policy:', '', *policy_findings]
    # Buffer the summary first so a later staging failure cannot leave only
    # inline comments. Native gh-aw submits the buffered body and comments together.
    return [('submit_pull_request_review', {'pull_request_number': int(number), 'event': 'COMMENT',
                                            'body': '\n'.join(lines)}), *comments]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', default=os.environ.get('REVIEW_REPOSITORY'))
    parser.add_argument('--number', default=os.environ.get('REVIEW_NUMBER'))
    parser.add_argument('--head', default=os.environ.get('REVIEW_HEAD'))
    parser.add_argument('--profile', default=os.environ.get('REVIEW_PROFILE', 'public-default'))
    parser.add_argument('--report', type=Path, default=Path('/tmp/gh-aw/agent/review-report.json'))
    parser.add_argument('--usage-report', type=Path,
                        help='Write complete OpenCode costs as gh-aw AI credits')
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--gh-aw-completion', action='store_true',
                        help='Publish the completed review through gh-aw safeoutputs')
    parser.add_argument('workflow_prompt', nargs='?', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not all((args.repository, args.number, args.head)):
        parser.error('Repository, PR number and expected head SHA are required')
    usage_report = args.usage_report
    if args.gh_aw_completion and usage_report is None:
        usage_report = Path('/tmp/gh-aw/agent/review-usage.jsonl')
    status = None
    phase = 'review_execution'
    try:
        if args.gh_aw_completion and not args.check_only:
            phase = 'retry_validation'
            require_current_preparation()
        phase = 'review_execution'
        patches = {} if args.gh_aw_completion else None
        status = execute(args.repository, args.number, args.head, args.profile,
                         args.report, args.check_only, usage_report=usage_report, review_patches=patches)
        if args.gh_aw_completion and not args.check_only:
            phase = 'completion_submission'
            value = runner.read(args.report)
            if (status == 0) != (value.get('complete') is True):
                raise ValueError('Execution status contradicts the retained report')
            for tool, payload in review_outputs(value, args.repository, args.number, args.head, patches):
                # Stdin avoids argv size limits and keeps model text out of process arguments.
                subprocess.run(['safeoutputs', tool, '.'], input=json.dumps(payload), text=True,
                               check=True, capture_output=True, timeout=60)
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
