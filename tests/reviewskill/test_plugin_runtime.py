"""Runtime/package glue checks, not model quality tests."""
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_ROOT = REPO_ROOT / 'reviewskill/engine'
EVAL_ROOT = REPO_ROOT / 'evaluations/reviewskill'
sys.path.insert(0, str(EVAL_ROOT / 'tools'))
sys.path.insert(0, str(ENGINE_ROOT / 'tools'))
ROOT = ENGINE_ROOT
import evaluation_runtime
import build_plugin
import verify_plugin
import io
import tarfile
import lifecycle
import review_runner
import opencode_server


class PluginRuntimeTests(unittest.TestCase):
    def test_generated_resources_match_shared_skill_and_registry(self):
        self.assertEqual(json.loads((ROOT/'plugin/resources.json').read_text()),build_plugin.resources())
        package = json.loads((ROOT/'package.json').read_text())
        self.assertFalse(package.get('dependencies'))
        self.assertFalse(package.get('devDependencies'))

    def test_package_archive_rejects_evaluator_data_and_missing_runtime(self):
        required=['package.json','plugin/index.mjs','plugin/runner.mjs','plugin/resources.json',
                  'tools/assessment.py','tools/artifacts.py','tools/routing_policy.py', 'tools/personality_registry.py', 'tools/review_policy.py',
                  'config/review.json', 'runtime/schemas/review-policy.schema.json',
                  'runtime/schemas/policy-findings.schema.json', 'personalities/maintainer.md','tools/review_runner.py','tools/lifecycle.py',
                  'personalities/common.md','personalities/developer.md','personalities/sre.md',
                  'personalities/product-manager.md','personalities/security.md','personalities/qa-tester.md',
                  '.opencode/skills/review-pr/SKILL.md','pyproject.toml','uv.lock']
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'plugin.tgz'
            def archive(excluded=None, omit=None):
                with tarfile.open(path,'w:gz') as target:
                    for name in required + ([excluded] if excluded else []):
                        if name==omit:continue
                        content=(ROOT/name).read_bytes() if name in required else b'forbidden'
                        entry=tarfile.TarInfo('package/'+name);entry.size=len(content)
                        target.addfile(entry,io.BytesIO(content))
            archive();package,files=verify_plugin.packed_runtime(path)
            self.assertEqual(package['name'],'opencode-review-personalities')
            self.assertEqual(len(files),len(required))
            archive('evaluator/pilot/BT006/reference.json')
            with self.assertRaisesRegex(ValueError,'Excluded'):verify_plugin.packed_runtime(path)
            archive(omit='uv.lock')
            with self.assertRaisesRegex(ValueError,'Incomplete'):verify_plugin.packed_runtime(path)

    def test_artifact_root_override_does_not_change_model_sources(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{'REVIEW_RUNS_DIR':tmp}):
            self.assertEqual(review_runner.runs_root(),Path(tmp))
            self.assertEqual(review_runner.ROOT,ROOT)

    def test_cancellation_reaps_process_that_exited_before_signal(self):
        lifecycle.STOP.set()
        process = Mock(pid=12345)
        process.wait.return_value = 0
        try:
            with tempfile.TemporaryDirectory() as tmp, \
                    patch.object(review_runner.subprocess, 'Popen', return_value=process), \
                    patch.object(review_runner.os, 'killpg', side_effect=ProcessLookupError):
                root = Path(tmp)
                self.assertEqual(review_runner.command(['unused'], root, {}, root/'out', root/'err', 30),
                                 'cancelled')
                process.wait.assert_called_once()
        finally:
            lifecycle.STOP.clear()

    def test_server_exit_race_still_removes_credential_log(self):
        process = Mock(pid=12345)
        process.poll.return_value = None
        process.wait.return_value = 0
        logs = []
        def start(*args, **kwargs):
            log = kwargs['stdout']
            logs.append(Path(log.name))
            log.write(b'server listening on http://127.0.0.1:12345\nserver password fixture\n')
            log.flush()
            return process
        with patch.object(opencode_server.subprocess, 'Popen', side_effect=start), \
                patch.object(opencode_server.os, 'killpg', side_effect=ProcessLookupError), \
                patch.object(opencode_server.urllib.request, 'urlopen',
                             return_value=io.BytesIO(b'{"data": [{"name": "assessment"}]}')):
            with tempfile.TemporaryDirectory() as tmp:
                with opencode_server.private_server('unused', tmp, {}, 'assessment'):
                    pass
        self.assertEqual(len(logs), 1)
        self.assertFalse(logs[0].exists())
        process.wait.assert_called_once()

    def test_packet_commands_do_not_wait_for_inherited_stdin(self):
        script = """import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import review_runner
root = Path(sys.argv[2])
print(review_runner.command(
    [sys.executable, '-c', 'import sys; print(repr(sys.stdin.read()))'],
    root, os.environ.copy(), root/'out', root/'err', 1))
"""
        with tempfile.TemporaryDirectory() as tmp:
            # Keep the parent's input pipe open: the packet CLI must see EOF.
            with subprocess.Popen([sys.executable, '-c', script, str(ROOT/'tools'), tmp],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) as process:
                process.wait(timeout=10)
                self.assertEqual(process.returncode, 0, process.stderr.read())
                self.assertEqual(process.stdout.read().strip(), '0')
            self.assertEqual((Path(tmp)/'out').read_text(), "''\n")

    def test_cancellation_terminates_running_cli_process_group(self):
        lifecycle.STOP.clear()
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp);timer=threading.Timer(.2,lifecycle.request_stop);timer.start();start=time.monotonic()
            try:
                result=review_runner.command([sys.executable,'-c','import time; time.sleep(60)'],target,os.environ.copy(),target/'out',target/'err',30)
                self.assertEqual(result,'cancelled');self.assertLess(time.monotonic()-start,5)
            finally:timer.cancel();lifecycle.STOP.clear()
