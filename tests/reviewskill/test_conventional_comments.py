"""Comment classification, evidence and merge-advice contracts; no model calls."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'reviewskill/engine/tools'))
import review_runner as runner
from jsonschema import ValidationError


def assessment():
    return {'head_sha': 'a'*40, 'personality': 'developer', 'summary': 'Review fixture',
            'conclusion': 'no_blocking_findings', 'findings': [], 'feedback': [],
            'security_notes': [], 'missing_context': [], 'reviewed_files': ['service.py'],
            'verification_boundary': 'Static fixture; no execution.'}


def feedback():
    return {'label': 'suggestion', 'blocking': False, 'merge_reason': None,
            'title': 'Keep the timeout conversion in one place', 'path': 'service.py',
            'line': 1, 'side': 'head', 'evidence': 'Both new call sites convert seconds.',
            'explanation': 'Duplicating the conversion makes the two paths easier to diverge.',
            'requested_change': 'Share the conversion between both call sites.',
            'verification_needed': None, 'missing_context_reference': None}


class ConventionalCommentsTests(unittest.TestCase):
    def setUp(self):
        self.packet = {'head_sha': 'a'*40, 'files': [
            {'path': 'service.py', 'head': {'line_count': 4}, 'base': None}]}
        self.schema = runner.schema_for('pr-review', 'developer')

    def validate(self, value):
        runner.validate_assessment(value, 'pr-review', self.packet, 'developer', self.schema)

    def test_suggestions_do_not_need_a_fabricated_defect_or_severity(self):
        value = assessment(); value['feedback'] = [feedback()]
        self.validate(value)
        for extra in ['severity', 'trigger', 'mechanism', 'consequence']:
            bad = copy.deepcopy(value); bad['feedback'][0][extra] = 'unexpected'
            with self.subTest(extra=extra), self.assertRaises(ValidationError):
                self.validate(bad)

    def test_questions_must_identify_one_declared_evidence_gap_by_id(self):
        value = assessment()
        gap = {'id': 'M1', 'description': 'Vendor API timeout contract is unavailable.'}
        question = dict(feedback(), label='question', missing_context_reference='M1')
        value.update(feedback=[question], missing_context=[gap])
        self.validate(value)
        for reference in (None, 'M2'):
            question['missing_context_reference'] = reference
            with self.subTest(reference=reference), self.assertRaises(runner.AssessmentError) as error:
                self.validate(value)
            self.assertEqual(error.exception.code, 'comment_metadata_invalid')
        for reference in ('', gap['description'], 'Vendor API timeout'):
            question['missing_context_reference'] = reference
            with self.subTest(reference=reference), self.assertRaises(ValidationError):
                self.validate(value)
        del question['missing_context_reference']
        with self.assertRaises(ValidationError):
            self.validate(value)
        value['feedback'] = [dict(feedback(), missing_context_reference='M1')]
        with self.assertRaises(runner.AssessmentError):
            self.validate(value)

    def test_gap_declarations_are_unambiguous_even_without_questions(self):
        value = assessment()
        gap = {'id': 'M1', 'description': 'Vendor API contract'}
        for gaps in ([gap, dict(gap, description='Some unrelated gap')], [gap, gap]):
            value['missing_context'] = gaps
            with self.subTest(gaps=gaps), self.assertRaises(runner.AssessmentError) as error:
                self.validate(value)
            self.assertEqual(error.exception.code, 'comment_metadata_invalid')
        for invalid in (gap['description'], {'id': 'M1'}, dict(gap, id=''),
                        dict(gap, description=''), dict(gap, description=' \t')):
            value['missing_context'] = [invalid]
            with self.subTest(gap=invalid), self.assertRaises(ValidationError):
                self.validate(value)
            with self.assertRaises(ValueError):
                runner.validate_review_comments(value)

    def test_feedback_requires_valid_changed_source_locations(self):
        for changes in [{'path': 'unprovided.py'}, {'line': 5}, {'side': 'base'}]:
            value = assessment(); value['feedback'] = [{**feedback(), **changes}]
            with self.subTest(changes=changes), self.assertRaises(runner.AssessmentError) as error:
                self.validate(value)
            self.assertEqual(error.exception.code, 'finding_location_invalid')

    def test_merge_reason_and_conclusion_must_agree(self):
        for conclusion, blocking, reason in [
                ('no_blocking_findings', True, 'Cannot safely merge without the change.'),
                ('request_changes', False, None),
                ('request_changes', True, None),
                ('no_blocking_findings', False, 'Contradictory advice'),
                ('needs_more_evidence', False, None)]:
            value = assessment(); value.update(conclusion=conclusion, feedback=[
                {**feedback(), 'blocking': blocking, 'merge_reason': reason}])
            with self.subTest(conclusion=conclusion, blocking=blocking, reason=reason), \
                    self.assertRaises(runner.AssessmentError):
                self.validate(value)

    def test_blocking_question_requires_more_evidence_not_a_proven_defect_verdict(self):
        value = assessment(); comment = feedback()
        comment.update(label='question', blocking=True, merge_reason='Compatibility is unresolved.',
                       missing_context_reference='M1')
        value.update(feedback=[comment], missing_context=[{'id': 'M1', 'description': 'Vendor API contract unavailable.'}],
                     conclusion='needs_more_evidence')
        self.validate(value)
        value['conclusion'] = 'request_changes'
        with self.assertRaises(runner.AssessmentError):
            self.validate(value)

    def test_issues_require_a_merge_reason_even_when_deferred_and_have_no_severity(self):
        for blocking, conclusion in [(False, 'no_blocking_findings'), (True, 'request_changes')]:
            value = assessment(); item = feedback()
            item.pop('missing_context_reference')
            item.update(label='issue', blocking=blocking,
                        merge_reason='Minor diagnostic defect can be corrected in a follow-up.'
                                     if not blocking else 'Required requests fail.',
                        trigger='When opening a connection', mechanism='Conversion is skipped',
                        consequence='Timeout uses the wrong unit', verification_needed='Test the timeout')
            value.update(findings=[item], conclusion=conclusion)
            with self.subTest(blocking=blocking):
                self.validate(value)
                for field in ['severity', 'priority']:
                    item[field] = 'P2'
                    with self.subTest(field=field), self.assertRaises(ValidationError):
                        self.validate(value)
                    item.pop(field)
                item['merge_reason'] = None
                with self.assertRaises(runner.AssessmentError):
                    self.validate(value)

    def test_policy_requirements_cannot_be_non_blocking(self):
        value = assessment()
        value.update(personality='maintainer', policy_findings=[{
            'label': 'chore', 'blocking': False, 'merge_reason': None,
            'summary': 'Missing rationale', 'explanation': 'The adaptation has no rationale.',
            'recommendation': 'Explain the adaptation.', 'missing_context_reference': None,
            'rule_id': 'backports.adaptation-explained', 'check_ids': ['backport:1']}])
        packet = {**self.packet, 'policy_rules': {'backports.adaptation-explained': 'Explain adaptations.'},
                  'maintainer_checks': [{'id': 'backport:1', 'status': 'adapted'}]}
        with self.assertRaises(runner.AssessmentError) as error:
            runner.validate_assessment(value, 'pr-review', packet, 'maintainer',
                                       runner.schema_for('pr-review', 'maintainer'))
        self.assertEqual(error.exception.code, 'comment_metadata_invalid')

    def test_legacy_comments_and_multiline_subjects_are_not_silently_reinterpreted(self):
        for changes in [{'label': None}, {'blocking': None}, {'title': 'subject\nnew paragraph'}]:
            value = assessment(); value['feedback'] = [{**feedback(), **changes}]
            with self.subTest(changes=changes), self.assertRaises((ValueError, ValidationError)):
                self.validate(value)

    def test_discussion_renders_explanation_action_and_optional_check_once(self):
        comment = feedback()
        comment.update(blocking=True, merge_reason='Shared policy must remain consistent.',
                       verification_needed='Test both call sites.')
        self.assertEqual(runner.comment_title(comment),
                         'suggestion (blocking): Keep the timeout conversion in one place')
        self.assertEqual(runner.comment_discussion(comment),
                         comment['explanation'] + '\n\n' + comment['requested_change']
                         + '\n\nBlocking reason: ' + comment['merge_reason']
                         + '\n\nVerification: Test both call sites.')
        comment.update(label='issue', blocking=False,
                       merge_reason='Minor diagnostic defect can be corrected in a follow-up.')
        discussion = runner.comment_discussion(comment)
        self.assertIn('Deferral reason: ' + comment['merge_reason'], discussion)
        self.assertNotIn('Blocking reason:', discussion)
