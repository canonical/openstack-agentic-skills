# Patches and local history

Inspect source format and existing packaging conventions first. For quilt-format packages, keep upstream source changes in `debian/patches/`; keep packaging metadata separate. Check whether the upstream fix already exists before backporting it.

Use existing quilt tooling. In a patches-unapplied tree, application can be checked with `QUILT_PATCHES=debian/patches quilt push -a --fuzz=0`; restore the initial application state afterward. Do not pop a user's pre-existing applied stack blindly. No patches is not a failed patch test.

For a new patch, use quilt new/add/refresh as appropriate and edit DEP-3 headers directly rather than opening an interactive editor with `quilt header -e`. Record accurate Description, Origin, author and forwarding/bug metadata where applicable; do not invent upstream acceptance. Use descriptive patch filenames following the packaging team's convention. Avoid refresh noise and unrelated generated files.

A patch failure requires inspection: context drift, changed implementation, already-applied fix, and wrong patch state need different responses. Test the relevant behavior before claiming equivalence or a fixed regression.

## Maintainer and uploader metadata

For an Ubuntu-specific delta, explicitly check `Maintainer` and `XSBC-Original-Maintainer` in `debian/control`: use the appropriate Ubuntu maintainer and retain the original Debian maintainer. Do not apply this conversion to a verbatim Debian sync. Verify the packaged control and signed source metadata too: `.dsc`/`.changes` must identify the intended maintainer, and generated source/binary control uses `Original-Maintainer` where the XSBC field is propagated. A source upload check alone does not verify binary control generation.

Honor the user's requested `DEBEMAIL` for new changelog signatures and resulting `.changes` `Changed-By`; verify the generated values. The signing key identifies the signer independently and must not silently select the changelog author. Preserve historical changelog signatures, patch authorship, and contributor attribution, including during sponsorship or regeneration. Scope identity overrides to the task; do not change global identity settings.

## Commit contract

Preserve original authorship and existing patches. A patch and its `series` entry are one logical unit. Related dependency and test-control changes may belong together when they implement one behavior; file count does not define commit count.

Keep maintainer/versioning boilerplate separate from substantive fixes. Routine maintainer metadata does not require a changelog entry. Keep changelog edits separate, retaining git-ubuntu reconstruction requirements for merges. For a simple fix/SRU, finish with a changelog-only commit; use the user's requested subject.

Rewrite incorrect commits on a private feature branch rather than piling on corrective commits. Do not rewrite shared history without explicit authorization. Inspect status and the exact commit range first; preserve unrelated work.

Use factual concise subjects and follow packaging-workspace rules for body wrapping and attribution trailers. Preserve contributor attribution; do not invent an agent/model identity or replace it with a fixed example. Do not change global identity or signing configuration to bypass a local problem.

Verify final diff, history, source version/distribution (`dpkg-parsechangelog`), and patch contents. These checks supplement the native build/test boundary.

## Source

[DEP-3 patch tagging guidelines](https://dep-team.pages.debian.net/deps/dep3/) define patch metadata. Branch naming, attribution and review conventions come from the user and packaging workspace, as described in [instruction scope](instruction-scope.md).
