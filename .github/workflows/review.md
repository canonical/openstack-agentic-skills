---
name: Personality PR review
on:
  workflow_call:
    inputs:
      pr-number:
        description: PR number for manual dispatch
        default: ''
        type: string
      head-sha:
        description: Expected head SHA for manual dispatch
        default: ''
        type: string
      profile:
        description: Centrally maintained review profile
        default: public-default
        type: string
    secrets:
      OPENROUTER_API_KEY:
        required: true
  permissions:
    actions: read
    contents: read
    pull-requests: read
  steps:
    - name: Check out trusted admission code
      uses: actions/checkout@v7.0.1
      with:
        repository: canonical/openstack-agentic-skills
        ref: dfb3366c6e604faa5405c583b74c8d75db7405ed
        path: .review-admission
        persist-credentials: false
    - name: Authorize and pin the review request
      id: review_request
      uses: actions/github-script@v9.0.0
      env:
        REQUEST_NUMBER: ${{ inputs.pr-number }}
        REQUEST_HEAD: ${{ inputs.head-sha }}
        RECEIPT_PATH: ${{ runner.temp }}/review-admission/request.json
      with:
        script: |
          const gate = require(process.env.GITHUB_WORKSPACE + '/.review-admission/automation/review/gate.cjs');
          await gate.main({
            api: async route => (await github.request('GET ' + route)).data,
            context: {repo: context.repo, eventName: context.eventName,
              actor: context.actor, payload: context.payload, runId: process.env.GITHUB_RUN_ID,
              runAttempt: process.env.GITHUB_RUN_ATTEMPT,
              triggeringActor: process.env.GITHUB_TRIGGERING_ACTOR},
            inputs: {number: process.env.REQUEST_NUMBER, head: process.env.REQUEST_HEAD},
            core, phase: 'prepare', receiptPath: process.env.RECEIPT_PATH
          });
    - name: Retain the approved revision for retries
      if: steps.review_request.outputs.allowed == 'true'
      uses: actions/upload-artifact@v7.0.2
      with:
        name: review-admission
        path: ${{ runner.temp }}/review-admission/request.json
        if-no-files-found: error
        retention-days: 14
permissions:
  contents: read
  pull-requests: read
if: needs.pre_activation.outputs.review_allowed == 'true'
jobs:
  agent:
    needs: [activation, pre_activation]
  safe_outputs:
    needs: [activation, agent, pre_activation]
  approval_notice:
    outputs:
      output: ''
    needs: pre_activation
    if: always() && needs.pre_activation.result == 'success'
    runs-on: ubuntu-slim
    concurrency:
      group: review-approval-notice-${{ github.repository }}-${{ github.event.pull_request.number || github.event.issue.number || github.run_id }}
      cancel-in-progress: false
    permissions:
      contents: read
      pull-requests: write
    steps:
      - name: Check out trusted notification code
        if: github.event_name == 'pull_request_target'
        uses: actions/checkout@v7.0.1
        with:
          repository: canonical/openstack-agentic-skills
          ref: dfb3366c6e604faa5405c583b74c8d75db7405ed
          path: .review-notice
          persist-credentials: false
      - name: Explain maintainer approval for contributor PRs
        if: github.event_name == 'pull_request_target'
        uses: actions/github-script@v9.0.0
        with:
          script: |
            const {notify} = require(process.env.GITHUB_WORKSPACE + '/.review-notice/automation/review/approval_notice.cjs');
            await notify({
              api: async route => (await github.request('GET ' + route)).data,
              context: {repo: context.repo, eventName: context.eventName, payload: context.payload},
              post: body => github.rest.issues.createComment({
                ...context.repo, issue_number: context.payload.number, body
              })
            });
  pre-activation:
    outputs:
      review_preparation_attempt: ${{ github.run_attempt }}
      review_allowed: ${{ steps.review_request.outputs.allowed }}
      review_head: ${{ steps.review_request.outputs.head }}
      review_number: ${{ steps.review_request.outputs.number }}
checkout: false
inlined-imports: true
strict: true
timeout-minutes: 40
imports: [shared/personality-engine.md]
engine:
  id: personality-review
