# Reusable PR reviews

The central [workflow](../../.github/workflows/review.md) calls the existing
OpenCode engine through [run.py](run.py). Consumer repositories
need only a reusable-workflow caller and an `OPENROUTER_API_KEY` secret.
Models inspect a pinned source packet; they cannot run tools or PR code.
The compiled workflow embeds its prompt sources, so consumers do not need
the central workflow Markdown files.

Copy [caller.yml](caller.yml) into a consumer's `.github/workflows/` and
replace `CENTRAL_WORKFLOW_SHA` with the full published central commit SHA.
Grant `actions: read`, `contents: read` and `pull-requests: write`. Pass the
named provider secret explicitly. The calling repository determines the PR
repository; callers cannot supply another repository, tooling ref, model
or endpoint. Manual dispatch requires the caller on its default branch.
The central repository must permit reusable-workflow access from consumers.

Maintainers are users with repository `write`, `maintain` or `admin` access,
checked through GitHub's permission API. Automatic reviews require both the
PR author and event actor to have one of those roles. Draft PRs are skipped;
marking them ready for review applies the normal automatic-review rules.
Other authors need a maintainer command in a new PR comment:

| Request | Behaviour |
| --- | --- |
| `/approve review FULL_HEAD_SHA` | Authorize and review that revision |
| `/review FULL_HEAD_SHA` | Start a fresh review of that revision |
| `/review` | Review the current head of a maintainer-authored PR |

External PR commands require the full lowercase 40-character SHA: a queued
command must not authorize a contributor's later push. Commands must occupy
the entire comment; edits and additional instructions are rejected. Only
`created` comments trigger admission. A different head requires a fresh command.
Manual dispatch is also maintainer-only and requires an explicit head SHA.
Explicit maintainer commands and manual dispatch can review drafts. These
requests do not enable automatic reviews on later pushes to a draft PR.

External contributor PRs that are ready for review receive a comment with
the exact approval and review commands for their current commit. Drafts
receive no approval notices. Each new push to a ready PR receives a fresh
notice; duplicate events for the same commit do not repeat it. Notices
never authorize a review.

Each admitted attempt retains a small `review-admission` artifact for 14
days. GitHub full reruns remove earlier artifacts. Preparation rebuilds the
receipt from the original event's full head SHA and rechecks the original
actor, rerun initiator, author policy, command and current head. Commands
without a SHA require a fresh command when the receipt is missing. Use
**Re-run all jobs** or a fresh `/review FULL_HEAD_SHA` comment. Partial
reruns are rejected before evidence collection or inference because gh-aw
retains the earlier activation's artifact names. Full reruns recheck
admission and produce a fresh artifact prefix. Pending executions and retries reject a deleted or edited command.
Status and denial reasons appear in the Actions logs; the gate does not post
comments or labels.

`public-default` uses the centrally pinned engine configuration. CI requests
strict JSON Schema output and requires routing to providers that support
the requested parameters. The response schema binds the pinned head, allowed finding paths and complete
changed-file inventory. Local schema, source-reference and completion checks
still apply to every response. Public fork PRs are supported when
both repositories have affirmative public metadata. Private, internal, missing-head and unknown-visibility PRs are
rejected before source collection. The runner checks the requested head
before collection and detects a head moving during collection. Reports
identify the head, base and merge-base SHAs, target branch and repository.
Freshness uses the target repository and branch, merge base and head.
Unrelated base-tip advances do not invalidate the reviewed diff; both base
tips remain recorded for provenance. A changed comparison, inconclusive
recheck or failed role makes the report incomplete and the run fail.
Findings still require human review.

For an added or deleted file, the packet replaces the diff hunk with a reference only when the matching head or base snapshot contains the full text. Otherwise it keeps Git’s diff, as it does for modified files. The packet byte limit still applies; the runner never truncates a snapshot to fit it.

The authoritative report is `review-report.json` in the artifact named
`review-report-RUN_ID-RUN_ATTEMPT`, capped at 128 KiB. Publication must
succeed for the job to pass. Failed roles include a failure code and
exception class in the report and logs, with source-free validation codes
(such as `file_inventory_mismatch` or `finding_location_invalid`) and numeric
HTTP status codes for provider errors. `review-failures.json` in the same artifact
retains failed responses, assessments, schemas and exact validation errors when
available. It is owner-only locally and secret-redacted before upload; raw diagnostics stay
out of PR comments and job logs. Earlier failures retain a small failure report,
including an HTTP status when available. Expected
refusals use `pr_head_changed`, `pr_visibility_rejected`,
`provider_credentials_missing` or `packet_too_large`; these still fail the
review before inference. Inference cancellation stops child commands and
removes unpublished temporary evidence. Attempt-specific names avoid
upload conflicts on partial retries. GitHub full reruns replace earlier
artifacts, so download reports before rerunning. The compiler
also retains standard diagnostic artifacts, including the `agent` bundle,
according to repository retention settings. Other model responses, raw packets,
bare Git repositories and OpenCode databases remain owner-only and temporary.
Fresh runs publish one consolidated GitHub review through gh-aw's
native safe-output handlers. The main review shows each reviewer's verdict
and all findings; up to ten findings are attached to code lines. Identical
findings from multiple reviewers share one inline comment. Comments use
RIGHT for head lines and LEFT for base lines, and the review is pinned to
the admitted commit. Native publication falls back to review-body content
when GitHub cannot anchor an inline comment. Each published run creates
a new review; earlier reviews remain in the PR history.

