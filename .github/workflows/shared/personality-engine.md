---
engine:
  id: personality-review
  version: "2.4.2"
  display-name: Personality review runner
  description: Independent packet-only assessments through the shared OpenCode engine
  auth:
    - role: api-key
      secret: OPENROUTER_API_KEY
  behaviors:
    capabilities:
      tools-allowlist: true
    installation:
      package-manager: npm
      package-name: '@opencode/cli'
      binary-name: opencode
      include-node-setup: true
      post-install-scripts: true
      step-name: Install pinned OpenCode CLI
      verify-command: opencode --version
      verify-step-name: Verify OpenCode installation
    network:
      defaults: [github.com, api.github.com, openrouter.ai]
    output-files:
      - /tmp/gh-aw/agent/review-report.json
      - /tmp/gh-aw/agent/review-failures.json
      - /tmp/gh-aw/agent/review-usage.jsonl
    execution:
      command-name: /tmp/gh-aw/review-venv/bin/python
      args: [.review-tooling/automation/review/run.py, --gh-aw-completion]
      step-name: Run personality review
      env:
        REVIEW_REPOSITORY: ${{ github.repository }}
        REVIEW_NUMBER: ${{ steps.review_authorization.outputs.number }}
        REVIEW_HEAD: ${{ steps.review_authorization.outputs.head }}
        REVIEW_PROFILE: ${{ inputs.profile }}
        REVIEW_PREPARATION_ATTEMPT: ${{ needs.pre_activation.outputs.review_preparation_attempt }}
---

The trusted runner gathers a pinned public PR packet and invokes five
independent roles. Models have no tools; workflow prompt text is unused.
