"""Compiled workflow security invariants; compilation is checked separately."""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ReviewWorkflowTests(unittest.TestCase):
    def test_compiled_workflow_has_no_github_write_permissions(self):
        lock = (ROOT / '.github/workflows/review.lock.yml').read_text()
        self.assertNotRegex(lock, r'(?m)^\s+(?:contents|issues|pull-requests|actions|id-token): write')
        manifest = json.loads(next(line.split(': ', 1)[1] for line in lock.splitlines()
                                   if line.startswith('# gh-aw-manifest: ')))
        for action in manifest['actions']:
            self.assertRegex(action['sha'], r'^[0-9a-f]{40}$')
        for container in manifest['containers']:
            self.assertRegex(container['pinned_image'], r'@sha256:[0-9a-f]{64}$')
        self.assertNotIn('create_issue', lock)
        self.assertNotIn('add_comment', lock)

    def test_gate_precedes_inference_and_passes_only_the_admitted_head(self):
        lock = (ROOT / '.github/workflows/review.lock.yml').read_text()
        self.assertIn("needs.pre_activation.outputs.review_allowed == 'true'", lock)
        recheck = lock.index('name: Recheck authorization before inference')
        self.assertLess(lock.index('name: Restore the pinned admission receipt'), recheck)
        self.assertLess(lock.index('name: Install locked review dependencies'), recheck)
        self.assertLess(recheck, lock.index('name: Run personality review'))
        self.assertIn('if-no-files-found: error', lock)
        self.assertIn("if: github.run_attempt != 1", lock)
        self.assertIn("if: github.run_attempt == 1 && steps.review_request.outputs.allowed == 'true'", lock)
        self.assertNotIn('context: {...context', lock)
        self.assertIn('repo: context.repo', lock)
        caller = (ROOT / 'automation/review/caller.yml').read_text()
        self.assertIn('pull_request_target:', caller)
        self.assertIn('issue_comment:', caller)

    def test_report_publication_uses_current_attempt_and_fails_on_upload_errors(self):
        lock = (ROOT / '.github/workflows/review.lock.yml').read_text()
        upload = next((step for step in re.split(r'(?m)^      - ', lock)
                       if 'name: Publish review report\n' in step), None)
        self.assertIsNotNone(upload, 'Missing required attempt-specific report publication')
        self.assertIn("steps.redact_secrets.outcome == 'success'", upload)
        self.assertIn("steps.validate_recovery_envelopes.outcome == 'success'", upload)
        self.assertNotIn('continue-on-error: true', upload)
        self.assertIn('if-no-files-found: error', upload)
        self.assertIn('name: review-report-${{ github.run_id }}-${{ github.run_attempt }}', upload)
        self.assertIn('path: /tmp/gh-aw/agent/review-report.json', upload)
        self.assertLess(lock.index('id: redact_secrets'), lock.index('id: publish_review_report'))
        self.assertLess(lock.index('id: validate_recovery_envelopes'), lock.index('id: publish_review_report'))

    def test_prompt_sources_are_embedded_for_cross_repository_callers(self):
        lock = (ROOT / '.github/workflows/review.lock.yml').read_text()
        line = re.search(r'(?m)^          GH_AW_PROMPT_CONFIG: (.+)$', lock)
        self.assertIsNotNone(line)
        config = json.loads(json.loads(line[1]))
        self.assertFalse(any('author_file' in item for item in config['items']),
                         'Caller repositories do not contain the central workflow Markdown')
        self.assertIn('Run the trusted personality review adapter', lock)

    def test_runtime_is_central_pinned_and_inputs_are_environment_values(self):
        source = (ROOT / '.github/workflows/review.md').read_text()
        self.assertIn('checkout: false', source)
        self.assertIn('repository: canonical/openstack-agentic-skills', source)
        self.assertRegex(source, r'(?m)^      ref: [0-9a-f]{40}$')
        self.assertIn('persist-credentials: false', source)
        engine = (ROOT / '.github/workflows/shared/personality-engine.md').read_text()
        self.assertIn('REVIEW_REPOSITORY: ${{ github.repository }}', engine)
        for name, output in [('NUMBER', 'number'), ('HEAD', 'head')]:
            self.assertIn(f'REVIEW_{name}: ${{{{ steps.review_authorization.outputs.{output} }}}}', engine)
        self.assertIn('REVIEW_PROFILE: ${{ inputs.profile }}', engine)
        lock = (ROOT / '.github/workflows/review.lock.yml').read_text()
        self.assertNotIn('--exclude-env OPENROUTER_API_KEY', lock)
        self.assertIn('/tmp/gh-aw/review-venv/bin/python automation/review/run.py', lock)
        self.assertNotIn('refs/pull/', lock)
        self.assertNotIn('secrets: inherit', (ROOT / 'automation/review/caller.yml').read_text())


if __name__ == '__main__':
    unittest.main()
