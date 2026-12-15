# Publication, sponsorship, and status

Load this reference for archive-baseline/readiness checks, artifact preparation, publication actions, or archive status work. No instruction here authorizes external writes.

Before an authorized write, verify the exact destination, source version, branch/tag revisions, artifact paths, and relevant validation. If approval is missing, present the concrete prepared operation and evidence. Existing authorization for the same operation does not require repeated confirmation.

## Refresh the archive baseline

Before declaring readiness, refresh the named series' source publications AND relevant binary versions/build/publication state in Release and Proposed, plus any intended PPA or additional pocket. Record the query time, archive, pocket, and architecture. A preparation inventory, imported ref, or source publication alone can be stale or omit unavailable binaries. If current access is unavailable, qualify readiness against the dated snapshot and identify the missing live check.

Distinguish Launchpad's binary `Published` record from availability in the dependency consumer's signed APT indexes. Refresh those indexes for the intended mirror, pockets, components, architecture, and pinning; check visible versions and dependency resolution with that configuration in an isolated APT state/testbed. If Launchpad and APT disagree, record both observations and the index timestamp: the required version is not yet available to that consumer. Do not assume publication propagation is complete, claim a cause without evidence, or bypass signature verification. Wait for index availability and recheck resolution before clearing the dependency blocker.

Compare the candidate with intervening source revisions; preserve their fixes, stronger tests, changelog history, and attribution as described in [merges and syncs](merges-and-syncs.md). Choose and record the relevant current comparison baseline, keeping additional historical comparisons clearly labelled. Evaluate dependency availability using [dependency evidence](build-and-test.md#dependency-evidence).

## Prepare artifacts

Use native source export/build tooling and inspect `.dsc`, `.changes`, changelog distribution/version, and referenced artifacts. Determine whether orig tarballs must be included for the destination (`-sa` when appropriate) and whether `-v<last-published-version>` is needed for changelog coverage. Do not mechanically reuse merge flags for every SRU.

Check [maintainer and uploader metadata](patches-and-history.md#maintainer-and-uploader-metadata), including the user's `DEBEMAIL` independently of the signing key. Verify intended signing identity rather than assuming sbuild selected it. Do not print credentials or change global signing configuration.

When regenerating upload artifacts within the authorized scope, update their revision/path pointers in inventories, reports, stage lists, and generator inputs together. Keep an adjacent debdiff for each active source upload against its recorded baseline; regenerate and check the checksum manifest, signatures/referenced checksums, and native source extraction. Retain superseded artifacts separately from active upload lists. Retire resolved holds in both generated outputs and their generators so rerunning a helper cannot restore a stale hold; preserve unresolved holds. Keep variant-specific changes (Ubuntu/PPA) explicit. Bind carried-forward test evidence to its actual tested revision as described in [build and test](build-and-test.md#evidence-boundaries).

Report current series-specific packageset membership separately from effective upload rights. Absence from one packageset does not rule out another applicable right; confirm those rights or identify sponsorship as needed rather than inferring total permission from membership alone.

## Publish only within authorization

Push the explicit branch and required review tags to the verified remote; avoid broad pushes. For git-ubuntu MPs, validate the actual target and reviewer against current tooling/documentation. The historical `debian/sid` workaround for LP #1976112 is conditional, not a universal target.

If a PPA is requested, confirm its intended owner/name and relevant architectures. Creating a PPA, changing its settings, uploading, posting test evidence, and moving an MP to needs-review are external writes. Do not bundle them into authorization for local packaging work.

Use `dput` or the existing upload helper only for the verified `.changes` artifact and destination. Check the upload outcome and subsequent builds/publications; a command exit alone is not proof of archive availability.

## Read-only status

Distinguish submitted/uploaded, accepted, published source, built binaries, published binaries for relevant architectures, and migration to Release (or SRU release). Report the observed stage and its evidence; an upload marker or acceptance is not publication. Uploaded-but-unpublished candidates do not satisfy archive dependencies. Even a published source or successful build is insufficient until required binaries are published and available to the intended resolver. Wait for those dependencies before submitting dependent stages when the declared relationships require them. Trace autopkgtest/migration status separately; availability in Proposed does not mean Release users receive the package or the bug is fixed.

## Sources

- [Ubuntu merging workflow](https://ubuntu.com/project/docs/contributors/merging/): current PPA and MP guidance.
- [Proposed migration](https://ubuntu-archive-team.ubuntu.com/proposed-migration/)
- [Pending SRUs](https://ubuntu-archive-team.ubuntu.com/pending-sru.html)