network:
  allowed: [github.com, api.github.com, openrouter.ai]
sandbox:
  agent:
    id: awf
tools:
  github: false
safe-outputs:
  create-issue: false
  staged: ${{ needs.pre_activation.outputs.review_preparation_attempt != github.run_attempt }}
  threat-detection: false
  activation-comments: false
  report-failure-as-issue: false
  report-failed-jobs: false
  report-incomplete:
    create-issue: false
  noop:
    report-as-issue: false
  report-missing-tool:
    create-issue: false
  report-missing-data:
    create-issue: false
  submit-pull-request-review:
    max: 1
    allowed-events: [COMMENT]
    target: ${{ needs.pre_activation.outputs.review_number }}
    commit-id: ${{ needs.pre_activation.outputs.review_head }}
  create-pull-request-review-comment:
    max: 10
    target: ${{ needs.pre_activation.outputs.review_number }}
    commit-id: ${{ needs.pre_activation.outputs.review_head }}
steps:
  - name: Check out trusted central tooling
    uses: actions/checkout@v7.0.1
    with:
      repository: canonical/openstack-agentic-skills
      ref: dfb3366c6e604faa5405c583b74c8d75db7405ed
      path: .review-tooling
      persist-credentials: false
  - name: Prepare Python runtime
    uses: astral-sh/setup-uv@v10.3.3
    with:
      version: '0.11.18'
      enable-cache: false
  - name: Install locked review dependencies
    env:
      UV_PYTHON_INSTALL_DIR: /tmp/gh-aw/python
      UV_PROJECT_ENVIRONMENT: /tmp/gh-aw/review-venv
    run: uv sync --project .review-tooling/reviewskill/engine --frozen --python 3.12 --python-preference only-managed
pre-agent-steps:
  - name: Restore the pinned admission receipt
    uses: actions/download-artifact@v8.0.2
    with:
      name: review-admission
      path: ${{ runner.temp }}/review-admission
  - name: Recheck authorization before inference
    id: review_authorization
    uses: actions/github-script@v9.0.0
    env:
      REQUEST_NUMBER: ${{ inputs.pr-number }}
      REQUEST_HEAD: ${{ inputs.head-sha }}
      RECEIPT_PATH: ${{ runner.temp }}/review-admission/request.json
    with:
      script: |
        const gate = require(process.env.GITHUB_WORKSPACE + '/.review-tooling/automation/review/gate.cjs');
        await gate.main({
          api: async route => (await github.request('GET ' + route)).data,
          context: {repo: context.repo, eventName: context.eventName,
            actor: context.actor, payload: context.payload, runId: process.env.GITHUB_RUN_ID,
            runAttempt: process.env.GITHUB_RUN_ATTEMPT,
            triggeringActor: process.env.GITHUB_TRIGGERING_ACTOR},
          inputs: {number: process.env.REQUEST_NUMBER, head: process.env.REQUEST_HEAD},
          core, phase: 'execute', receiptPath: process.env.RECEIPT_PATH
        });
post-steps:
  - name: Record review AI credits
    id: record_review_usage
    if: always() && steps.redact_secrets.outcome == 'success' && steps.validate_recovery_envelopes.outcome == 'success'
    uses: actions/github-script@v9
    with:
      script: |
        const usage = require(process.env.GITHUB_WORKSPACE + '/.review-tooling/automation/review/usage.cjs');
        await usage.main({core});
  - name: Publish review report
    id: publish_review_report
    if: always() && steps.redact_secrets.outcome == 'success' && steps.validate_recovery_envelopes.outcome == 'success'
    uses: actions/upload-artifact@v7.0.2
    with:
      name: review-report-${{ github.run_id }}-${{ github.run_attempt }}
      path: |
        /tmp/gh-aw/agent/review-report.json
        /tmp/gh-aw/agent/review-failures.json
      if-no-files-found: error
      retention-days: 14
---

Run the trusted personality review adapter for the calling repository's
requested PR and head SHA. Retain the report and publish a summary with inline
findings through the native safe-output review handlers.
