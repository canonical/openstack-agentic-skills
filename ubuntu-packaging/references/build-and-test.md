# Build, test, and diagnose

Choose checks that exercise the change and record the exact source revision/version, Ubuntu series, architecture, candidate artifact, command, result, and log location. Use repository helpers and native invocations before assembling replacements.

## Evidence boundaries

| Check | Establishes | Does not establish |
| --- | --- | --- |
| Source/patch inspection and quilt application | Scope and applicability | Build or runtime behavior |
| Source package construction | Source artifact can be constructed | Binary build success |
| APT dependency simulation | Declared relationships resolve in the selected indexes/configuration | Dependency declarations cover all exercised code |
| Isolated native build, normally sbuild | Package builds with recorded archive dependencies | Installed behavior or upgrades |
| Lintian | Reported packaging diagnostics | Functional correctness |
| Autopkgtest against candidate binaries | Behavior covered by those tests | Untested integration paths |
| Baseline/candidate runtime or upgrade check | Observed regression/fix in that environment | Other architectures or deployment topologies |

For packaging changes, run the native package build unless the request is explicitly narrower; retain any blocked build as a gap. For metadata-only regeneration after a tested build, native source construction, relevant control generation, and exact comparison with the tested source can establish the limited change without repeating the binary build. Record changed paths/content and modes, tested and final revisions, artifact hashes, and which earlier evidence remains applicable. Label this as metadata-only validation, not a fresh binary build or runtime pass.

Inspect installed files and run relevant autopkgtests/runtime checks for behavioral changes. Test upgrades when maintainer scripts, conffiles, migrations, or service transitions are affected. Do not require a full deployment for a metadata-only change without a relevant risk.

Export orig tarballs using existing tooling (`git ubuntu export-orig`, with `--for-merge` only when applicable). Preserve requested versions. Use the source build configuration appropriate to the target. Flags bypassing clean/build-dependency checks must not be presented as native build validation. A host Python environment cannot establish availability inside sbuild.

## Dependency evidence

Evaluate final source `Build-Depends`, `Build-Depends-Indep` and `Build-Depends-Arch`, and generated binary `Depends`/`Pre-Depends`, using Debian version semantics. Preserve alternatives, architecture qualifiers/restrictions, and build profiles; one satisfiable alternative can satisfy a group. Compare the required binary versions and architectures with the [refreshed archive state](publication.md#refresh-the-archive-baseline), not the provider's source version alone.

Check the complete declared dependency set, including unchanged/unversioned dependencies and providers outside the candidate batch; do not stop at known new minima. A dependency present in a previous successful build may no longer be available. Report each unsatisfied relationship against the consumer's current indexes; the old build remains evidence only for its recorded environment.

Keep declared minima separate from versions incidentally present in `Installed-Build-Depends` or successful testbeds. Observed candidate dependencies may guide bootstrap ordering but are not additional minimum requirements or proof that Release cannot satisfy them. Record enabled pockets, PPAs, and supplied candidate binaries; success with Proposed/candidate dependencies does not establish success with Release dependencies alone. Check the exact relationship before reporting a blocker; use an isolated dependency-resolution/build/runtime check when the claimed compatibility requires it.

Check declaration completeness separately from archive availability. Trace imports exercised by native test discovery and supported shipped runtime paths to upstream requirements, including relevant `pyproject.toml` optional extras. An extra may be optional upstream while unconditional test discovery or a supported binary feature requires it. Map those exercised requirements to the appropriate build phase and generated binary dependencies; do not make every optional extra mandatory. An unchanged control/rules diff does not establish completeness or prove that a requirement was newly introduced; compare the baseline before attributing the omission.

Compare successful builds' `Installed-Build-Depends` and testbed contents with declared requirements. Accidental, transitive, or manually supplied dependencies can mask an omission. Reproduce the relevant discovery/import path in an isolated environment with the intended declared dependencies; for runtime claims, avoid importing test-only/build dependencies into the testbed. A passing APT simulation cannot detect an undeclared requirement, and a discovery import failure is not a test assertion failure. After an authorized correction, rerun the failed native boundary; do not suppress discovery or weaken tests to hide the missing requirement.

## Diagnose the failed stage

Locate whether failure occurred in chroot setup, dependency resolution, source clean/construction, compilation/tests, package installation, or runtime. Inspect the first relevant error and its consumer before editing.

- Setup/UID/mount/archive failures: diagnose the environment; do not modify the package to mask them or relax isolation.
- Missing dependency during `debian/rules clean`: inspect `Build-Depends` versus `Build-Depends-Indep` and source-build requirements. Installing it on the host is not a fix for the isolated build.
- Test failure: distinguish a real regression, archive compatibility problem, and environmental interference. Present evidence before proposing any test relaxation; obtain approval before weakening a test.

After a repair, rerun the failed boundary against the new candidate. Keep scoped runtime evidence separate from an unrelated blocked full build.

For runtime checks, verify the actual installed version and effective configuration: enabled vhost/service settings, executable paths, service status, responses, and relevant log changes. Do not infer live behavior from packaged configuration alone. Account for testbed cleanup; destructive autopkgtest backends require a disposable environment. Collect evidence before cleanup and avoid accidentally reporting residual conffiles as installed packages.

Finish when required checks pass or a concrete blocker prevents them. State the unexecuted check and what environment/command would close the gap; do not repeatedly retry an unchanged blocker.

## Sources

- [sbuild documentation](https://manpages.ubuntu.com/manpages/stonking/en/man1/sbuild.1.html)
- [autopkgtest documentation](https://manpages.ubuntu.com/manpages/stonking/en/man1/autopkgtest.1.html)

Match CLI flags to installed versions; the linked series is a documentation reference, not a build target.
