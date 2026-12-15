# Validation helpers

The CLIs work with ordinary files and native tools; they do not depend on OpenCode, Codex, or another agent API. Run from the installed `ubuntu-packaging` directory, or use absolute script paths. Install both skills as siblings so review can reuse them.

Prerequisites: Python 3.11+, `python3-debian`, `devscripts`, `dpkg-dev`, `apt`, and `git`. Native fixture tests also need `gnupg` and `make`. Use the distro Python that can import `debian.deb822`. Check installed tool help for version support; provisioning dependencies requires the task's normal authorization. No script changes global configuration or installs packages.

Check reports are JSON on stdout: exit 0 means the documented check passed, 1 means a failed check or invalid input, and 2 means invocation/tool completion is unavailable. Command-line usage errors go to stderr. Redirect stdout to a task evidence directory when persistence is wanted. `not_checked` fields are deliberate limits, not passes. None of these helpers decides overall upload readiness.

## Signed source artifacts

Supply exact expected identities; the signer is verified separately by `dscverify`:

```sh
python3 scripts/validate_upload.py /path/to/package_source.changes \
  --source source-package --version 1.2-0ubuntu1 --distribution noble \
  --maintainer 'Ubuntu Developers <ubuntu-devel-discuss@lists.ubuntu.com>' \
  --changed-by 'Contributor Name <contributor@example.org>' \
  --original-maintainer 'Debian Team <team@example.org>' \
  --keyring /path/to/trusted-uploaders.gpg
```

Use the intended maintainer for the package; omit `--original-maintainer` for a verbatim Debian sync where no conversion is requested. Omitting `--keyring` uses dscverify's standard keyrings. There is no signature-bypass option. The helper checks signed descriptors, referenced SHA256/size metadata, source-only target fields, packaged control after native `dpkg-source` extraction, and an adjacent nonempty `.debdiff`. It emits an artifact hash mapping.

It does not establish the debdiff's semantic correctness or current archive baseline, generated binary control, binary build or runtime behavior. Inspect the diff and run relevant checks separately. It can read orig archives adjacent to the `.dsc` even when not included in the upload's `.changes`. Artifact references must be regular files with plain basenames, not symlinks or paths outside that directory.

## Declared dependency resolution

Prepare and authenticate a current isolated APT index snapshot with the intended series, mirror, components, pockets and pinning. Its configuration should explicitly set `Dir::State::lists`, `Dir::Etc::sourcelist`, `Dir::Etc::sourceparts`, and preference paths; disable unrelated config fragments using `Dir::Etc::parts` and `Dir::Etc::main`. Use `APT_CONFIG=/absolute/path/apt.conf apt-get update` in that disposable environment and retain its successful authentication log. Do not bypass signature checks.

```sh
python3 scripts/check_dependencies.py \
  --apt-config /path/to/isolated/apt.conf --architecture amd64 \
  --dsc /path/to/candidate.dsc --deb /path/to/candidate_all.deb
```

Repeat `--deb` for the binary set; omit it for a source-only assessment. `--build-mode arch` or `indep` selects the build phase; the default checks both. `--profiles nocheck,cross` sets explicit profiles when those match the intended build. The helper passes complete selected build dependencies/conflicts to native APT `satisfy`, and binary files to simulated APT `install`. APT handles alternatives, epochs, virtual providers, architecture qualifiers and conflicts. It excludes host installed packages and writes no package/cache state.

The report includes commands, resolver logs and hashes of the consumed index files. Index freshness/authentication are not established by simulation; neither are undeclared imports, actual installation, binary/runtime correctness, or Launchpad publication. No matching build relationships is a vacuous declared check, not a successful build. Compare `.buildinfo` and exercised code separately for requirements accidentally supplied by earlier testbeds.

## Evidence continuity

At the time of a build/test, retain the exact source commit and artifact SHA256 mapping with its command, result and log. The helper accepts the small common portion of that evidence:

```json
{
  "revision": "0123456789abcdef0123456789abcdef01234567",
  "artifacts": {"package.deb": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}
}
```

Use real hashes, not these illustrative values. `validate_upload.py` emits a compatible `artifacts` mapping for source validation records; it is not binary test evidence.

```sh
python3 scripts/check_evidence.py /path/to/record.json \
  --repo /path/to/package-checkout --candidate HEAD \
  --artifact-dir /path/to/artifacts
```

The helper checks recorded files, resolves commits, reports raw tree differences including modes, and requires a clean checkout at the candidate. A difference fails continuity, even for metadata; inspect it to determine whether prior evidence still applies. It does not prove the supplied revision was tested or classify changes as harmless. It cannot reconcile arbitrary report schemas or generator holds: inspect and update those pointers under the authorized workflow.

## Author-side checks

From the repository root:

```sh
python3 -m unittest discover -s ubuntu-packaging/tests -v
```

The tests run actual helper CLIs with disposable signed source uploads, synthetic offline APT indexes and Git repositories. They create a temporary signing key without touching the user's keyring and do not install packages. These are helper integration tests, not validation of real OpenStack packages or agent routing.

When `openstack-skillwriting` from PR #11 is available, also run its `scripts/validate_skill.py` against each skill. Evaluate the prompts in each skill's `examples.md` separately; passing structural validation does not demonstrate behavior.
