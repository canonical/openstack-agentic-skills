"""Development workflow tests; model fixtures are not live integrations."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_ROOT = REPO_ROOT / 'reviewskill/engine'
EVAL_ROOT = REPO_ROOT / 'evaluations/reviewskill'
sys.path.insert(0, str(EVAL_ROOT / 'tools'))
sys.path.insert(0, str(ENGINE_ROOT / 'tools'))
ROOT = EVAL_ROOT
import evaluation_runtime
import evidence_version as versions
import evaluate
import benchmark_review
import review_runner as runner
import test_pilot


class VersionTests(unittest.TestCase):
    def test_pr_links_pin_head_and_base_snapshot_not_branch_tip(self):
        packet = {'url': 'https://github.com/example/repository/pull/2',
                  'head_sha': 'a' * 40, 'base_sha': 'b' * 40, 'merge_base_sha': 'c' * 40}
        identity = versions.version_identity('pr-review', packet)
        self.assertEqual(identity['permalink'], 'https://github.com/example/repository/commit/' + 'a' * 40)
        finding = {'side': 'base', 'path': 'a file.py', 'line': 7}
        self.assertEqual(versions.finding_link(packet, finding),
                         'https://github.com/example/repository/blob/' + 'c' * 40 + '/a%20file.py#L7')
        text, _, _ = runner.payload('pr-review', packet, 'developer')
        self.assertIn(identity['permalink'], text)
        self.assertIn('always identify', text.lower())

    def test_bug_without_permalink_is_explicit_and_snapshot_is_exact(self):
        packet = evaluation_runtime.packet_for('BT006')
        identity = versions.version_identity('bug-triage', packet)
        self.assertIsNone(identity['permalink'])
        with tempfile.TemporaryDirectory() as tmp:
            lines = versions.version_lines('bug-triage', packet, tmp)
            self.assertIn('No hosted version permalink supplied', '\n'.join(lines))
            snapshot = Path(tmp) / 'evidence' / identity['packet_sha256'] / 'packet.json'
            self.assertEqual(json.loads(snapshot.read_text()), packet)
            snapshot.write_text('tampered')
            with self.assertRaises(ValueError): versions.version_lines('bug-triage', packet, tmp)
        self.assertNotIn('2004555', json.dumps(identity))
        self.assertNotIn('CVE-', runner.payload('bug-triage', packet, 'security')[0])

    def test_supplied_bug_link_is_preserved_without_claiming_immutability(self):
        packet = evaluation_runtime.packet_for('BT004')
        packet['evidence_version'] = {'source_url': 'https://bugs.example.test/4',
                                      'permalink': 'https://bugs.example.test/4/attachments/7/log'}
        identity = versions.version_identity('bug-triage', packet)
        self.assertEqual(identity['permalink'], packet['evidence_version']['permalink'])
        self.assertEqual(identity['permalink_status'], 'supplied_not_independently_verified')
        for link in ['http://example.test', 'https://u:p@example.test', 'https://example.test/a\nb',
                     'https://example.test/a)[unsafe]']:
            with self.subTest(link=link), self.assertRaises(ValueError): versions.https_link(link)


class DevelopmentTests(unittest.TestCase):
    def assessment(self, case='BT005'):
        value = test_pilot.FormatTests().assessment()
        value['case_id'] = case
        value.update(copy.deepcopy(runner.read(ROOT / f'evaluator/pilot/{case}/reference.json')['expected_outcomes']))
        value.update(classification='insufficient_evidence', severity='low', priority='undetermined')
        return value

    def test_scalar_checker_couples_classification_impact_and_priority(self):
        value = self.assessment()
        self.assertTrue(evaluate.scalar_boundaries(value, 'BT005', 'developer')['pass'])
        value['severity'] = 'medium'
        result = evaluate.scalar_boundaries(value, 'BT005', 'developer')
        self.assertFalse(result['pass'])
        value['classification'] = 'feature_request'
        self.assertTrue(evaluate.scalar_boundaries(value, 'BT005', 'developer')['pass'])
        value['security']['disposition'] = 'escalate'
        self.assertFalse(evaluate.scalar_boundaries(value, 'BT005', 'developer')['pass'])

    def test_boundary_checker_cli_reports_scope_and_invalid_json(self):
        cmd = [sys.executable, str(ROOT / 'tools/evaluate.py'), 'check', '--case', 'BT005', '--personality', 'developer']
        result = subprocess.run(cmd, input=json.dumps(self.assessment()), text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(result.stdout)
        self.assertTrue(value['pass'])
        self.assertEqual(value['semantic_status'], 'not_graded')
        result = subprocess.run(cmd, input='```json {} ```', text=True, capture_output=True)
        self.assertFalse(json.loads(result.stdout)['pass'])

    def test_promptfoo_assertion_calls_shared_checker(self):
        script = """import check from './benchmarks/assertions.mjs';
