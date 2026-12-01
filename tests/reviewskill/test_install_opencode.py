"""Portable OpenCode entry points and non-destructive installation."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_ROOT = REPO_ROOT / 'reviewskill/engine'
EVAL_ROOT = REPO_ROOT / 'evaluations/reviewskill'
sys.path.insert(0, str(EVAL_ROOT / 'tools'))
sys.path.insert(0, str(ENGINE_ROOT / 'tools'))
ROOT = ENGINE_ROOT
import evaluation_runtime
import configure_opencode as config
import install_opencode as installer


class InstallationTests(unittest.TestCase):
    def test_command_is_generated_from_canonical_skill(self):
        self.assertEqual((ROOT/'.opencode/commands/review-pr.md').read_text(),config.command_text())
        body=config.skill_text().split('---',2)[2].strip()
        self.assertIn(body,config.command_text())
        self.assertNotIn('!`',config.command_text())

    def test_install_upgrade_uninstall_preserves_other_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'config';directory.mkdir()
            unrelated=directory/'opencode.jsonc';unrelated.write_text('// user config\n{}')
            receipt=installer.install(directory)
            self.assertEqual(set(receipt['files']),set(installer.FILES))
            self.assertEqual(installer.install(directory),receipt)
            for relative in installer.FILES:self.assertTrue((directory/relative).is_file())
            self.assertIn(config.launcher_command(ROOT),(directory/'skills/review-pr/SKILL.md').read_text())
            installer.uninstall(directory)
            self.assertEqual(unrelated.read_text(),'// user config\n{}')
            self.assertFalse((directory/installer.RECEIPT).exists())

    def test_conflict_and_modified_uninstall_fail_before_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp);command=directory/'commands/review-pr.md'
            command.parent.mkdir();command.write_text('user command')
            with self.assertRaisesRegex(ValueError,'unowned or modified'):installer.install(directory)
            self.assertFalse((directory/'agents').exists())
            command.unlink();installer.install(directory)
            skill=directory/'skills/review-pr/SKILL.md';skill.write_text('user edits')
            with self.assertRaisesRegex(ValueError,'modified'):installer.uninstall(directory)
            self.assertTrue(command.exists())

    def test_symlink_and_unsafe_checkout_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);directory=root/'config';directory.mkdir();outside=root/'outside';outside.mkdir()
            (directory/'commands').symlink_to(outside,target_is_directory=True)
            with self.assertRaisesRegex(ValueError,'symlink'):installer.install(directory)
            self.assertEqual(list(outside.iterdir()),[])
            with self.assertRaisesRegex(ValueError,'unsupported'):config.launcher_command(root/'bad*path')

    def test_global_shell_rules_allow_only_equivalent_quoted_launchers(self):
        import shlex
        expected=shlex.split(config.launcher_command(ROOT))
        rules=config.project_config(ROOT)['agents']['review-coordinator']['permissions']
        allowed=[r for r in rules if r['effect']=='allow']
        self.assertEqual(len(allowed),4)
        import fnmatch
        observed = "uv run --frozen --project '" + str(ROOT) + "' python '" + str(ROOT/'tools/review_runner.py') + "' review-command --url 'https://github.com/canonical/snap-openstack/pull/999999999'"
        self.assertTrue(any(fnmatch.fnmatchcase(observed,r['resource']) for r in allowed))
        for rule in allowed:
            self.assertEqual(rule['action'],'shell')
            self.assertTrue(rule['resource'].endswith(' *'))
            self.assertEqual(shlex.split(rule['resource'][:-2]),expected)

    def test_malformed_receipt_cannot_authorize_unrelated_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            (directory/installer.RECEIPT).write_text(json.dumps({'package':'review-personalities',
                'files':{name:'not-a-hash' for name in installer.FILES}}))
            with self.assertRaisesRegex(ValueError,'Unrecognized'):installer.install(directory)
            self.assertFalse((directory/'commands').exists())

    def test_install_cli_runs_from_another_working_directory(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'config'
            result=subprocess.run([sys.executable,str(ROOT/'tools/install_opencode.py'),'install',
                                   '--config-dir',str(directory)],cwd=tmp,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout)['checkout'],str(ROOT))
            result=subprocess.run([sys.executable,str(ROOT/'tools/install_opencode.py'),'uninstall',
                                   '--config-dir',str(directory)],cwd=tmp,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertFalse((directory/installer.RECEIPT).exists())


if __name__=='__main__':unittest.main()
