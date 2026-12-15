#!/usr/bin/env python3
"""Check a recorded Git revision and artifact hashes against a candidate.

Usage: python3 check_evidence.py record.json --repo /path/to/repo
       --candidate HEAD --artifact-dir /path/to/artifacts
Record schema: {"revision": "full commit ID", "artifacts": {"filename": "sha256"}}
Requires Python 3.11+ and Git. Writes JSON to stdout; exits 0 for matching trees,
clean checkout and matching artifacts, 1 for differences/invalid records,
2 for unavailable tools. Does not edit, checkout, build or test anything.
The record is supplied evidence, not proof that tests ran on that revision.
"""

import argparse
import json
from pathlib import Path
import re

from _common import digest_map, emit, require_command


def validate(args):
    record = json.loads(args.record.read_text())
    if not isinstance(record, dict) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}",
                                                       str(record.get("revision", ""))):
        raise ValueError("Record must contain a full tested commit ID")
    git = ["git", "--no-optional-locks", "-C", str(args.repo.resolve())]

    def revision(value):
        return require_command(git + ["rev-parse", "--verify", "--end-of-options",
                                      value + "^{commit}"])["stdout"].strip()

    tested = revision(record["revision"])
    candidate = revision(args.candidate)
    head = revision("HEAD")
    diff = require_command(git + ["diff", "--no-ext-diff", "--no-textconv", "--raw",
                                  "--no-renames", "--abbrev=40", tested, candidate, "--"])["stdout"]
    dirty = require_command(git + ["status", "--porcelain=v1", "--untracked-files=all"])["stdout"]
    artifacts = digest_map(args.artifact_dir.resolve(), record["artifacts"])
    return {"status": "passed" if not diff and not dirty and head == candidate else "failed",
            "tested_revision": tested, "candidate_revision": candidate,
            "checkout_revision": head, "worktree_changes": dirty, "diff": diff,
            "artifacts": artifacts, "test_execution": "not_checked",
            "metadata_only_equivalence": "not_checked"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    args = parser.parse_args()
    return emit(lambda: validate(args))


if __name__ == "__main__":
    raise SystemExit(main())
