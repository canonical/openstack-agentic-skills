#!/usr/bin/env python3
"""Validate a signed source upload's integrity and explicit metadata expectations.

Usage: python3 validate_upload.py candidate_source.changes --source NAME
       --version VERSION --distribution SERIES --maintainer 'Name <email>'
       --changed-by 'Name <email>' [--original-maintainer 'Name <email>']
       [--keyring KEYRING]
Requires Python 3.11+, python3-debian, devscripts and dpkg-dev.
Writes JSON to stdout; exits 0 on pass, 1 on invalid input/check failure,
2 on unavailable tools. Extracts only into an automatically removed temporary
directory. Never builds, signs, uploads or changes the input artifacts.
"""

import argparse
from pathlib import Path
import tempfile

from _common import digest_map, emit, member, require_command, sha256


def checksums(root, metadata):
    entries = metadata.get("Checksums-Sha256", [])
    if len({entry["name"] for entry in entries}) != len(entries):
        raise ValueError("Duplicate checksum filenames")
    actual = digest_map(root, {entry["name"]: entry["sha256"] for entry in entries})
    for entry in entries:
        if member(root, entry["name"]).stat().st_size != int(entry["size"]):
            raise ValueError(f"Size mismatch: {entry['name']}")
    files = metadata.get("Files", metadata.get("Checksums-Md5", []))
    if set(actual) != {entry["name"] for entry in files}:
        raise ValueError("Files and Checksums-Sha256 do not describe the same artifacts")
    return actual


def expect(metadata, field, value, location):
    if metadata.get(field) != value:
        raise ValueError(f"{location}: expected {field}: {value}; found {metadata.get(field)!r}")


def validate(args):
    try:
        from debian.deb822 import BuildInfo, Changes, Deb822, Dsc
    except ImportError as exc:
        raise RuntimeError("python3-debian is required by the selected Python interpreter") from exc
    changes_path = args.changes.resolve()
    root = changes_path.parent
    changes_digest = sha256(changes_path)
    changes = Changes(changes_path.read_text())
    artifacts = checksums(root, changes)
    dsc_names = [name for name in artifacts if name.endswith(".dsc")]
    if len(dsc_names) != 1:
        raise ValueError("Expected exactly one .dsc in a source-only upload")
    dsc_path = member(root, dsc_names[0])
    dsc = Dsc(dsc_path.read_text())
    artifacts.update(checksums(root, dsc))
    buildinfo_paths = [member(root, name) for name in artifacts if name.endswith(".buildinfo")]
    for path in buildinfo_paths:
        buildinfo = BuildInfo(path.read_text())
        artifacts.update(checksums(root, buildinfo))
        expect(buildinfo, "Source", args.source, path.name)
        expect(buildinfo, "Version", args.version, path.name)
        expect(buildinfo, "Architecture", "source", path.name)
    expect(changes, "Architecture", "source", changes_path.name)
    for metadata, location in [(changes, changes_path.name), (dsc, dsc_path.name)]:
        for field, value in [("Source", args.source), ("Version", args.version),
                             ("Maintainer", args.maintainer)]:
            expect(metadata, field, value, location)
        if args.original_maintainer:
            expect(metadata, "Original-Maintainer", args.original_maintainer, location)
    expect(changes, "Distribution", args.distribution, changes_path.name)
    expect(changes, "Changed-By", args.changed_by, changes_path.name)
    verify = ["dscverify", "--no-conf"]
    if args.keyring:
        verify += ["--no-default-keyrings", "--keyring", str(args.keyring.resolve())]
    # dscverify checks referenced checksums; also verify each signed descriptor.
    signed = [changes_path, dsc_path]
    signed += buildinfo_paths
    signatures = [require_command(verify + [str(path)]) for path in signed]
    if changes_path.suffix != ".changes":
        raise ValueError("Expected a .changes filename")
    debdiff = member(root, changes_path.with_suffix(".debdiff").name)
    if not debdiff.stat().st_size:
        raise ValueError("Adjacent debdiff is empty")
    with tempfile.TemporaryDirectory(prefix="packaging-source-check-") as tmp:
        source = Path(tmp) / "source"
        require_command(["dpkg-source", "--no-copy", "-x", str(dsc_path), str(source)])
        control = source / "debian/control"
        if not control.resolve().is_relative_to(source) or not control.is_file():
            raise ValueError("Packaged debian/control is missing or escapes the source tree")
        metadata = next(Deb822.iter_paragraphs(control.read_text()), {})
        expect(metadata, "Source", args.source, "packaged debian/control")
        expect(metadata, "Maintainer", args.maintainer, "packaged debian/control")
        if args.original_maintainer:
            expect(metadata, "XSBC-Original-Maintainer", args.original_maintainer,
                   "packaged debian/control")
    artifacts[changes_path.name] = changes_digest
    artifacts[debdiff.name] = sha256(debdiff)
    digest_map(root, artifacts)
    return {"status": "passed", "source": args.source, "version": args.version,
            "artifacts": artifacts, "signatures": signatures,
            "debdiff_semantics": "not_checked", "binary_control": "not_checked",
            "binary_build": "not_checked", "runtime": "not_checked",
            "archive_readiness": "not_checked"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("changes", type=Path)
    for field in ["source", "version", "distribution", "maintainer", "changed-by"]:
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--original-maintainer")
    parser.add_argument("--keyring", type=Path)
    args = parser.parse_args()
    return emit(lambda: validate(args))


if __name__ == "__main__":
    raise SystemExit(main())
