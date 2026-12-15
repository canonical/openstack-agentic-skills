"""CI adapter boundary tests; mocked assessments are not an Actions run."""
import copy
import importlib.util
import json
import io
from contextlib import redirect_stderr
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import signal
import time
from urllib.error import HTTPError
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'reviewskill/engine/tools'))
spec = importlib.util.spec_from_file_location('ci_review', ROOT / 'automation/review/run.py')
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)
import pr_evidence
HEAD = 'a' * 40
URL = 'https://github.com/example/repo/pull/1'
COMPARISON = {'head_sha': HEAD, 'base_sha': 'b'*40, 'merge_base_sha': 'c'*40,
              'base_ref': 'main', 'base_repository': 'example/repo'}


def info(private=False):
    return {'base': {'sha': 'b'*40, 'ref': 'main',
                     'repo': {'private': private, 'full_name': 'example/repo'}},
            'head': {'sha': HEAD, 'repo': {'private': private}}}


def complete_report():
    return {'repository': 'example/repo', 'pr': 1, **COMPARISON,
            'complete': True, 'head_unchanged': True, 'comparison_unchanged': True,
            'roles': [{'personality': role, 'model': 'fixture/model', 'status': 'valid',
                       'assessment': {'head_sha': HEAD, 'personality': role,
                                      'conclusion': 'no_blocking_findings', 'summary': 'Fixture',
                                      'findings': [], 'feedback': [], 'missing_context': []}} for role in ci.runner.ROLES]}


def partial_report():
    value = complete_report()
    value['complete'] = False
    value['roles'][1] = {'personality': 'sre', 'model': 'fixture/model', 'status': 'failed',
                         'failure': {'code': 'invalid_assessment',
                                     'validation_code': 'comment_metadata_invalid'}}
    return value


