"""Exercise the helper CLIs with native Debian/APT tools and disposable fixtures."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
MAINTAINER = "Ubuntu Developers <ubuntu-devel-discuss@lists.ubuntu.com>"
ORIGINAL = "Example Debian Team <debian@example.invalid>"
AUTHOR = "Example Contributor <contributor@example.invalid>"


def run(argv, cwd=None, env=None):
    return subprocess.run(argv, cwd=cwd, env=env, text=True, capture_output=True, check=True)


class Helpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.env = dict(os.environ, GNUPGHOME=str(cls.root / "gnupg"))
        Path(cls.env["GNUPGHOME"]).mkdir(mode=0o700)
        run(["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", "",
             "--quick-generate-key", "Fixture Signer <signer@example.invalid>",
             "ed25519", "sign", "0"], env=cls.env)
        cls.addClassCleanup(subprocess.run, ["gpgconf", "--kill", "gpg-agent"],
                            env=cls.env, capture_output=True)
        listing = run(["gpg", "--with-colons", "--list-secret-keys"], env=cls.env).stdout
        cls.key = next(line.split(":")[9] for line in listing.splitlines()
                       if line.startswith("fpr:"))
        cls.keyring = cls.root / "fixture.gpg"
        with cls.keyring.open("wb") as stream:
            subprocess.run(["gpg", "--export", cls.key], env=cls.env,
                           stdout=stream, check=True)
        source = cls.root / "source"
        (source / "debian/source").mkdir(parents=True)
        (source / "debian/source/format").write_text("3.0 (native)\n")
        (source / "debian/control").write_text(
            f"Source: audit-demo\nSection: misc\nPriority: optional\nMaintainer: {MAINTAINER}\n"
            f"XSBC-Original-Maintainer: {ORIGINAL}\nStandards-Version: 4.7.0\n\n"
            "Package: audit-demo\nArchitecture: all\nDescription: validation fixture\n")
        (source / "debian/changelog").write_text(
            "audit-demo (1.0) noble; urgency=medium\n\n  * Fixture.\n\n"
            f" -- {AUTHOR}  Mon, 14 Sep 2026 10:00:00 +0000\n")
        (source / "debian/rules").write_text("#!/usr/bin/make -f\n%:\n\ttrue\n")
        (source / "debian/rules").chmod(0o755)
        run(["dpkg-buildpackage", "-S", "-us", "-uc"], cwd=source)
        run(["debsign", "--no-conf", "-k" + cls.key,
             str(cls.root / "audit-demo_1.0_source.changes")], env=cls.env)
        (cls.root / "audit-demo_1.0_source.debdiff").write_text("Fixture comparison\n")

    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.path = Path(self.work.name)

    def cli(self, script, *args, code=0):
        result = subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)],
                                text=True, capture_output=True)
        self.assertEqual(code, result.returncode, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def upload(self, directory=None, *extra, code=0):
        return self.cli("validate_upload.py", (directory or self.root) / "audit-demo_1.0_source.changes",
                        "--source", "audit-demo", "--version", "1.0", "--distribution", "noble",
                        "--maintainer", MAINTAINER, "--changed-by", AUTHOR,
                        "--original-maintainer", ORIGINAL, "--keyring", self.keyring,
                        *extra, code=code)

    def test_signed_source_metadata_and_signer_are_separate(self):
        result = self.upload()
        self.assertEqual("passed", result["status"])
        self.assertEqual("not_checked", result["binary_build"])
        self.assertIn("audit-demo_1.0.dsc", result["artifacts"])

    def test_wrong_changelog_identity_fails(self):
        result = self.upload(None, "--changed-by", "Signer <signer@example.invalid>", code=1)
        self.assertIn("Changed-By", str(result))

    def test_missing_verifier_is_not_a_pass(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "validate_upload.py"),
             str(self.root / "audit-demo_1.0_source.changes"), "--source", "audit-demo",
             "--version", "1.0", "--distribution", "noble", "--maintainer", MAINTAINER,
             "--changed-by", AUTHOR], env=dict(os.environ, PATH=""),
            text=True, capture_output=True)
        self.assertEqual(2, result.returncode, result.stdout + result.stderr)
        self.assertEqual("not_checked", json.loads(result.stdout)["status"])

    def copy_upload(self):
        for path in self.root.glob("audit-demo_*"):
            shutil.copyfile(path, self.path / path.name)

    def test_corrupt_artifact_fails(self):
        self.copy_upload()
        with (self.path / "audit-demo_1.0.tar.xz").open("ab") as stream:
            stream.write(b"corrupt")
        self.upload(self.path, code=1)

    def test_missing_adjacent_debdiff_fails(self):
        self.copy_upload()
        (self.path / "audit-demo_1.0_source.debdiff").unlink()
        self.upload(self.path, code=1)

    def test_unsigned_source_is_rejected(self):
        self.copy_upload()
        path = self.path / "audit-demo_1.0_source.changes"
        text = path.read_text()
        path.write_text(text.split("\n\n", 1)[1].split("-----BEGIN PGP SIGNATURE-----")[0])
        self.upload(self.path, code=1)

    def test_parent_path_in_changes_is_rejected(self):
        self.copy_upload()
        path = self.path / "audit-demo_1.0_source.changes"
        path.write_text(path.read_text().replace("audit-demo_1.0.tar.xz", "../outside.tar.xz"))
        result = self.upload(self.path, code=1)
        self.assertIn("filename", str(result))

    def apt_fixture(self, depends):
        lists = self.path / "lists"
        (lists / "partial").mkdir(parents=True)
        # Synthetic cached index; no network, installation or trust-policy changes.
        (lists / "fixture.invalid_dists_noble_main_binary-amd64_Packages").write_text(
            "Package: available\nVersion: 1:2.0-1\nArchitecture: amd64\n"
            "Filename: pool/available.deb\nSize: 1\nDescription: fixture\n\n"
            "Package: provider\nVersion: 1\nArchitecture: amd64\n"
            "Provides: virtual-api (= 2)\nFilename: pool/provider.deb\n"
            "Size: 1\nDescription: fixture\n\n")
        (self.path / "sources.list").write_text("deb https://fixture.invalid noble main\n")
        config = self.path / "apt.conf"
        config.write_text(
            'Dir::Etc::parts "-";\nDir::Etc::main "-";\n'
            f'Dir::Etc::sourcelist "{self.path}/sources.list";\n'
            'Dir::Etc::sourceparts "-";\nDir::Etc::preferences "-";\n'
            'Dir::Etc::preferencesparts "-";\n'
            f'Dir::State::lists "{lists}";\n')
        dsc = self.path / "input.dsc"
        dsc.write_text("Format: 3.0 (native)\nSource: fixture\nVersion: 1\n"
                       "Architecture: any\n" + depends + "\n")
        return config, dsc

    def dependencies(self, config, dsc, *extra, code=0):
        return self.cli("check_dependencies.py", "--apt-config", config,
                        "--architecture", "amd64", "--dsc", dsc, *extra, code=code)

    def test_alternatives_epochs_and_virtual_providers(self):
        config, dsc = self.apt_fixture(
            "Build-Depends: missing | available (>= 1:1.0), virtual-api (>= 2)")
        result = self.dependencies(config, dsc)
        self.assertEqual("not_checked", result["undeclared_requirements"])

    def test_unchanged_missing_dependency_is_not_hidden(self):
        config, dsc = self.apt_fixture("Build-Depends-Indep: vanished")
        result = self.dependencies(config, dsc, code=1)
        self.assertIn("vanished", str(result))

    def test_architecture_and_profiles(self):
        config, dsc = self.apt_fixture(
            "Build-Depends: vanished [arm64], absent <!nocheck>, available:any <nocheck>")
        self.dependencies(config, dsc, "--profiles", "nocheck", code=1)
        # :any is not satisfiable for available without an appropriate Multi-Arch field.
        dsc.write_text(dsc.read_text().replace("available:any", "available"))
        self.dependencies(config, dsc, "--profiles", "nocheck")

    def test_arch_only_does_not_require_indep_dependencies(self):
        config, dsc = self.apt_fixture("Build-Depends-Indep: vanished")
        self.dependencies(config, dsc, "--build-mode", "arch")

    def test_empty_source_is_not_a_vacuous_pass(self):
        config, dsc = self.apt_fixture("Build-Depends: available")
        dsc.write_text("")
        self.dependencies(config, dsc, code=1)

    def test_build_conflicts_are_checked(self):
        config, dsc = self.apt_fixture(
            "Build-Depends: available\nBuild-Conflicts: available")
        self.dependencies(config, dsc, code=1)

    def test_dependency_text_cannot_be_an_apt_option(self):
        config, dsc = self.apt_fixture("Build-Depends: --help")
        self.dependencies(config, dsc, code=1)

    def test_binary_dependency_is_checked(self):
        config, dsc = self.apt_fixture("Build-Depends: available")
        package = self.path / "binary"
        (package / "DEBIAN").mkdir(parents=True)
        (package / "DEBIAN/control").write_text(
            f"Package: candidate\nVersion: 1\nArchitecture: all\nMaintainer: {AUTHOR}\n"
            "Depends: undeclared-in-source\nDescription: fixture\n")
        deb = self.path / "candidate.deb"
        run(["dpkg-deb", "--build", str(package), str(deb)])
        self.dependencies(config, dsc, "--deb", deb, code=1)

    def evidence_fixture(self):
        repo = self.path / "repo"
        repo.mkdir()
        run(["git", "init", "-q", str(repo)])
        for field, value in [("user.name", "Fixture"), ("user.email", "fixture@example.invalid"),
                             ("commit.gpgsign", "false")]:
            run(["git", "config", field, value], cwd=repo)
        (repo / "control").write_text("original\n")
        run(["git", "add", "control"], cwd=repo)
        run(["git", "commit", "-qm", "Fixture"], cwd=repo)
        revision = run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        artifact = self.path / "binary.deb"
        artifact.write_bytes(b"recorded artifact")
        record = self.path / "evidence.json"
        record.write_text(json.dumps({"revision": revision,
                                     "artifacts": {artifact.name: hashlib.sha256(artifact.read_bytes()).hexdigest()}}))
        return repo, record

    def evidence(self, repo, record, code=0):
        return self.cli("check_evidence.py", record, "--repo", repo,
                        "--candidate", "HEAD", "--artifact-dir", self.path, code=code)

    def test_evidence_matches(self):
        repo, record = self.evidence_fixture()
        self.evidence(repo, record)

    def test_changed_revision_does_not_inherit_evidence(self):
        repo, record = self.evidence_fixture()
        (repo / "control").write_text("changed maintainer\n")
        run(["git", "commit", "-qam", "Metadata"], cwd=repo)
        result = self.evidence(repo, record, code=1)
        self.assertIn("control", result["diff"])

    def test_dirty_checkout_fails_even_at_same_revision(self):
        repo, record = self.evidence_fixture()
        (repo / "extra").write_text("unrecorded")
        self.evidence(repo, record, code=1)

    def test_mode_only_change_is_reported(self):
        repo, record = self.evidence_fixture()
        (repo / "control").chmod(0o755)
        run(["git", "commit", "-qam", "Mode"], cwd=repo)
        result = self.evidence(repo, record, code=1)
        self.assertIn("100644 100755", result["diff"])

    def test_stale_artifact_fails(self):
        repo, record = self.evidence_fixture()
        (self.path / "binary.deb").write_bytes(b"regenerated")
        self.evidence(repo, record, code=1)

    def test_evidence_path_escape_fails(self):
        repo, record = self.evidence_fixture()
        data = json.loads(record.read_text())
        data["artifacts"] = {"../outside": "0" * 64}
        record.write_text(json.dumps(data))
        self.evidence(repo, record, code=1)


if __name__ == "__main__":
    unittest.main()
