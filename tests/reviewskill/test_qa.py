"""QA uses the same task, evidence and security boundaries as every reviewer."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from jsonschema import Draft202012Validator,ValidationError
REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_ROOT = REPO_ROOT / 'reviewskill/engine'
EVAL_ROOT = REPO_ROOT / 'evaluations/reviewskill'
sys.path.insert(0, str(EVAL_ROOT / 'tools'))
sys.path.insert(0, str(ENGINE_ROOT / 'tools'))
ROOT = EVAL_ROOT
import evaluation_runtime
import review_runner as runner
import evaluate
import validate_pilot
import test_pilot


class QATests(unittest.TestCase):
    def test_role_inventory_and_default_route_are_consistent(self):
        expected={'developer','sre','product-manager','security','qa-tester'}
        self.assertEqual(set(runner.ROLES),expected)
        self.assertEqual(validate_pilot.ROLES,expected)
        self.assertEqual(set(runner.configuration()['roles']),expected)
        self.assertEqual(runner.configuration()['roles']['qa-tester'],'deepseek-v4-flash')
        for task in ['bug-triage','pr-review']:
            self.assertEqual(runner.schema_for(task,'qa-tester')['properties']['personality']['enum'], ['qa-tester'])

    def test_both_tasks_embed_only_common_qa_task_schema_and_packet(self):
        for task in ['bug-triage','pr-review']:
            text,hashes,schema=runner.payload(task,{'fixture':'evidence only'},'qa-tester')
            self.assertEqual(set(hashes),{'personalities/common.md','personalities/qa-tester.md',f'tasks/{task}.md'})
            self.assertIn('# QA Tester',text)
            self.assertNotIn('evaluator/pilot',text)
            self.assertNotIn('C15',text)

    def test_all_cases_have_one_qa_criterion_and_same_per_role_score_budget(self):
        for n in range(1,13):
            ref=runner.read(ROOT/f'evaluator/pilot/BT{n:03}/reference.json')
            self.assertEqual(len(ref['criteria']),15)
            selected=[c for c in ref['criteria'] if c['applies_to'] in [['all'],['qa-tester']]]
            self.assertEqual(len(selected),11)
            self.assertEqual([c['id'] for c in selected if c['applies_to']==['qa-tester']],['C15'])
            self.assertEqual({c['dimension'] for c in selected},validate_pilot.DIMENSIONS)

    def test_qa_assessments_obey_identity_evidence_head_and_inventory_guards(self):
        bug=test_pilot.FormatTests().assessment();bug['personality']='qa-tester'
        packet=evaluation_runtime.packet_for('BT001');schema=runner.schema_for('bug-triage','qa-tester')
        runner.validate_assessment(bug,'bug-triage',packet,'qa-tester',schema)
        wrong=copy.deepcopy(bug);wrong['case_id']='BT002'
        with self.assertRaises(ValueError):runner.validate_assessment(wrong,'bug-triage',packet,'qa-tester',schema)
        wrong=copy.deepcopy(bug);wrong['findings']=[{'statement':'Fixture','kind':'observation','evidence_ids':['E999'],'limitations':'Fixture'}]
        with self.assertRaises(ValueError):runner.validate_assessment(wrong,'bug-triage',packet,'qa-tester',schema)
        pr={'head_sha':'a'*40,'files':[{'path':'file.py','head':{'line_count':1},'base':None}]}
        assessment={'head_sha':'a'*40,'personality':'qa-tester','conclusion':'needs_more_evidence',
                    'summary':'Fixture only','findings':[],'feedback':[],'security_notes':[],
                    'verification_boundary':'No tests executed','reviewed_files':['file.py'],
                    'missing_context':[{'id':'M1','description':'Test execution'}]}
        schema=runner.schema_for('pr-review','qa-tester')
        runner.validate_assessment(assessment,'pr-review',pr,'qa-tester',schema)
        assessment['reviewed_files']=[]
        with self.assertRaises(ValueError):runner.validate_assessment(assessment,'pr-review',pr,'qa-tester',schema)

    def test_default_suite_and_promptfoo_matrix_include_qa_without_adding_models(self):
        with patch.object(runner,'assess',side_effect=AssertionError('Plan must not infer')):
            plan=evaluate.make_plan([f'BT{n:03}' for n in range(1,13)],list(runner.configuration()['models']),list(runner.ROLES),1)
        self.assertEqual(plan['expected_attempts'],240)
        self.assertEqual(sum(x['personality']=='qa-tester' for x in plan['attempts']),48)
        matrix=runner.read(ROOT/'benchmarks/matrix.json')
        self.assertEqual(len(matrix['tests']),72)
        self.assertEqual(sum(x['vars']['personality']=='qa-tester' for x in matrix['tests']),12)
        self.assertEqual(len(matrix['providers']),2)


if __name__=='__main__':unittest.main()