class CIReviewTests(unittest.TestCase):
    def test_partial_review_publishes_valid_feedback_and_identifies_failed_reviewers(self):
        value = partial_report()
        value['roles'][1]['assessment'] = {'summary': 'INVALID_RESPONSE_MUST_NOT_POST'}
        value['workflow_run_id'] = '123'
        value['roles'][0]['assessment']['feedback'] = [{
            'label': 'suggestion', 'blocking': False, 'merge_reason': None,
            'title': 'Share the conversion', 'path': 'service.py', 'line': 2, 'side': 'head',
            'explanation': 'Both new call sites duplicate the conversion.',
            'requested_change': 'Use one conversion helper.', 'verification_needed': None}]
        outputs = ci.review_outputs(value, 'example/repo', '1', HEAD)
        self.assertEqual(len(outputs), 2)
        self.assertEqual(outputs[0][1]['event'], 'COMMENT')
        self.assertIn('Incomplete automated review', outputs[0][1]['body'])
        self.assertIn('4/5', outputs[0][1]['body'])
        self.assertIn('SRE | Assessment failed', outputs[0][1]['body'])
        self.assertIn('comment_metadata_invalid', outputs[0][1]['body'])
        self.assertIn('https://github.com/example/repo/actions/runs/123', outputs[0][1]['body'])
        self.assertIn('Share the conversion', outputs[1][1]['body'])
        self.assertNotIn('INVALID_RESPONSE_MUST_NOT_POST', json.dumps(outputs))
        for field in ['head_unchanged', 'comparison_unchanged', 'policy_unchanged']:
            with self.subTest(field=field), self.assertRaises(ValueError):
                ci.review_outputs({**value, field: False}, 'example/repo', '1', HEAD)

    def test_all_failed_reviewers_publish_only_an_incomplete_notice(self):
        value = partial_report()
        value['roles'] = [{**value['roles'][1], 'personality': role} for role in ci.runner.ROLES]
        outputs = ci.review_outputs(value, 'example/repo', '1', HEAD)
        self.assertEqual(len(outputs), 1)
        self.assertIn('0/5', outputs[0][1]['body'])
        self.assertIn('No valid reviewer assessments', outputs[0][1]['body'])
        self.assertNotIn('**No blocking findings', outputs[0][1]['body'])

    def test_partial_completion_submits_feedback_but_keeps_failure_exit_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp)/'report.json'
            report.write_text(json.dumps(partial_report()))
            arguments = ['review', '--repository', 'example/repo', '--number', '1',
                         '--head', HEAD, '--report', str(report), '--gh-aw-completion']
            with patch.object(sys, 'argv', arguments), patch.object(ci, 'execute', return_value=1), \
                    patch.dict(os.environ, {'GITHUB_RUN_ATTEMPT': '1', 'REVIEW_PREPARATION_ATTEMPT': '1'}), \
                    patch('subprocess.run') as submit:
                self.assertEqual(ci.main(), 1)
                submit.assert_called_once()
                self.assertIn('Incomplete automated review', json.loads(submit.call_args.kwargs['input'])['body'])

    def test_malformed_assessment_response_is_retained_without_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'attempt'; source.mkdir()
            response = 'not JSON:\r\n{unfinished'
            (source/'response.txt').write_text(response)
            report = Path(tmp)/'publish/review-report.json'
            ci.write_failure_diagnostics([{
                'personality': 'sre', 'model': 'fixture/model', 'status': 'failed',
                'failure_code': 'invalid_assessment_json', 'error_type': 'JSONDecodeError',
                'error': 'Expecting value: line 1 column 1 (char 0)',
                'artifact_dir': str(source)}], report, 'example/repo', '1', HEAD)
            record = json.loads(report.with_name('review-failures.json').read_text())['roles'][0]
            self.assertEqual(record['response'], response)
            self.assertEqual(record['validation_error'], 'Expecting value: line 1 column 1 (char 0)')
            self.assertNotIn('assessment', record)
            ci.write_failure_diagnostics([{'status': 'valid'}], report, 'example/repo', '1', HEAD)
            self.assertFalse(report.with_name('review-failures.json').exists())

    def test_opt_in_maintainer_policy_findings_publish_in_the_main_review_only(self):
        value = complete_report()
        assessment = {**value['roles'][0]['assessment'], 'personality': 'maintainer',
                      'conclusion': 'request_changes', 'policy_findings': [{
                          'rule_id': 'backports.adaptation-explained', 'check_ids': ['backport:1'],
                          'label': 'chore', 'blocking': True, 'merge_reason': 'The stable adaptation is unexplained.',
                          'explanation': 'The collected adaptation has no rationale.', 'missing_context_reference': None,
                          'summary': 'Adaptation rationale is missing', 'recommendation': 'Explain the stable adaptation.'}]}
        value['roles'].append({'personality': 'maintainer', 'model': 'fixture/model',
                               'status': 'valid', 'assessment': assessment})
        value['expected_roles'] = [*ci.runner.ROLES, 'maintainer']
        value['policy_rules'] = {'backports.adaptation-explained': 'Explain adaptations.'}
        value['maintainer_checks'] = [{'id': 'backport:1', 'status': 'adapted', 'candidate': HEAD}]
        outputs = ci.review_outputs(value, 'example/repo', '1', HEAD)
        self.assertEqual(len(outputs), 1)
        self.assertIn('| Maintainer | Changes recommended | 1 |', outputs[0][1]['body'])
        self.assertIn('**chore (blocking): Adaptation rationale is missing**', outputs[0][1]['body'])
        self.assertIn('/commit/'+HEAD, outputs[0][1]['body'])
        assessment.update(conclusion='needs_more_evidence',
                          missing_context=[{'id': 'M1', 'description': 'Upstream replay history is unavailable.'}])
        assessment['policy_findings'][0].update(label='question', missing_context_reference='M1')
        value['maintainer_checks'][0]['status'] = 'unknown'
        outputs = ci.review_outputs(value, 'example/repo', '1', HEAD)
        self.assertEqual(len(outputs), 1)
        self.assertIn('Missing evidence: Upstream replay history is unavailable.', outputs[0][1]['body'])
        value['policy_unchanged'] = False
        with self.assertRaises(ValueError):
            ci.review_outputs(value, 'example/repo', '1', HEAD)

    def test_policy_drives_role_selection_and_policy_changes_invalidate_publication(self):
        for changed in [False, True]:
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as tmp:
                initial = info(); latest = copy.deepcopy(initial); latest['base']['sha'] = 'd'*40
                policy = {'config': {'additional_roles': ['maintainer']}, 'revision': 'b'*40,
                          'sha256': 'original', 'sources': []}
                packet = {'head_sha': HEAD, 'merge_base_sha': 'c'*40, 'repository_policy': policy,
                          'policy_rules': {}, 'maintainer_checks': []}
                def assess(task, packet, role, model, out, *args, **kwargs):
                    out.mkdir(parents=True)
                    value = {**complete_report()['roles'][0]['assessment'], 'personality': role}
                    if role == 'maintainer': value['policy_findings'] = []
                    (out/'assessment.json').write_text(json.dumps(value))
                    return {'personality': role, 'model': model, 'status': 'valid', 'artifact_dir': str(out)}
                with patch.object(ci.runner, 'metadata', side_effect=[initial, initial, latest]), \
                        patch.object(ci.runner, 'prepare', return_value=packet), \
                        patch.object(ci.runner, 'comparison', return_value=COMPARISON), \
                        patch.object(ci.runner, 'assess', side_effect=assess) as assessment, \
                        patch.object(ci.runner, 'render_comment', return_value='Fixture'), \
                        patch.object(ci.runner, 'recheck_policy', return_value={'sha256': 'changed' if changed else 'original'}), \
                        patch.dict(os.environ, {'OPENROUTER_API_KEY': 'synthetic-key'}):
                    report = Path(tmp)/'report.json'
                    self.assertEqual(ci.execute('example/repo', '1', HEAD, 'public-default', report), int(changed))
                value = json.loads(report.read_text())
                self.assertEqual(assessment.call_count, 6)
                self.assertEqual(value['expected_roles'], [*ci.runner.ROLES, 'maintainer'])
                self.assertEqual(value['policy_unchanged'], not changed)
                self.assertEqual(value['complete'], not changed)

    def test_review_summary_and_inline_findings_preserve_verdict_locations_and_roles(self):
        value = complete_report()
        finding = {'path': 'src/change.py', 'line': 12, 'side': 'head',
                   'title': 'A concrete defect', 'trigger': 'On this input',
                   'mechanism': 'The new branch skips validation', 'consequence': 'The request fails',
                   'evidence': 'Pinned source', 'verification_needed': 'Exercise the failing input',
                   'label': 'issue', 'blocking': True, 'merge_reason': 'Required requests fail.',
                   'explanation': 'The changed branch skips validation and the request fails.',
                   'requested_change': 'Validate before processing the request.'}
        value['roles'][0]['assessment'].update(conclusion='request_changes', findings=[finding])
        value['roles'][1]['assessment']['findings'] = [
            {**finding, 'blocking': False, 'merge_reason': 'The defect can be corrected in a follow-up.'}]
        value['roles'][2]['assessment']['findings'] = [{**finding, 'side': 'base', 'line': 7,
                                                     'title': 'A deleted-line defect',
                                                     'blocking': False, 'merge_reason': 'The defect can be corrected in a follow-up.'}]
        value['roles'][3]['assessment'].update(conclusion='request_changes', findings=[
            {**finding, 'mechanism': 'Another failure mechanism',
             'explanation': 'Another failure mechanism prevents validation.'}])
        original = copy.deepcopy(value)
        outputs = ci.review_outputs(value, 'example/repo', '1', HEAD)
        self.assertEqual(value, original)
        tool, summary = outputs[0]
        self.assertEqual(tool, 'submit_pull_request_review')
        self.assertEqual(summary['event'], 'COMMENT')
        self.assertIn('Changes recommended', summary['body'])
        self.assertIn('**issue (blocking): A concrete defect**', summary['body'])
        self.assertTrue(outputs[1][1]['body'].startswith('issue (blocking): A concrete defect\n\n'))
        self.assertNotIn('[P2]', summary['body'])
        self.assertNotIn('[P3]', summary['body'])
        self.assertIn('(blocking)', outputs[1][1]['body'])
        self.assertNotIn('(non-blocking)', outputs[1][1]['body'])
        self.assertIn('A deleted-line defect', summary['body'])
        self.assertIn('PR code and tests were not executed', summary['body'])
        self.assertEqual(len(outputs), 4)  # Only identical findings share an inline comment.
        self.assertEqual([(v['path'], v['line'], v['side']) for _, v in outputs[1:]],
                         [('src/change.py', 12, 'RIGHT'), ('src/change.py', 12, 'RIGHT'),
                          ('src/change.py', 7, 'LEFT')])
        self.assertIn('Developer, SRE', outputs[1][1]['body'])
        self.assertIn('Exercise the failing input', outputs[1][1]['body'])
        self.assertIn('Another failure mechanism', outputs[2][1]['body'])
        self.assertTrue(all(v['pull_request_number'] == 1 for _, v in outputs))

    def test_review_output_limits_keep_all_findings_in_the_summary(self):
        value = complete_report()
        value['roles'][0]['assessment']['findings'] = [
            {'path': 'change.py', 'line': i+1, 'side': 'head',
             'title': f'Finding {i}', 'trigger': 'Fixture', 'mechanism': 'Fixture',
             'consequence': 'Fixture', 'evidence': 'Fixture', 'verification_needed': 'Fixture',
             'label': 'issue', 'blocking': False, 'merge_reason': 'Minor impact; a follow-up can correct it.',
             'explanation': 'A minor failure.', 'requested_change': 'Correct this case.'}
            for i in range(12)]
        outputs = ci.review_outputs(value, 'example/repo', '1', HEAD)
        self.assertEqual(len(outputs), 11)
        self.assertIn('Finding 11', outputs[0][1]['body'])

    def test_qa_gap_edits_preserve_the_question_and_data_integrity_suggestion(self):
        value = complete_report()
        role = next(r for r in value['roles'] if r['personality'] == 'qa-tester')
        assessment = role['assessment']
        packet = {'url': URL, 'head_sha': HEAD, 'files': [{'path': 'rbd.robot', 'head': {'line_count': 2}}]}
        question = {'label': 'question', 'blocking': False, 'merge_reason': None,
                    'title': 'Does the harness connect hardware-observe?',
                    'path': 'rbd.robot', 'line': 1, 'side': 'head',
                    'evidence': 'Install And Bootstrap MicroCeph',
                    'explanation': 'The test delegates setup to the harness.',
                    'requested_change': 'Confirm the plug is connected for rbd.',
                    'verification_needed': None, 'missing_context_reference': 'M1'}
        suggestion = {**question, 'label': 'suggestion', 'line': 2, 'missing_context_reference': None,
                      'title': 'Test data integrity', 'evidence': 'The test reads the device.',
                      'explanation': 'A successful read does not verify the contents.',
                      'requested_change': 'Compare the bytes read with the bytes written.'}
        gap = {'id': 'M1', 'description': 'Implementation of Install And Bootstrap MicroCeph keyword '
               'in the harness resource file to determine if it connects the hardware-observe plug for the rbd app.'}
        assessment.update(reviewed_files=['rbd.robot'], verification_boundary='Static review', security_notes=[],
                          missing_context=[gap], feedback=[question, suggestion])
        schema = ci.runner.schema_for('pr-review', 'qa-tester')
        ci.runner.validate_assessment(assessment, 'pr-review', packet, 'qa-tester', schema)
        gap['description'] = 'Does Install And Bootstrap MicroCeph connect hardware-observe for the rbd app?'
        ci.runner.validate_assessment(assessment, 'pr-review', packet, 'qa-tester', schema)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'assessment.json').write_text(json.dumps(assessment))
            draft = ci.runner.render_comment(packet, [{**role, 'actual_model': role['model'], 'artifact_dir': tmp}])
        summary, inline_question, inline_suggestion = ci.review_outputs(value, 'example/repo', '1', HEAD)
        for report in (draft, summary[1]['body'], inline_question[1]['body']):
            self.assertIn('question (non-blocking): ' + question['title'], report)
            self.assertEqual(report.count(gap['description']), 1)
        for report in (draft, summary[1]['body'], inline_suggestion[1]['body']):
            self.assertIn('suggestion (non-blocking): Test data integrity', report)
        self.assertNotIn(gap['description'], inline_suggestion[1]['body'])

    def test_questions_and_suggestions_publish_without_defect_fields(self):
        value = complete_report()
        question = {'label': 'question', 'title': 'Does the vendor accept seconds?',
                    'blocking': True, 'merge_reason': 'The timeout contract is unresolved.',
                    'explanation': 'The vendor API is not in the supplied evidence.',
                    'requested_change': 'Provide the versioned API contract.',
                    'path': 'service.py', 'line': 2, 'side': 'head', 'evidence': 'Client call',
                    'verification_needed': None, 'missing_context_reference': 'M1'}
        suggestion = {**question, 'label': 'suggestion', 'blocking': False,
                      'merge_reason': None, 'missing_context_reference': None,
                      'title': 'Share the conversion', 'requested_change': 'Use one conversion helper.'}
        value['roles'][0]['assessment'].update(conclusion='needs_more_evidence',
            missing_context=[{'id': 'M1', 'description': 'Vendor API contract'}], feedback=[suggestion, question])
        outputs = ci.review_outputs(value, 'example/repo', '1', HEAD)
        self.assertEqual(len(outputs), 3)
        self.assertEqual(outputs[0][1]['event'], 'COMMENT')
        self.assertIn('More evidence needed', outputs[0][1]['body'])
        self.assertIn('question (blocking): Does the vendor accept seconds?', outputs[1][1]['body'])
        self.assertIn('suggestion (non-blocking): Share the conversion', outputs[2][1]['body'])
        self.assertIn('Blocking reason: The timeout contract is unresolved.', outputs[0][1]['body'])
        self.assertNotIn('Verification:', outputs[1][1]['body'])
        # Identical local IDs can mean different things, and different IDs can mean the same thing.
        for role, identifier, description in [(1, 'M2', 'Vendor API contract'), (2, 'M1', 'Client timeout defaults')]:
            value['roles'][role]['assessment'].update(conclusion='needs_more_evidence',
                missing_context=[{'id': identifier, 'description': description}],
                feedback=[dict(question, missing_context_reference=identifier)])
        value['roles'][3]['assessment']['missing_context'] = [{'id': 'M1', 'description': 'Test run logs'}]
        summary, vendor, client, suggestion_output = ci.review_outputs(value, 'example/repo', '1', HEAD)
        self.assertIn('Developer, SRE', vendor[1]['body'])
        self.assertIn('Missing evidence: Vendor API contract', vendor[1]['body'])
        self.assertIn('Missing evidence: Client timeout defaults', client[1]['body'])
        self.assertIn('Test run logs', summary[1]['body'])
        self.assertNotIn('Missing evidence:', suggestion_output[1]['body'])
        value['roles'][0]['assessment']['conclusion'] = 'no_blocking_findings'
        with self.assertRaises(ValueError):
            ci.review_outputs(value, 'example/repo', '1', HEAD)

    def test_review_output_rejects_incomplete_mismatched_and_duplicate_role_reports(self):
        for mutate in [lambda v: v.update(complete=False), lambda v: v.update(head_sha='b'*40),
                       lambda v: v.update(repository='other/repo'), lambda v: v.update(pr=2),
                       lambda v: v.update(comparison_unchanged=False),
                       lambda v: v['roles'][0].update(status='failed'),
                       lambda v: v['roles'].append(v['roles'][0]),
                       lambda v: v['roles'][0]['assessment'].update(head_sha='b'*40)]:
            value = complete_report(); mutate(value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                ci.review_outputs(value, 'example/repo', '1', HEAD)

    def test_workflow_completion_requires_a_successful_review_and_submission(self):
        arguments = ['review', '--repository', 'example/repo', '--number', '1',
                     '--head', HEAD, '--gh-aw-completion']
        for status, check_only, raises, expected in (
                (0, False, False, 0), (1, False, False, 1),
                (0, True, False, 0), (0, False, True, 1)):
            with self.subTest(status=status, check_only=check_only, raises=raises), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(sys, 'argv', arguments + ['--report', str(Path(tmp)/'report.json')]
                                 + (['--check-only'] if check_only else [])), \
                    patch.object(ci, 'execute', return_value=status) as execute, \
                    patch.dict(os.environ, {'GITHUB_RUN_ATTEMPT': '1', 'REVIEW_PREPARATION_ATTEMPT': '1'}), \
                    patch('subprocess.run', side_effect=subprocess.CalledProcessError(1, 'safeoutputs')
                          if raises else None) as submit:
                (Path(tmp)/'report.json').write_text(json.dumps(complete_report()))
                self.assertEqual(ci.main(), expected)
                self.assertEqual(execute.call_args.kwargs['usage_report'],
                                 Path('/tmp/gh-aw/agent/review-usage.jsonl'))
                if status == 0 and not check_only:
                    self.assertEqual(submit.call_count, 1)
                    self.assertEqual(submit.call_args.args[0], ['safeoutputs', 'submit_pull_request_review', '.'])
                    payload = json.loads(submit.call_args.kwargs['input'])
                    self.assertEqual(payload['event'], 'COMMENT')
                    self.assertEqual(payload['pull_request_number'], 1)
                    self.assertIn(HEAD, payload['body'])
                else:
                    submit.assert_not_called()

    def test_execution_failure_retains_a_safe_failure_report(self):
        for error, detail in ((OSError('DO_NOT_EXPORT_SOURCE_OR_KEY'),
                               {'code': 'review_execution_failed', 'exception_type': 'OSError'}),
                              (ci.ReportTooLarge('DO_NOT_EXPORT_SOURCE_OR_KEY'),
                               {'code': 'review_execution_failed', 'exception_type': 'ReportTooLarge'}),
                              (ci.runner.ReviewRefused('packet_too_large', 'DO_NOT_EXPORT_SOURCE_OR_KEY'),
                               {'code': 'packet_too_large', 'exception_type': 'ReviewRefused'}),
                              (HTTPError('https://private.invalid/', 403, 'DO_NOT_EXPORT_SOURCE_OR_KEY', None, None),
                               {'code': 'review_execution_failed', 'exception_type': 'HTTPError', 'http_status': 403}),
                              (HTTPError('https://api.github.com/repos/example/repo/pulls/1', 403,
                                         'DO_NOT_EXPORT_SOURCE_OR_KEY', {'X-RateLimit-Remaining': '0'}, None),
                               {'code': 'review_execution_failed', 'exception_type': 'HTTPError', 'http_status': 403,
                                'rate_limit_remaining': 0})):
            with self.subTest(error=type(error).__name__), tempfile.TemporaryDirectory() as tmp:
                report = Path(tmp)/'report.json'
                arguments = ['review', '--repository', 'example/repo', '--number', '1',
                             '--head', HEAD, '--report', str(report)]
                log = io.StringIO()
                with patch.object(sys, 'argv', arguments), \
                        patch.object(ci, 'execute', side_effect=error), redirect_stderr(log):
                    self.assertEqual(ci.main(), 1)
                value = json.loads(report.read_text())
                self.assertFalse(value['complete'])
                self.assertEqual(value['roles'], [])
                self.assertEqual(value['failure'], detail)
                self.assertEqual(value['head_sha'], HEAD)
                self.assertEqual(report.stat().st_mode & 0o777, 0o600)
                self.assertNotIn('DO_NOT_EXPORT_SOURCE_OR_KEY', report.read_text() + log.getvalue())
                self.assertNotIn('private.invalid', report.read_text() + log.getvalue())

    def test_completion_submission_failure_preserves_the_assessment_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp)/'report.json'
            original = complete_report()
            report.write_text(json.dumps(original))
            arguments = ['review', '--repository', 'example/repo', '--number', '1',
                         '--head', HEAD, '--report', str(report), '--gh-aw-completion']
            with patch.object(sys, 'argv', arguments), patch.object(ci, 'execute', return_value=0), \
                    patch.dict(os.environ, {'GITHUB_RUN_ATTEMPT': '1', 'REVIEW_PREPARATION_ATTEMPT': '1'}), \
                    patch('subprocess.run', side_effect=subprocess.CalledProcessError(1, 'safeoutputs')):
                self.assertEqual(ci.main(), 1)
            self.assertEqual(json.loads(report.read_text()), original)

    def test_cli_cancellation_reaps_the_packet_command_and_removes_evidence(self):
        bootstrap = """import json, os, runpy, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import review_runner
info_data = json.loads(sys.argv[4])
review_runner.metadata = lambda url: info_data
def review(url, out, **kwargs):
    out.mkdir(parents=True)
    child = 'import os,sys,time; from pathlib import Path; Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(60)'
    review_runner.command([sys.executable, '-c', child, pid_file], out,
                          os.environ.copy(), out/'stdout', out/'stderr', 30)
    raise ValueError('Review cancelled')
review_runner.review_pr = review
pid_file, report = sys.argv[2:4]
ci_path = sys.argv[5]
sys.argv = ['review', '--repository', 'example/repo', '--number', '1',
            '--head', 'a'*40, '--report', report]
runpy.run_path(ci_path, run_name='__main__')
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); pid_file = root/'pid'; report = root/'report.json'
            env = {**os.environ, 'TMPDIR': tmp, 'OPENROUTER_API_KEY': 'synthetic-key'}
            process = subprocess.Popen([sys.executable, '-c', bootstrap,
                str(ROOT/'reviewskill/engine/tools'), str(pid_file), str(report),
                json.dumps(info()), str(ROOT/'automation/review/run.py')],
                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            child_pid = None
            try:
                deadline = time.monotonic() + 10
                while not pid_file.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(pid_file.exists(), 'Packet command did not start')
                child_pid = int(pid_file.read_text())
                process.send_signal(signal.SIGTERM)
                process.wait(timeout=5)
                self.assertEqual(process.returncode, 1)
                with self.assertRaises(ProcessLookupError): os.kill(child_pid, 0)
                self.assertFalse(list(root.glob('public-review-*')))
                self.assertEqual(json.loads(report.read_text())['failure']['code'], 'review_cancelled')
            finally:
                if process.poll() is None: process.kill()
                process.communicate(timeout=5)
                if child_pid:
                    try: os.killpg(child_pid, signal.SIGKILL)
                    except ProcessLookupError: pass

    def test_cancelled_review_skips_the_final_network_recheck(self):
        def assess(task, packet, role, model, out, *args, **kwargs):
            ci.runner.request_stop()
            return {'personality': role, 'model': model, 'status': 'failed'}
        ci.runner.STOP.clear()
        try:
            with tempfile.TemporaryDirectory() as tmp, \
                    patch.object(ci.runner, 'metadata', return_value=info()) as metadata, \
                    patch.object(ci.runner, 'prepare', return_value={
                        'head_sha': HEAD, 'merge_base_sha': 'c'*40}), \
                    patch.object(ci.runner, 'comparison', return_value=COMPARISON), \
                    patch.object(ci.runner, 'assess', side_effect=assess), \
                    patch.object(ci.runner, 'render_comment', return_value='Fixture report'):
                with self.assertRaisesRegex(ValueError, 'cancelled'):
                    ci.runner.review_pr(URL, Path(tmp)/'review', roles=['developer'], isolated=True)
                metadata.assert_called_once_with(URL)
        finally:
            ci.runner.STOP.clear()

    def test_incompatible_structured_provider_fails_before_evidence_collection(self):
        config = ci.runner.configuration()
        config['models']['glm-5.3-flash']['id'] = 'anthropic/fixture-model'
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(ci.runner, 'metadata', return_value=info()), \
                patch.object(ci.runner, 'prepare', side_effect=AssertionError('Evidence collected')) as prepare:
            with self.assertRaisesRegex(ValueError, 'require OpenRouter'):
                ci.runner.review_pr(URL, Path(tmp)/'review', config=config,
                                    roles=['developer', 'sre'], structured_output=True)
            prepare.assert_not_called()

    def test_partial_reruns_fail_before_review_and_explain_the_supported_retry(self):
        for attempt, activation, allowed in (('1', '1', True), ('2', '2', True),
                                              ('2', '1', False), ('2', '', False), ('invalid', '1', False)):
            with self.subTest(attempt=attempt, activation=activation), tempfile.TemporaryDirectory() as tmp:
                report = Path(tmp)/'report.json'
                if allowed:
                    report.write_text(json.dumps(complete_report()))
                arguments = ['review', '--repository', 'example/repo', '--number', '1',
                             '--head', HEAD, '--report', str(report), '--gh-aw-completion']
                log = io.StringIO()
                with patch.object(sys, 'argv', arguments), \
                        patch.dict(os.environ, {'GITHUB_RUN_ATTEMPT': attempt,
                                                'REVIEW_PREPARATION_ATTEMPT': activation}), \
                        patch.object(ci, 'execute', return_value=0) as execute, \
                        patch('subprocess.run') as submit, redirect_stderr(log):
                    self.assertEqual(ci.main(), 0 if allowed else 1)
                if allowed:
                    execute.assert_called_once()
                    submit.assert_called_once()
                else:
                    execute.assert_not_called()
                    submit.assert_not_called()
                    self.assertIn('Re-run all jobs', log.getvalue())
                    self.assertIn('/review', log.getvalue())
                    value = json.loads(report.read_text())
                    self.assertFalse(value['complete'])
                    self.assertEqual(value['failure']['code'], 'partial_rerun_not_supported')

    def test_provider_http_status_survives_without_raw_provider_payload(self):
        results = [{'personality': role, 'model': 'fixture/model', 'status': 'failed',
                    'failure_code': 'provider_authentication_failed', 'error_type': 'ValueError',
                    'provider_http_status': 401, 'error': 'DO_NOT_EXPORT_PROVIDER_PAYLOAD'}
                   for role in ci.runner.ROLES]
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(ci.runner, 'metadata', return_value=info()), \
                patch.object(ci.runner, 'review_pr', return_value=(results, {
                    'unchanged': True, 'comparison_unchanged': True, 'comparison': COMPARISON})), \
                patch.dict(os.environ, {'OPENROUTER_API_KEY': 'synthetic-key'}):
            report = Path(tmp)/'report.json'; log = io.StringIO()
            with redirect_stderr(log):
                self.assertEqual(ci.execute('example/repo', '1', HEAD, 'public-default', report), 1)
            value = json.loads(report.read_text())
            self.assertTrue(all(role['failure'] == {'code': 'provider_authentication_failed',
                                                    'exception_type': 'ValueError', 'http_status': 401}
                                for role in value['roles']))
            self.assertIn('HTTP 401', log.getvalue())
            self.assertNotIn('DO_NOT_EXPORT_PROVIDER_PAYLOAD', report.read_text() + log.getvalue())

    def test_validation_diagnostics_export_only_source_free_codes(self):
        for code in ['file_inventory_mismatch', 'DO_NOT_EXPORT_PRIVATE_SOURCE', None]:
            results = [{'personality': role, 'model': 'fixture/model', 'status': 'failed',
                        'failure_code': 'invalid_assessment', 'error_type': 'AssessmentError',
                        'validation_code': code} for role in ci.runner.ROLES]
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(ci.runner, 'metadata', return_value=info()), \
                    patch.object(ci.runner, 'review_pr', return_value=(results, {
                        'unchanged': True, 'comparison_unchanged': True, 'comparison': COMPARISON})), \
                    patch.dict(os.environ, {'OPENROUTER_API_KEY': 'synthetic-key'}):
                report = Path(tmp)/'report.json'
                self.assertEqual(ci.execute('example/repo', '1', HEAD, 'public-default', report), 1)
                value = json.loads(report.read_text())
                for role in value['roles']:
                    self.assertEqual(role['failure'].get('validation_code'),
                                     code if code == 'file_inventory_mismatch' else None)
                self.assertNotIn('DO_NOT_EXPORT_PRIVATE_SOURCE', report.read_text())

    def test_input_boundary(self):
        self.assertEqual(ci.target('example/repo', '1', HEAD, 'public-default'), URL)
        for repository, number, head, profile in (
                ('../repo', '1', HEAD, 'public-default'),
                ('example/repo;id', '1', HEAD, 'public-default'),
                ('example/repo', '1;id', HEAD, 'public-default'),
                ('example/repo', '1', 'main', 'public-default'),
                ('example/repo', '1', HEAD, 'private')):
            with self.subTest(repository=repository, number=number, profile=profile):
                with self.assertRaises(ValueError): ci.target(repository, number, head, profile)

    def test_private_unknown_and_stale_rejected_before_review(self):
        cases = [(info(True), 'synthetic-key', 'pr_visibility_rejected'),
                 (info(None), 'synthetic-key', 'pr_visibility_rejected'),
                 ({**info(), 'head': {'sha': 'b'*40, 'repo': {'private': False}}},
                  'synthetic-key', 'pr_head_changed'),
                 (info(), '', 'provider_credentials_missing')]
        for data, key, code in cases:
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(ci.runner, 'metadata', return_value=data), \
                    patch.object(ci.runner, 'review_pr') as review, \
                    patch.dict(os.environ, {'OPENROUTER_API_KEY': key}):
                with self.assertRaises(ValueError):
                    ci.execute('example/repo', '1', HEAD, 'public-default', Path('unused'))
                report = Path(tmp)/'report.json'; log = io.StringIO()
                args = ['review', '--repository', 'example/repo', '--number', '1',
                        '--head', HEAD, '--report', str(report)]
                with patch.object(sys, 'argv', args), redirect_stderr(log):
                    self.assertEqual(ci.main(), 1)
                self.assertEqual(json.loads(report.read_text())['failure']['code'], code)
                self.assertIn(code, log.getvalue())
                self.assertEqual(report.stat().st_mode & 0o777, 0o600)
                review.assert_not_called()

    def test_expected_head_is_checked_again_before_source_collection(self):
        with patch.object(ci.runner, 'metadata', return_value=info()), \
                patch.object(ci.runner, 'prepare') as prepare:
            with self.assertRaisesRegex(ValueError, 'requested revision'):
                ci.runner.review_pr(URL, 'unused', public_only=True, expected_head='b'*40)
            prepare.assert_not_called()

    def test_report_and_environment_boundary(self):
        for status, unchanged in (('valid', True), ('failed', True), ('valid', False), ('valid', None)):
            with self.subTest(status=status, unchanged=unchanged), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                report = root / 'publish/review-report.json'
                def review(url, out, **kwargs):
                    self.assertEqual(kwargs, {'public_only': True, 'expected_head': HEAD, 'isolated': True, 'structured_output': True})
                    self.assertNotIn('GH_TOKEN', os.environ)
                    self.assertNotIn('NODE_OPTIONS', os.environ)
                    self.assertNotIn('OPENCODE_CONFIG', os.environ)
                    self.assertNotEqual(os.environ['HOME'], tmp)
                    results = []
                    for role in ci.runner.ROLES:
                        directory = out / role
                        directory.mkdir(parents=True)
                        (directory / 'assessment.json').write_text('{"summary":"Fixture assessment"}')
                        (directory / 'raw-secret.log').write_text('DO_NOT_EXPORT_RAW_EVIDENCE')
                        (directory / 'response.txt').write_text('EXACT_FAILED_RESPONSE')
                        (directory / 'schema.json').write_text('{"type":"object"}')
                        (directory / 'stderr.txt').write_text('UNRELATED_RUNTIME_SECRET')
                        results.append({'personality': role, 'model': 'fixture/model',
                                        'status': status, 'artifact_dir': str(directory),
                                        'failure_code': 'invalid_assessment',
                                        'error_type': 'ValidationError',
                                        'error': 'Blocking comments contradict the conclusion'})
                    return results, {'unchanged': unchanged, 'comparison_unchanged': unchanged,
                                     'comparison': COMPARISON}
                log = io.StringIO()
                with redirect_stderr(log), patch.object(ci.runner, 'metadata', return_value=info()), \
                        patch.object(ci.runner, 'review_pr', side_effect=review) as review_pr, \
                        patch.dict(os.environ, {'OPENROUTER_API_KEY': 'synthetic-key', 'GH_TOKEN': 'synthetic-token',
                                                'NODE_OPTIONS': 'synthetic', 'OPENCODE_CONFIG': 'synthetic'}):
                    original = os.environ.copy()
                    result = ci.execute('example/repo', '1', HEAD, 'public-default', report)
                    self.assertEqual(dict(os.environ), original)
                self.assertFalse(review_pr.call_args.args[1].exists())
                value = json.loads(report.read_text())
                self.assertEqual(result, 0 if status == 'valid' and unchanged is True else 1)
                self.assertEqual(value['complete'], result == 0)
                if status == 'failed':
                    self.assertTrue(all(role['failure'] == {'code': 'invalid_assessment',
                                                           'exception_type': 'ValidationError'}
                                        for role in value['roles']))
                else:
                    self.assertTrue(all('failure' not in role for role in value['roles']))
                self.assertNotIn('DO_NOT_EXPORT_RAW_EVIDENCE', report.read_text())
                self.assertNotIn('DO_NOT_EXPORT_RAW_EVIDENCE', log.getvalue())
                if status == 'failed':
                    self.assertIn('invalid_assessment (ValidationError)', log.getvalue())
                self.assertNotIn('artifact_dir', report.read_text())
                self.assertEqual(report.stat().st_mode & 0o777, 0o600)
                expected_files = [report]
                if status == 'failed':
                    diagnostics = report.with_name('review-failures.json')
                    expected_files.append(diagnostics)
                    records = json.loads(diagnostics.read_text())['roles']
                    self.assertEqual(len(records), len(ci.runner.ROLES))
                    for record in records:
                        self.assertEqual(record['assessment'], {'summary': 'Fixture assessment'})
                        self.assertEqual(record['response'], 'EXACT_FAILED_RESPONSE')
                        self.assertEqual(record['schema'], {'type': 'object'})
                        self.assertEqual(record['validation_error'], 'Blocking comments contradict the conclusion')
                    self.assertEqual(diagnostics.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(diagnostics.parent.stat().st_mode & 0o777, 0o700)
                    self.assertNotIn('UNRELATED_RUNTIME_SECRET', diagnostics.read_text())
                    self.assertNotIn('DO_NOT_EXPORT_RAW_EVIDENCE', diagnostics.read_text())
                    self.assertNotIn('Fixture assessment', report.read_text() + log.getvalue())
                    self.assertNotIn('Blocking comments contradict the conclusion', report.read_text() + log.getvalue())
                self.assertCountEqual(report.parent.iterdir(), expected_files)
                self.assertFalse(list(root.glob('**/raw-secret.log')))

    def test_report_identifies_and_rechecks_the_reviewed_comparison(self):
        for change, fresh in (('base', True), ('merge-base', False), ('base-ref', False),
                              ('base-repository', False), ('head', False), ('none', True),
                              ('unavailable', None)):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                initial = info()
                latest = copy.deepcopy(initial)
                merge_base = 'c'*40
                if change == 'base': latest['base']['sha'] = 'd'*40
                if change == 'base-ref': latest['base']['ref'] = 'stable'
                if change == 'base-repository': latest['base']['repo']['full_name'] = 'other/repo'
                if change == 'head': latest['head']['sha'] = 'f'*40
                current_merge_base = 'e'*40 if change == 'merge-base' else merge_base
                packet = {'head_sha': HEAD, 'base_sha': 'b'*40, 'merge_base_sha': merge_base}
                def assess(task, packet, role, model, out, *args, **kwargs):
                    out.mkdir(parents=True)
                    (out/'assessment.json').write_text('{"summary":"Fixture assessment"}')
                    return {'personality': role, 'model': model, 'status': 'valid',
                            'artifact_dir': str(out)}
                comparison = {'merge_base_commit': {'sha': current_merge_base}}
                with patch.object(ci.runner, 'metadata', side_effect=[initial, initial, latest]), \
                        patch.object(ci.runner, 'prepare', return_value=packet), \
                        patch.object(ci.runner, 'assess', side_effect=assess), \
                        patch.object(ci.runner, 'render_comment', return_value='Fixture report'), \
                        patch.object(pr_evidence, 'github', side_effect=OSError('unavailable')
                                     if change == 'unavailable' else None, return_value=comparison), \
                        patch.dict(os.environ, {'OPENROUTER_API_KEY': 'synthetic-key'}):
                    report = Path(tmp)/'report.json'
                    status = ci.execute('example/repo', '1', HEAD, 'public-default', report)
                self.assertEqual(status, 0 if fresh is True else 1)
                value = json.loads(report.read_text())
                self.assertEqual(value['complete'], fresh is True)
                self.assertEqual(value['base_sha'], 'b'*40)
                self.assertEqual(value['merge_base_sha'], merge_base)
                self.assertEqual(value['base_ref'], 'main')
                self.assertEqual(value['head_unchanged'], change != 'head')
                self.assertEqual(value['comparison_unchanged'], fresh)
                if change != 'unavailable':
                    self.assertEqual(value['current_comparison']['base_sha'], latest['base']['sha'])

    def test_ci_assessments_have_independent_state_and_keep_firewall_transport(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
                'OPENROUTER_API_KEY': 'synthetic-key', 'HTTPS_PROXY': 'http://firewall:8080',
                'GH_TOKEN': 'synthetic-token', 'XDG_DATA_HOME': '/shared/database'}):
            first = ci.runner.isolated_environment(Path(tmp)/'one', isolated=True)
            second = ci.runner.isolated_environment(Path(tmp)/'two', isolated=True)
            self.assertNotEqual(first['XDG_DATA_HOME'], second['XDG_DATA_HOME'])
            self.assertEqual(first['OPENROUTER_API_KEY'], 'synthetic-key')
            self.assertEqual(first['HTTPS_PROXY'], 'http://firewall:8080')
            self.assertNotIn('GH_TOKEN', first)
            with self.assertRaisesRegex(ValueError, 'proxy'):
                ci.runner.isolated_environment(Path(tmp)/'private', isolated=True, sensitive=True)

    def test_usage_includes_rejected_assessments_and_requires_every_role_total(self):
        for state in ('valid', 'rejected', 'missing', 'zero', 'negative', 'nan', 'infinity',
                      'boolean', 'string', 'overflow', 'missing-role', 'duplicate-role'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'assessment.json').write_text('{}')
                results = [{'personality': role, 'model': 'fixture/model', 'status': 'valid',
                            'artifact_dir': str(root), 'cost': 0.02,
                            'error': 'DO_NOT_EXPORT_SOURCE'} for role in [*ci.runner.ROLES, 'maintainer']]
                # Session totals include all completed continuations, not just the final message.
                results[0]['cost'] = 0.07
                if state == 'rejected':
                    results[0].update(status='failed', failure_code='invalid_assessment',
                                      error_type='ValueError')
                invalid = {'zero': 0, 'negative': -1, 'nan': float('nan'),
                           'infinity': float('inf'), 'boolean': True, 'string': '0.02', 'overflow': 1e308}
                if state in invalid:
                    results[0]['cost'] = invalid[state]
                if state == 'missing': results[0].pop('cost')
                if state == 'missing-role': results.pop()
                if state == 'duplicate-role': results[-1] = results[0]
                checked = {'unchanged': True, 'comparison_unchanged': True,
                           'comparison': COMPARISON, 'expected_roles': [*ci.runner.ROLES, 'maintainer']}
                usage = root / 'agent_usage.jsonl'
                usage.write_text('STALE_ATTEMPT')
                with patch.object(ci.runner, 'metadata', return_value=info()), \
                        patch.object(ci.runner, 'review_pr', return_value=(results, checked)), \
                        patch.dict(os.environ, {'OPENROUTER_API_KEY': 'synthetic-key'}):
                    status = ci.execute('example/repo', '1', HEAD, 'public-default',
                                        root / 'report.json', usage_report=usage)
                if state in ('valid', 'rejected'):
                    records = [json.loads(line) for line in usage.read_text().splitlines()]
                    self.assertAlmostEqual(sum(record['ai_credits'] for record in records), 17)
                    self.assertEqual(len(records), 6)
                    self.assertEqual(set(records[0]), {'ai_credits'})
                    self.assertNotIn('DO_NOT_EXPORT_SOURCE', usage.read_text())
                    self.assertEqual(usage.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(status, int(state == 'rejected'))
                else:
                    self.assertFalse(usage.exists(), 'Incomplete usage must preserve the native fallback')

    def test_oversized_report_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assessment = root / 'assessment.json'
            assessment.write_text(json.dumps({'summary': 'x' * ci.MAX_REPORT_BYTES}))
            results = [{'personality': role, 'model': 'fixture/model', 'status': 'valid',
                        'artifact_dir': str(root), 'cost': 0.02} for role in ci.runner.ROLES]
            with patch.object(ci.runner, 'metadata', return_value=info()), \
                    patch.object(ci.runner, 'review_pr', return_value=(results, {'unchanged': True, 'comparison_unchanged': True,
                                                                            'comparison': COMPARISON})), \
                    patch.dict(os.environ, {'OPENROUTER_API_KEY': 'synthetic-key'}):
                with self.assertRaisesRegex(ci.ReportTooLarge, '128 KiB'):
                    ci.execute('example/repo', '1', HEAD, 'public-default', root / 'report.json',
                               usage_report=root / 'review-usage.jsonl')
            self.assertFalse((root / 'report.json').exists())
            usage = [json.loads(line) for line in (root / 'review-usage.jsonl').read_text().splitlines()]
            self.assertEqual(sum(record['ai_credits'] for record in usage), 2 * len(ci.runner.ROLES))


if __name__ == '__main__':
    unittest.main()
