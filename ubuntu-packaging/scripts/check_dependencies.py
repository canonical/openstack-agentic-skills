#!/usr/bin/env python3
"""Simulate declared dependencies using APT and an existing isolated index snapshot.

Usage: python3 check_dependencies.py --apt-config /path/to/apt.conf
       --architecture amd64 --dsc candidate.dsc [--deb candidate.deb ...]
       [--build-mode all|arch|indep] [--profiles nocheck,cross]
Requires Python 3.11+, python3-debian, apt and dpkg. Writes JSON to stdout.
Exits 0 when simulations pass, 1 on failed resolution/input, 2 if tools cannot
complete. Does not refresh indexes, install/download packages or run tests.
Host installed packages are excluded. Index authentication/freshness and
undeclared requirements must be checked separately.
"""

import argparse
import os
from pathlib import Path
import shlex

from _common import command, emit, require_command, sha256


def validate(args):
    try:
        from debian.deb822 import Dsc
    except ImportError as exc:
        raise RuntimeError("python3-debian is required by the selected Python interpreter") from exc
    config = args.apt_config.resolve(strict=True)
    dsc_path = args.dsc.resolve(strict=True)
    inputs = {str(path): sha256(path) for path in
              [config, dsc_path, *(path.resolve(strict=True) for path in args.deb)]}
    dsc = Dsc(dsc_path.read_text())
    for field in ["Format", "Source", "Version", "Architecture"]:
        if not dsc.get(field, "").strip():
            raise ValueError(f"Source descriptor is missing {field}")
    base = ["-c", str(config), "-o", "Dir::State::status=/dev/null",
            "-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=",
            "-o", "Debug::NoLocking=true", "-o", "APT::Architecture=" + args.architecture]
    listing = require_command(["apt-config", *base, "shell", "LISTS", "Dir::State::lists/d"])
    words = shlex.split(listing["stdout"])
    if len(words) != 1 or not words[0].startswith("LISTS="):
        raise ValueError("Cannot locate configured APT lists")
    lists = Path(words[0].split("=", 1)[1]).resolve(strict=True)
    if lists == Path("/var/lib/apt/lists"):
        raise ValueError("Supply isolated APT lists, not the host's /var/lib/apt/lists")
    snapshot = {path.name: sha256(path) for path in sorted(lists.iterdir())
                if path.is_file() and path.name != "lock"}
    if not snapshot:
        raise ValueError("APT index snapshot is empty; refresh it before checking dependencies")
    suffixes = [""] + {"all": ["-Arch", "-Indep"], "arch": ["-Arch"],
                       "indep": ["-Indep"]}[args.build_mode]
    fields = {kind + suffix: str(dsc[kind + suffix]) for kind in ["Build-Depends", "Build-Conflicts"]
              for suffix in suffixes if kind + suffix in dsc}
    relationships = [value if name.startswith("Build-Depends") else "Conflicts: " + value
                     for name, value in fields.items() if value.strip()]
    apt = ["apt-get", *base, "--simulate", "--no-install-recommends", "--no-remove",
           "--host-architecture", args.architecture]
    if args.profiles:
        apt += ["--build-profiles", args.profiles]
    env = dict(os.environ, LC_ALL="C", APT_CONFIG=str(config))
    env.pop("DEB_BUILD_PROFILES", None)
    results = {}
    if relationships:
        results["build"] = command(apt + ["satisfy", "--", *relationships], env=env)
    if args.deb:
        paths = [str(path.resolve(strict=True)) for path in args.deb]
        results["binary"] = command(apt + ["install", "--", *paths], env=env)
    after = {path.name: sha256(path) for path in sorted(lists.iterdir())
             if path.is_file() and path.name != "lock"}
    if after != snapshot or any(sha256(path) != digest for path, digest in inputs.items()):
        raise ValueError("Inputs or APT index snapshot changed during simulation; rerun the check")
    return {"status": "passed" if all(r["returncode"] == 0 for r in results.values()) else "failed",
            "source": dsc.get("Source"), "version": dsc.get("Version"),
            "architecture": args.architecture, "build_mode": args.build_mode,
            "profiles": args.profiles, "declared_build_fields": fields,
            "inputs": inputs,
            "index_snapshot": snapshot, "simulations": results,
            "index_authentication": "not_checked", "index_freshness": "not_checked",
            "undeclared_requirements": "not_checked", "runtime": "not_checked"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apt-config", type=Path, required=True)
    parser.add_argument("--architecture", required=True)
    parser.add_argument("--dsc", type=Path, required=True)
    parser.add_argument("--deb", type=Path, action="append", default=[])
    parser.add_argument("--build-mode", choices=["all", "arch", "indep"], default="all")
    parser.add_argument("--profiles", default="")
    args = parser.parse_args()
    return emit(lambda: validate(args))


if __name__ == "__main__":
    raise SystemExit(main())
