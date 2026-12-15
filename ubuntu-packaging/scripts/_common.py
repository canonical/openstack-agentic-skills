"""Shared I/O for read-only packaging checks; no shell execution or global setup."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def member(root, name):
    """Reject traversal and symlink references before opening artifact members."""
    if not isinstance(name, str) or not name or Path(name).name != name or name in (".", ".."):
        raise ValueError(f"Invalid artifact filename: {name!r}")
    path = root / name
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or symlink artifact: {name}")
    return path


def digest_map(root, expected):
    if not isinstance(expected, dict) or not expected:
        raise ValueError("Expected a nonempty artifact filename-to-SHA256 mapping")
    actual = {}
    for name, digest in expected.items():
        path = member(root, name)
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"Invalid SHA256 for {name}")
        actual[name] = sha256(path)
        if actual[name] != digest:
            raise ValueError(f"SHA256 mismatch: {name}")
    return actual


def command(argv, *, env=None):
    try:
        result = subprocess.run(argv, text=True, capture_output=True, timeout=120,
                                env=dict(os.environ, LC_ALL="C") if env is None else env)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Cannot complete {argv[0]}: {exc}") from exc
    return {"command": list(map(str, argv)), "returncode": result.returncode,
            "stdout": result.stdout, "stderr": result.stderr}


def require_command(argv):
    result = command(argv)
    if result["returncode"]:
        raise ValueError(f"{argv[0]} failed: {result['stdout']}{result['stderr']}")
    return result


def emit(check):
    """All reports go to stdout; 0 pass, 1 failure, 2 incomplete/tool error."""
    try:
        result = check()
        code = 0 if result["status"] == "passed" else 1
    except RuntimeError as exc:
        result, code = {"status": "not_checked", "error": str(exc)}, 2
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result, code = {"status": "failed", "error": str(exc)}, 1
    result["checked_at"] = datetime.now(timezone.utc).isoformat()
    print(json.dumps(result, indent=2))
    return code
