# Debian merges and sync assessment

Use git-ubuntu when the repository follows its imported-history model. Confirm installed command behavior and target refs; do not impose this history model on a different packaging repository.

## Assess the delta

Compare Ubuntu and Debian source versions (`rmadison <package>` and `rmadison -u debian <package>`), changelogs, and actual source changes. Account for each Ubuntu change as retained, modified, or demonstrably superseded. Preserve autopkgtest coverage; a failing patch or an empty commit alone does not prove equivalent behavior upstream. Propose a sync when no required Ubuntu delta remains, but do not silently change a requested merge into an archive sync.

Apply the [current archive baseline check](publication.md#refresh-the-archive-baseline) before declaring readiness. Reconcile intervening fixes, stronger test assertions, complete changelog history, and bug/author attribution. A similar patch title or passing weaker test does not establish equivalence; compare the affected behavior and assertions. Produce the final debdiff against the relevant current baseline and record its version explicitly.

Use an existing tracking bug when provided and the packaging team's branch convention. A missing bug does not authorize creating one; local preparation can use a descriptive branch without inventing a bug reference.

## Merge history boundaries

Use the verified Ubuntu base and Debian source ref in `git ubuntu merge start <ubuntu-ref> [<debian-ref>]`. Inspect the resulting refs rather than assuming the previous invocation left suitable tags:

- `old/ubuntu`: source Ubuntu version being reconstructed.
- `old/debian`: Debian base of that Ubuntu delta.
- `new/debian`: intended new Debian version.
- `reconstruct/<version>`: reconstructed old Ubuntu tree.
- `split/<version>`: logically separated commits retaining the old Ubuntu tree.
- `logical/<version>`: substantive old Ubuntu delta, with historical metadata removed.

Split cohesive changes, keeping patch and series edits together. At the split boundary, verify tree equivalence with `old/ubuntu`, then create `git ubuntu tag --split`. Clean the logical history of imports, changelog/maintainer metadata, and net-zero changes, then create `git ubuntu tag --logical`.

Verify the logical tree against the split tree: differences should be the specifically removed metadata hunks, not arbitrary changes to all of `debian/control`. The logical history excludes changelog commits; its tree can differ in changelog from the split tree. Never confuse these two assertions.

Rebase the logical delta with `git rebase -i --onto new/debian old/debian` only after verifying those refs and the private branch boundary. Resolve conflicts in the affected logical commit. Confirm source equivalence before dropping an apparently obsolete change. Keep rationale for dropped changes for the changelog.

Validate the patch stack in the appropriate patches-unapplied tree. Finish with `git ubuntu merge finish <ubuntu-ref> [<debian-ref>]` using the intended refs. Inspect generated changelog and metadata, preserving the tool's reconstruction structure. Account accurately for retained, dropped, and new changes; do not add unrelated fixes.

If start/finish fails, diagnose the state and consult the complete manual workflow below. Creating three tags alone does not reconstruct history. Verify reconstruction and split tree equivalence before continuing. Do not overwrite existing tags blindly. Restore untracked empty directories when needed for source fidelity, following the documented git-ubuntu procedure.

## Sources

- [Ubuntu merge process](https://ubuntu.com/project/docs/contributors/merging/merge-process/): history stages and checks.
- [Manual merge recovery](https://documentation.ubuntu.com/project/contributors/merging/merge-manually/): recovery when automation fails.
- [Merging overview](https://ubuntu.com/project/docs/contributors/merging/): current workflow and related sync guidance.

Consult current documentation for exceptions; examples using an old series are not instructions to select that series.