Reviews use the informational `COMMENT` event. Recommendations to change
the code appear in the summary, without casting an automatic approval or
request-changes vote. Partial reviews identify failed reviewers, link to diagnostics
and include only valid feedback; if none is valid, only an incomplete notice is
posted. CI passes only when all assessments and publication succeed. A stale or
uncheckable comparison or policy blocks publication. It is also disabled
when preparation belongs to another workflow attempt, preventing stale
artifacts from reposting reviews on partial reruns.

Comments use [Conventional Comments](https://conventionalcomments.org/) labels
and explicit blocking advice. Blocking comments and deferred issues require a
merge reason; policy requirements must block. Priority fields are not accepted.
Retained reports using the previous contract must be reassessed.

Models cannot post to GitHub. The trusted adapter formats validated
assessments and records review outputs; native gh-aw publishes them in a
separate job. The compiler grants PR write permission to the trusted
approval-notice, safe-output and conclusion jobs. Admission and inference
remain read-only, and model subprocesses receive no GitHub credentials.

The custom engine passes the one named OpenRouter key to OpenCode inside
the AWF sandbox. It uses direct OpenRouter access through the domain
firewall, rather than gh-aw's built-in inference credential proxy. The key
is available to the trusted runner and OpenCode processes, never included
in model prompts. The runner removes other credentials and config
overrides and isolates each assessment's state. Private review remains
unavailable here even when the standalone engine has an approved private
route. Anonymous public GitHub API access can hit rate limits.

The runner exports complete OpenCode session costs to gh-aw's standard
`agent_usage.jsonl` artifact, including costs from rejected assessments and
completed continuations. The daily guard uses these reported costs at 100 AI
credits per USD; they are not reconciled provider billing. The Actions summary
shows the total. Only numeric credit records are exported, with owner-only
permissions; no prompts, responses or source enter the usage artifact.

Every selected role must have a positive, finite session cost. Missing totals,
timeouts without exported sessions, and zero costs (which OpenCode can use when
pricing is unavailable) retain gh-aw's conservative per-run maximum estimate.
A partial total is never published as the whole review's usage. Existing runs
without accounting keep their estimates until they leave the rolling 24-hour
window. The daily and per-run limits are unchanged; daily admission is a
historical usage check, not a provider-side hard spending cap.

All PR targets receive Maintainer alongside the five existing reviewers.
Targets matching `stable/*` also receive shared backport requirements,
using `main` as the source branch. Optional target-branch `.github/review-policy.yml`
overrides the central defaults and can add registered roles. See
[repository policy](../../reviewskill/engine/docs/repository-policy.md).
Policy findings appear in the main review; source defects can appear inline.

Compile with `gh aw` v1.2.2:

```sh
gh aw compile review --no-check-update --no-logo --validate
uv run --project reviewskill/engine --frozen python -m unittest discover -s tests/reviewskill
node --test tests/reviewskill/*.test.*
```

Edit the Markdown sources and regenerate `review.lock.yml`; do not edit
the lock directly. The tooling is checked out under `.review-tooling` to
keep the central repository separate from the caller's Git identity.
The tooling checkout is pinned to the adapter commit,
independently of the consumer workflow pin. When changing the adapter, admission gate or
engine, commit that change first, update the checkout SHA in `review.md`,
and recompile. Publish both commits together so the pinned runtime exists.
This avoids executing caller or PR-head code and avoids a self-referential
commit pin.

For a local public review, supply `OPENROUTER_API_KEY` and run:

```sh
uv run --project reviewskill/engine --frozen python automation/review/run.py \
  --repository OWNER/REPO --number NUMBER --head FULL_HEAD_SHA \
  --report /tmp/review-report.json
```

Add `--check-only` to validate live visibility and revision without model
submission. Local CLI execution does not establish AWF or cross-repository
Actions compatibility. That boundary needs a published workflow and a run
from a separate consumer repository; no CI run is initiated by local tests.
