# Repository policy and Maintainer reviews

All PR targets, including `main`, receive Maintainer alongside the five
existing personalities. Maintainer assesses maintainability, compatibility,
repository conventions and the evidence needed to maintain and release the
change. Consumers need no policy file to enable it.

For targets matching `stable/*`, additional shared backport rules require an
upstream source or an explained direct stable fix, and an explanation for
adapted cherry-picks. The default source branch is `main`. These backport
requirements do not apply to `main` or other nonmatching targets.

An optional `.github/review-policy.yml` overrides these defaults. The collector
reads it and rule documents from the pinned target-branch commit, not the PR
head. Specify only the settings that differ, for example:

```yaml
version: 1
backports:
  source_branch: master
```

Backport settings merge with central defaults. `target_branches` replaces the
branch-pattern list and uses case-sensitive glob matching. Maintainer remains enabled
independently of these patterns unless `additional_roles` explicitly selects
another list.

To disable both automatic Maintainer selection and backport checks:

```yaml
version: 1
additional_roles: []
backports:
  target_branches: []
```

Overrides apply only to the target branch carrying the file. A PR cannot
change its own governing policy by modifying that file.

By default, tracked `AGENTS.md` and `CONTRIBUTING.md` are included when
present. Override `rule_sources` with up to four exact repository-relative
paths. Explicitly named files must exist. Sources must be regular UTF-8
files, at most 64 KiB each. Unsupported implicitly discovered documents are
omitted with a recorded warning; explicitly named files are required. Symlinks
are never followed. Remote includes, aliases, duplicate YAML keys, unknown
fields and unsupported versions are rejected.

Declare requirements that need structured policy findings explicitly:

```yaml
version: 1
additional_roles: [maintainer]
rule_sources: [AGENTS.md, CONTRIBUTING.md]
requirements:
  - id: commits.signoff
    description: Each commit must contain the project's required sign-off trailer.
```

Only list source files present in the target branch. Rule documents describe
project requirements; they cannot grant tools, select arbitrary models or
endpoints, change visibility policy or grant publication permissions.
MicroCeph's project conventions can be consumed from these files without
maintaining a duplicate copy in this engine. Common rules carry the
transferable evidence, scope, testing and persistence principles.

## Backport facts

The collector records PR commit messages and signature metadata. For
stable targets it resolves full `(cherry picked from commit SHA)` trailers
against the configured source branch in the same repository. Cross-repository
sources and source claims available only through PR links are not resolved.

Ordinary single-parent commits are replayed with `git merge-tree`, using
the source parent, source commit and candidate parent. A matching resulting
tree is `clean`; conflicts or a different tree are `adapted`. This proves
default replay equivalence, not which command the author originally ran.
Patch IDs alone are not used as proof. Merge/root commits, unavailable
history and unsupported custom merge drivers yield `unknown`.

No working tree is checked out. Git hooks, inherited Git configuration,
lazy fetching and external merge drivers cannot execute PR code during
replay. History collection is limited to 50 PR commits, a depth of 128 for
the source branch and depth two for candidate commits. Source claims outside
that fetched ancestry remain unknown without suppressing checks for other picks. Metadata
responses are capped at 512 KiB. Git transfers still depend on repository
size; these limits are not a strict network-byte budget.

Maintainer evaluates explanations using the description and commit messages.
An adaptation is not automatically wrong, and a missing source is not proof
of a modified pick. Unknown evidence remains visible. Sign-off presence
does not establish who supplied a human attestation.

Inspect local commits without a model call:

```sh
uv run --frozen python tools/review_runner.py check-backport \
  --repository /path/to/repository --source-ref main \
  --commits FULL_CANDIDATE_SHA
```

Exit codes are zero for clean picks, one for adaptations, and two when any
result is unknown. The command operates on available local objects. The
normal `prepare-pr` / `review-pr` collector fetches bounded evidence itself.

## Adding a personality

Add its prompt under `personalities/` and an entry in `personalities` in
`config/review.json`. Definitions contain `label`, `prompt`, `model` and
supported `tasks`; optional `legacy_model_role` names the route to inherit
from old scalar model maps. `policy_findings: true` enables structured policy output
for PR review. Maintainer is the first PR-only example. Prompt paths cannot
escape the installed personality directory.

CLI role validation, response identity/schema, model assignments and review
labels use this registry. `default_roles` controls the default selection.
Legacy operator configs with a scalar `roles` model map remain supported:
Maintainer inherits their Developer assignment unless explicitly overridden.
This keeps local-only and approved private routes under operator control.
Historical bug-triage defaults and evaluation matrices remain unchanged.

Request a role explicitly with `review-pr --roles maintainer`. For a hosted
model, `--structured-output` requests strict OpenRouter JSON Schema output;
CI always enables it. A new role's model must exist in the operator's model
configuration. Repository policy selects centrally registered roles and
cannot supply prompt files or model credentials.

## Results and freshness

Source defects retain file/line findings. `policy_findings` cite existing
rule IDs and collected check IDs and appear in the main review without
invented source locations or technical severity. The adaptation-rationale
rule requires collected evidence of an adapted pick. Reports retain the
effective policy hash, source revisions, selected roles and collected checks.

The collector rechecks policy content when the base advances. Unrelated
advances preserve freshness; changed requirements or an inconclusive recheck
make the review stale. Invalid configuration fails before inference. Missing
history can still produce a valid `needs_more_evidence` assessment. CI
publication remains informational `COMMENT`; no automatic merge vote is cast.

Deterministic Maintainer scenarios live outside the installed skill in
`evaluations/reviewskill/cases/maintainer/scenarios.json`. They exercise the
same Git analysis as the collector. Their review expectations are evaluation
criteria, not independently validated model-quality scores.
