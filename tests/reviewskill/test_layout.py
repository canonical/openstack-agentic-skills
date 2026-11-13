"""Exercise the installed skill without repository evaluation assets."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPOSITORY = Path(__file__).resolve().parents[2]
ENGINE = REPOSITORY / 'reviewskill/engine'
EVALUATION = REPOSITORY / 'evaluations/reviewskill'


class InstalledLayoutTests(unittest.TestCase):
    def test_standalone_runtime_builds_and_accepts_external_packets_and_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / 'engine'
            shutil.copytree(ENGINE, installed, ignore=shutil.ignore_patterns(
                '.venv', 'node_modules', '__pycache__', 'runs'))
            for name in ['cases', 'evaluator', 'manifests', 'benchmarks', 'tests', 'package-lock.json']:
                self.assertFalse((installed / name).exists(), name)
            environment = {**os.environ, 'PYTHONPATH': ''}
            build = subprocess.run([sys.executable, str(installed / 'tools/build_plugin.py')],
                                   cwd=tmp, env=environment, capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            command = [sys.executable, str(installed / 'tools/review_runner.py')]
            help_result = subprocess.run(command + ['review-pr', '--help'], cwd=tmp,
                                         env=environment, capture_output=True, text=True)
            self.assertEqual(help_result.returncode, 0, help_result.stderr)
            supplied = Path(tmp) / 'packet.json'
            supplied.write_bytes((ENGINE / 'examples/bug-packet.json').read_bytes())
            for source in [['--packet', str(supplied)],
                           ['--case', 'BT005', '--cases-root', str(EVALUATION / 'cases/pilot')]]:
                result = subprocess.run(command + ['assess', '--task', 'bug-triage', *source,
                    '--personality', 'developer', '--model', 'unknown-model', '--out', str(Path(tmp)/'out')],
                    cwd=tmp, env=environment, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Unknown model', result.stderr)
                self.assertNotIn('No such file', result.stderr)
            missing_root = subprocess.run(command + ['assess', '--task', 'bug-triage', '--case', 'BT005',
                '--personality', 'developer', '--model', 'unknown-model', '--out', str(Path(tmp)/'out')],
                cwd=tmp, env=environment, capture_output=True, text=True)
            self.assertNotEqual(missing_root.returncode, 0)
            self.assertIn('explicit --cases-root', missing_root.stderr)
