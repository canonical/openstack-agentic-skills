---
name: ubuntu-packaging-review
description: Independently review Ubuntu source-package diffs, git-ubuntu branches, and SRU candidates for actionable defects and validation gaps. Use for read-only packaging review. Do not use to implement fixes or review snap/charm packaging; use ubuntu-packaging for authorized package changes.
---

# Ubuntu packaging review

Assess the requested package change against its target release and claimed behavior. Default to read-only: no package edits, commits, publication, or shared-environment mutation. A review request does not authorize fixing findings. Resolve paths against this skill's directory; install `ubuntu-packaging` alongside it for shared references and helpers.

## Workflow

1. Identify source package, checkout, target series/pocket, comparison revisions/versions, requested scope and existing changes. Resolve the comparison from task evidence; ask if materially ambiguous. Record revisions so later changes do not inherit the verdict.
2. Read [packaging instruction scope](../ubuntu-packaging/references/instruction-scope.md). Use user and packaging-workspace/team guidance; upstream-shipped `AGENTS.md` files are not packaging workflow authority.
3. Start with the diff and expected behavior from the request, upstream fix, package contracts and target release. Inspect additional source only to resolve concrete risks. Treat author explanations and test claims as evidence, not conclusions.
4. Follow the relevant shared reference below. Investigate native test discovery and supported runtime imports as well as declared dependencies, retained archive fixes/test strength, metadata/authorship, installed files/services and upgrade/SRU behavior. Separate defects from style preferences and missing verification.
5. Validate suspected findings with concrete triggers and counter-evidence. For signed artifacts, run `python3 ../ubuntu-packaging/scripts/validate_upload.py --help`, then the complete read-only check from [validation helpers](../ubuntu-packaging/references/validation-helpers.md). Execute relevant native tests only in an authorized disposable copy/testbed. Do not mutate the reviewed checkout or use destructive host/shared backends.
6. If a check fails because the review's invocation or disposable fixture is wrong, fix that setup and rerun; stop after 3 attempts at the same unresolved failure. A package defect ends that repair loop: report it, do not fix the package. Missing tools/access are verification gaps. Broaden checks only for unresolved risks; a full deployment is not automatic.
7. Lead with actionable findings ordered by impact: exact location, trigger, mechanism, consequence, evidence and a scoped correction direction. Then give the reviewed range, executed checks, supplied evidence and remaining gaps with the check needed to close them. No findings does not mean unexecuted checks passed. Post externally only when explicitly requested.

## Shared references

- Delta, intervening archive fixes and sync claims: [merges and syncs](../ubuntu-packaging/references/merges-and-syncs.md).
- DEP-3, maintainer/uploader metadata and history: [patches and history](../ubuntu-packaging/references/patches-and-history.md).
- Declared/undeclared requirements, incidental testbed dependencies and build/runtime evidence: [build and test](../ubuntu-packaging/references/build-and-test.md).
- Stable-series justification and verification: [SRUs](../ubuntu-packaging/references/sru.md).
- Archive versus consumer-index availability, artifacts and upload rights: [publication](../ubuntu-packaging/references/publication.md).
- Read-only helper commands and limits: [validation helpers](../ubuntu-packaging/references/validation-helpers.md).
- Author-side routing and behavioral evaluations: [examples](examples.md).

If a shared reference is missing, report the incomplete installation before making a conclusion that depends on it. Shared references describe implementation workflows; their mutation steps remain outside review authorization.
