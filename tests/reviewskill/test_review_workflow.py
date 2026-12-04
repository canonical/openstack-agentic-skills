"""Compiled workflow security invariants; compilation is checked separately."""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ReviewWorkflowTests(unittest.TestCase):
    def test_github_write_permissions_are_confined_to_trusted_publication_jobs(self):
        lock = (ROOT / '.github/workflows/review.lock.yml').read_text()
        jobs = dict(re.findall(r'(?ms)^  ([a-z_]+):\n(.*?)(?=^  [a-z_]+:\n|\Z)',
                               lock[lock.index('jobs:\n') + len('jobs:\n'):]))
        self.assertIn('approval_notice', jobs)
        self.assertIn('    needs:\n      - activation\n      - pre_activation', jobs['agent'])
        for name, job in jobs.items():
            if name == 'approval_notice':
                self.assertIn('pull-requests: write', job)
                self.assertIn('needs: pre_activation', job)
                self.assertNotIn('needs: activation', job)
                self.assertIn("if: always() && needs.pre_activation.result == 'success'", job)
                self.assertNotIn('OPENROUTER_API_KEY', job)
                self.assertIn('cancel-in-progress: false', job)
                self.assertIn('repository: canonical/openstack-agentic-skills', job)
                self.assertIn('path: .review-notice', job)
                self.assertIn('persist-credentials: false', job)
                self.assertEqual(job.count("if: github.event_name == 'pull_request_target'"), 2)
            elif name in {'safe_outputs', 'conclusion'}:
                # Native gh-aw gives its publication and conclusion jobs the
                # permissions required by enabled safe outputs, never the agent.
                self.assertIn('pull-requests: write', job)
                self.assertNotIn('OPENROUTER_API_KEY', job)
            else:
                self.assertNotRegex(job, r'(?m)^\s+(?:contents|issues|pull-requests|actions|id-token): write', name)
        self.assertEqual(len(re.findall(r'(?m)^\s+pull-requests: write', lock)), 3)
        self.assertNotRegex(lock, r'(?m)^\s+(?:contents|issues|actions|id-token): write')
        manifest = json.loads(next(line.split(': ', 1)[1] for line in lock.splitlines()
                                   if line.startswith('# gh-aw-manifest: ')))
        for action in manifest['actions']:
            self.assertRegex(action['sha'], r'^[0-9a-f]{40}$')
        for container in manifest['containers']:
            self.assertRegex(container['pinned_image'], r'@sha256:[0-9a-f]{64}$')
        self.assertNotIn('create_issue', lock)
        self.assertNotIn('add_comment', lock)

    def test_reviews_are_pinned_to_the_admitted_target_and_are_not_staged(self):
        lock = (ROOT / '.github/workflows/review.lock.yml').read_text()
        config = json.loads(json.loads(re.search(
            r'(?m)^          GH_AW_SAFE_OUTPUTS_HANDLER_CONFIG: (.+)$', lock)[1]))
        for name in ['submit_pull_request_review', 'create_pull_request_review_comment']:
            self.assertEqual(config[name]['target'], '${{ needs.pre_activation.outputs.review_number }}')
            self.assertEqual(config[name]['commit_id'], '${{ needs.pre_activation.outputs.review_head }}')
            self.assertNotEqual(config[name].get('staged'), True)
        self.assertEqual(config['submit_pull_request_review']['allowed_events'], ['COMMENT'])
        self.assertEqual(config['create_pull_request_review_comment']['max'], 10)
        job = lock[lock.index('\n  safe_outputs:\n'):]
        self.assertIn('      - pre_activation\n', job)
        self.assertIn('review_head: "${{ steps.review_request.outputs.head }}"', lock)
        self.assertIn('review_number: "${{ steps.review_request.outputs.number }}"', lock)
        self.assertIn('GH_AW_SAFE_OUTPUTS_STAGED: ${{ needs.pre_activation.outputs.review_preparation_attempt != github.run_attempt }}', job)

    def test_incomplete_reports_have_a_read_only_handler_and_still_fail(self):
        lock = (ROOT / '.github/workflows/review.lock.yml').read_text()
        line = re.search(r'(?m)^          GH_AW_SAFE_OUTPUTS_HANDLER_CONFIG: (.+)$', lock)
        self.assertIsNotNone(line)
        config = json.loads(json.loads(line[1]))
        self.assertIn('report_incomplete', config)
        self.assertNotIn('create_report_incomplete_issue', config)
        failure = next(step for step in re.split(r'(?m)^      - ', lock)
                       if 'name: Handle agent failure\n' in step)
        self.assertNotIn('continue-on-error: true', failure)
        record = next(step for step in re.split(r'(?m)^      - ', lock)
                      if 'name: Record incomplete\n' in step)
        self.assertIn('GH_AW_REPORT_INCOMPLETE_CREATE_ISSUE: "false"', record)

    def test_gate_precedes_inference_and_passes_only_the_admitted_head(self):
        lock = (ROOT / '.github/workflows/review.lock.yml').read_text()
        self.assertIn("needs.pre_activation.outputs.review_allowed == 'true'", lock)
        recheck = lock.index('name: Recheck authorization before inference')
        self.assertLess(lock.index('name: Restore the pinned admission receipt'), recheck)
        self.assertLess(lock.index('name: Install locked review dependencies'), recheck)
        self.assertLess(recheck, lock.index('name: Run personality review'))
        self.assertIn('if-no-files-found: error', lock)
        self.assertNotIn('Restore the original approved revision on rerun', lock)
        retain = next(step for step in re.split(r'(?m)^      - ', lock)
                      if 'name: Retain the approved revision for retries\n' in step)
        self.assertIn("if: steps.review_request.outputs.allowed == 'true'", retain)
        self.assertNotIn('github.run_attempt == 1', retain)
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
        self.assertIn('/tmp/gh-aw/agent/review-failures.json', upload)
        engine = (ROOT / '.github/workflows/shared/personality-engine.md').read_text()
        self.assertIn('/tmp/gh-aw/agent/review-failures.json', engine)
        self.assertIn('name: review-report-${{ github.run_id }}-${{ github.run_attempt }}', upload)
        self.assertIn('path: |\n            /tmp/gh-aw/agent/review-report.json', upload)
        self.assertLess(lock.index('id: redact_secrets'), lock.index('id: publish_review_report'))
        self.assertLess(lock.index('id: validate_recovery_envelopes'), lock.index('id: publish_review_report'))

    def test_custom_usage_is_retained_and_exported_before_daily_accounting(self):
        lock = (ROOT / '.github/workflows/review.lock.yml').read_text()
        engine = (ROOT / '.github/workflows/shared/personality-engine.md').read_text()
        self.assertIn('      - /tmp/gh-aw/agent/review-usage.jsonl', engine)
        usage = next(step for step in re.split(r'(?m)^      - ', lock)
                     if 'name: Record review AI credits\n' in step)
        self.assertIn("steps.redact_secrets.outcome == 'success'", usage)
        self.assertIn("steps.validate_recovery_envelopes.outcome == 'success'", usage)
        self.assertIn("/.review-tooling/automation/review/usage.cjs'", usage)
        self.assertNotIn('continue-on-error: true', usage)
        self.assertLess(lock.index('id: parse-token-usage'), lock.index('id: record_review_usage'))
        self.assertLess(lock.index('id: record_review_usage'), lock.index('collect_usage_artifact_files.sh'))
        self.assertNotIn('GH_AW_WRITE_EMPTY_USAGE: "true"', lock)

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
        pins = re.findall(r'(?m)^\s+ref: ([0-9a-f]{40})$', source)
        self.assertEqual(len(pins), 3)
        self.assertEqual(len(set(pins)), 1, 'Admission, notice and inference use the same trusted runtime')
        self.assertIn('path: .review-tooling', source)
        self.assertIn('uv sync --project .review-tooling/reviewskill/engine', source)
        self.assertIn("GITHUB_WORKSPACE + '/.review-tooling/automation/review/gate.cjs'", source)
        engine = (ROOT / '.github/workflows/shared/personality-engine.md').read_text()
        self.assertIn('REVIEW_REPOSITORY: ${{ github.repository }}', engine)
        for name, output in [('NUMBER', 'number'), ('HEAD', 'head')]:
            self.assertIn(f'REVIEW_{name}: ${{{{ steps.review_authorization.outputs.{output} }}}}', engine)
        self.assertIn('REVIEW_PROFILE: ${{ inputs.profile }}', engine)
        self.assertIn('REVIEW_PREPARATION_ATTEMPT: ${{ needs.pre_activation.outputs.review_preparation_attempt }}', engine)
        attempt = re.search(r'(?m)^      review_preparation_attempt: [\"\']?\$\{\{ github.run_attempt \}\}',
                            (ROOT / '.github/workflows/review.lock.yml').read_text())
        self.assertIsNotNone(attempt)
        lock = (ROOT / '.github/workflows/review.lock.yml').read_text()
        self.assertNotIn('--exclude-env OPENROUTER_API_KEY', lock)
        self.assertIn('/tmp/gh-aw/review-venv/bin/python .review-tooling/automation/review/run.py --gh-aw-completion', lock)
        self.assertNotIn('refs/pull/', lock)
        self.assertNotIn('secrets: inherit', (ROOT / 'automation/review/caller.yml').read_text())


if __name__ == '__main__':
    unittest.main()
