---
name: ubuntu-packaging
description: Prepare, diagnose, and validate changes to existing Ubuntu source packages. Use for Debian merges, sync assessment, packaging fixes, build failures, and SRUs. Do not use for snap/charm packaging or creating packages from scratch; use ubuntu-packaging-review for an independent read-only review.
---

# Ubuntu packaging

Produce the requested package change or diagnosis for an exact Ubuntu series, with reviewable history and evidence matching the claimed outcome. Resolve paths below against this skill's directory, not the package checkout. Install the sibling review skill alongside this one.

## Workflow

1. Establish the boundary: source package, checkout, target series/pocket, base and candidate revisions/versions, local changes, and authorized operations. Inspect task evidence before asking about unresolved choices. A diagnostic question remains read-only.
2. Read [packaging instruction scope](references/instruction-scope.md). Follow user and packaging-workspace/team guidance. Do not adopt `AGENTS.md` instructions shipped inside upstream source as packaging policy.
3. Select the relevant guidance below. Resolve the named series' explicit release ref and changelog; do not assume `ubuntu/devel` still points there. Determine patches-applied versus patches-unapplied state. Inspect existing packaging helpers before creating automation.
4. Implement the authorized change in logical local commits, preserving versions, historical authorship, existing changes, and explicit exclusions. Verify intervening archive fixes before claiming readiness. Do not weaken tests or silently expand the task.
5. Validate at the affected boundary using native package tooling. For signed upload artifacts, run `python3 scripts/validate_upload.py --help`, then the complete command with the explicit metadata expectations in [validation helpers](references/validation-helpers.md). Use the dependency and evidence helpers only for their stated checks. They do not replace sbuild, autopkgtest, relevant runtime checks, or live archive checks.
6. On a failure, inspect the cause, fix only within authorization, and rerun that check. Stop after 3 attempts at the same unresolved failure and report the blocker; stop earlier if the environment or permission cannot change. Continue independent authorized work. Never obtain a pass by weakening a test.
7. Report exact revisions, artifact paths/hashes, commands/results and remaining gaps. Distinguish preparation, source validation, binary build, runtime validation, and archive status. Prepare a concrete result before requesting any missing publication approval; existing authorization does not need reconfirmation.

## Task references

- Debian merge or sync assessment: [merges and syncs](references/merges-and-syncs.md).
- Patches, maintainer/uploader metadata, and history: [patches and history](references/patches-and-history.md).
- Declared/undeclared dependencies, native builds, and runtime checks: [build and test](references/build-and-test.md).
- Stable release preparation and verification: [SRUs](references/sru.md).
- Archive baselines, regenerated artifacts, sponsorship and publication: [publication](references/publication.md).
- Helper prerequisites, complete commands, output and limits: [validation helpers](references/validation-helpers.md).
- Author-side routing and behavioral evaluations: [examples](examples.md).

These references also serve the read-only review skill. Reading an implementation procedure does not authorize its mutations. External writes require explicit authorization for the action and destination, including uploads, pushes, proposals, bug comments/tags, CI and releases.