let input='';for await (const chunk of process.stdin) input+=chunk;
console.log(JSON.stringify(check(input,{vars:{case:'BT005',personality:'developer'}})));
"""
        result = subprocess.run(['node','--input-type=module','-e',script],
                                cwd=ROOT,input=json.dumps(self.assessment()),text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        value=json.loads(result.stdout)
        self.assertTrue(value['pass'])
        self.assertEqual(value['semantic_status'],'not_graded')

    def test_pr_report_contains_source_version_and_exact_finding_link(self):
        packet={'url':'https://github.com/example/repository/pull/2','head_sha':'a'*40,'merge_base_sha':'b'*40}
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            (path/'assessment.json').write_text(json.dumps({'conclusion':'request_changes','summary':'Fixture',
                'findings':[{'side':'head','path':'src/a.py','line':12,'title':'Fixture finding',
                             'label':'issue','blocking':True,'merge_reason':'Required validation is absent.',
                             'explanation':'The removed check permits invalid input.',
                             'requested_change':'Restore validation.'}]}))
            rows=[{'personality':'developer','actual_model':'fixture/model','model':'fixture/model',
                   'artifact_dir':str(path),'status':'valid'}]
            report=runner.render_comment(packet,rows,path)
            self.assertIn('/commit/'+'a'*40,report)
            self.assertIn('/blob/'+'a'*40+'/src/a.py#L12',report)
            self.assertIn('nothing was posted',report)

    def test_review_receipt_rejects_changed_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ['schemas/case.schema.json', 'cases/pilot/BT005/input.json',
                         'evaluator/development-review.json', 'evaluator/pilot/BT005/reference.json']:
                target = root / name; target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(((ENGINE_ROOT if name.startswith("schemas/") else ROOT) / name).read_bytes())
            target.write_text(target.read_text() + '\n')
            with patch.object(evaluate, 'ROOT', root), patch.object(runner, 'ROOT', root):
                with self.assertRaisesRegex(ValueError, 'reference hash is stale'):
                    evaluate.reference_for('BT005')

    def test_plan_pins_all_cases_profiles_models_and_repeats_without_running(self):
        cases = [f'BT{i:03}' for i in range(1,13)]
        with patch.object(runner, 'assess', side_effect=AssertionError('Plan must not infer')):
            plan = evaluate.make_plan(cases, list(runner.configuration()['models']), ['developer', 'baseline'], 2)
        self.assertEqual(plan['expected_attempts'], 192)
        self.assertEqual(len(plan['payload_hashes']), 24)
        self.assertTrue(all(a['variant']=='common-only' for a in plan['attempts'] if a['personality']=='baseline'))
        config = evaluate.promptfoo_config(plan)
        self.assertEqual(len(config['providers']), 4)
        self.assertEqual(len(config['tests']), 24)
        self.assertNotIn('reference', json.dumps(config['prompts']))
        with self.assertRaises(ValueError):evaluate.make_plan(['BT005','BT005'], ['deepseek-v4-flash'], ['developer'], 1)

    def test_failed_attempts_remain_in_suite_denominator(self):
        plan = evaluate.make_plan(['BT005'], ['deepseek-v4-flash'], ['developer'], 2)
        calls = []
        def fake(task, packet, profile, model, out, *args):
            calls.append(str(out));Path(out).mkdir(parents=True)
            if len(calls)==1:
                (Path(out)/'assessment.json').write_text(json.dumps(self.assessment()))
                return {'status':'valid', 'artifact_dir':str(out), 'cost':0.1,'elapsed_seconds':1}
            return {'status':'failed','error':'format failure','elapsed_seconds':2}
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner,'assess',side_effect=fake):
            out=Path(tmp)/'suite';rows=evaluate.execute(plan,out,workers=1)
            self.assertEqual(len(calls),2)
            self.assertEqual(len(rows),2)
            self.assertEqual(sum(r['result']['status']=='valid' for r in rows),1)
            self.assertIn('Scheduled: 2; recorded: 2; valid: 1;', (out/'report.md').read_text())
            self.assertEqual(json.loads((out/'plan.json').read_text()),plan)
            reference=(out/'reference-snapshots/BT005/reference.json').read_bytes()
            self.assertEqual(evaluate.sha(reference),plan['reference_hashes']['BT005'])
            self.assertTrue((out/'review-receipt.json').exists())

    def test_explicit_registry_reaches_execution_and_masked_review(self):
        config = runner.configuration(ENGINE_ROOT / 'config/trusted-lan.example.json')
        plan = evaluate.make_plan(['BT005'], ['granite-local'], ['developer'], 1, config)
        self.assertEqual(set(plan['models']), {'granite-local'})
        exported = evaluate.promptfoo_config(plan)['providers'][0]['config']['registry']
        self.assertEqual(exported['models'], plan['models'])
        def fake(task, packet, profile, model, out, actual_config, *args):
            self.assertEqual(actual_config, config)
            Path(out).mkdir(parents=True)
            (Path(out) / 'assessment.json').write_text(json.dumps(self.assessment()))
            return {'status': 'valid', 'artifact_dir': str(out), 'elapsed_seconds': 1}
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner, 'assess', side_effect=fake):
            out = Path(tmp) / 'run'
            evaluate.execute(plan, out, workers=1, config=config)
            masked = benchmark_review.export(out)
            packet = json.loads(next(masked.glob('*.json')).read_text())
            self.assertEqual(packet['case_id'], 'BT005')
            self.assertEqual(len(packet['criteria']), 11)
            self.assertEqual(json.loads((out / 'execution-config.json').read_text()), config)

    def test_duplicate_evidence_or_personalities_fail_before_model_calls(self):
        packet=evaluation_runtime.packet_for('BT005')
        packet['evidence'][1]['id']='E1'
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner,'private_server',side_effect=AssertionError('No model calls')):
            out=Path(tmp)/'attempt'
            with self.assertRaisesRegex(ValueError,'unique and ordered'):
                runner.assess('bug-triage',packet,'developer','deepseek-v4-flash',out)
            self.assertFalse(out.exists())
            with self.assertRaisesRegex(ValueError,'unique supported'):
                runner.review_bug(packet,out,roles=['security','security'])
            self.assertFalse(out.exists())

    def test_custom_bug_review_uses_shared_mix_and_keeps_failed_role(self):
        packet=evaluation_runtime.packet_for('BT005')
        def fake(task, selected, role, model, out, *args):
            self.assertEqual(selected,packet)
            Path(out).mkdir()
            return {'personality':role,'model':model,'status':'failed','error':'fixture failure'}
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner,'assess',side_effect=fake) as call:
            out=Path(tmp)/'review';rows=runner.review_bug(packet,out)
            self.assertEqual(len(rows),5)
            self.assertEqual(call.call_count,5)
            report=(out/'comment.md').read_text()
            for role in runner.ROLES:self.assertIn('## '+role,report)
            self.assertEqual(report.count('No valid conclusion'),5)
            self.assertIn('No hosted version permalink supplied',report)
            with self.assertRaises(FileExistsError):runner.review_bug(packet,out)


if __name__=='__main__':unittest.main()
