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


class CIReviewTests(unittest.TestCase):
    def test_workflow_completion_requires_a_successful_review_and_submission(self):
        arguments = ['review', '--repository', 'example/repo', '--number', '1',
                     '--head', HEAD, '--gh-aw-completion']
        for status, check_only, raises, expected in (
                (0, False, False, 0), (1, False, False, 1),
                (0, True, False, 0), (0, False, True, 1)):
            with self.subTest(status=status, check_only=check_only, raises=raises), \
                    patch.object(sys, 'argv', arguments + (['--check-only'] if check_only else [])), \
                    patch.object(ci, 'execute', return_value=status), \
                    patch('subprocess.run', side_effect=subprocess.CalledProcessError(1, 'safeoutputs')
                          if raises else None) as submit:
                self.assertEqual(ci.main(), expected)
                if status == 0 and not check_only:
                    submit.assert_called_once_with(
                        ['safeoutputs', 'noop', json.dumps({'message': 'Review report written; findings are in the report artifact.'})],
                        check=True, capture_output=True)
                else:
                    submit.assert_not_called()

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
        for data in (info(True), info(None), {**info(), 'head': {'sha': 'b'*40,
                                                             'repo': {'private': False}}}):
            with self.subTest(data=data), patch.object(ci.runner, 'metadata', return_value=data), \
                    patch.object(ci.runner, 'review_pr') as review:
                with self.assertRaises(ValueError):
                    ci.execute('example/repo', '1', HEAD, 'public-default', Path('unused'))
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
                        results.append({'personality': role, 'model': 'fixture/model',
                                        'status': status, 'artifact_dir': str(directory),
                                        'failure_code': 'invalid_assessment',
                                        'error_type': 'ValidationError', 'error': 'DO_NOT_EXPORT_RAW_EVIDENCE'})
                    return results, {'unchanged': unchanged, 'comparison_unchanged': unchanged,
                                     'comparison': COMPARISON}
                log = io.StringIO()
                with redirect_stderr(log), patch.object(ci.runner, 'metadata', return_value=info()), \
                        patch.object(ci.runner, 'review_pr', side_effect=review), \
                        patch.dict(os.environ, {'OPENROUTER_API_KEY': 'synthetic-key', 'GH_TOKEN': 'synthetic-token',
                                                'NODE_OPTIONS': 'synthetic', 'OPENCODE_CONFIG': 'synthetic'}):
                    original = os.environ.copy()
                    result = ci.execute('example/repo', '1', HEAD, 'public-default', report)
                    self.assertEqual(dict(os.environ), original)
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
                self.assertEqual(list(report.parent.iterdir()), [report])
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

    def test_oversized_report_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assessment = root / 'assessment.json'
            assessment.write_text(json.dumps({'summary': 'x' * ci.MAX_REPORT_BYTES}))
            results = [{'personality': role, 'model': 'fixture/model', 'status': 'valid',
                        'artifact_dir': str(root)} for role in ci.runner.ROLES]
            with patch.object(ci.runner, 'metadata', return_value=info()), \
                    patch.object(ci.runner, 'review_pr', return_value=(results, {'unchanged': True, 'comparison_unchanged': True,
                                                                            'comparison': COMPARISON})), \
                    patch.dict(os.environ, {'OPENROUTER_API_KEY': 'synthetic-key'}):
                with self.assertRaisesRegex(ValueError, '128 KiB'):
                    ci.execute('example/repo', '1', HEAD, 'public-default', root / 'report.json')
            self.assertFalse((root / 'report.json').exists())


if __name__ == '__main__':
    unittest.main()
