"""Runner contract tests. Fake CLI fixtures do not constitute live integration."""
from contextlib import nullcontext
import copy
import io
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_ROOT = REPO_ROOT / 'reviewskill/engine'
EVAL_ROOT = REPO_ROOT / 'evaluations/reviewskill'
sys.path.insert(0, str(EVAL_ROOT / 'tools'))
sys.path.insert(0, str(ENGINE_ROOT / 'tools'))
ROOT = ENGINE_ROOT
import evaluation_runtime
import review_runner as runner
import pr_evidence
import configure_opencode
from jsonschema import ValidationError
import test_pilot


class RunnerTests(unittest.TestCase):
    def test_payload_uses_only_common_one_role_task_schema_and_packet(self):
        packet = evaluation_runtime.packet_for('BT007')
        original = Path.read_text
        opened = []
        def track(path, *args, **kwargs):
            opened.append(path.relative_to(ROOT).as_posix())
            return original(path, *args, **kwargs)
        with patch.object(Path, 'read_text', track):
            text, hashes, schema = runner.payload('bug-triage', packet, 'sre')
        self.assertEqual(set(opened), {'personalities/common.md', 'personalities/sre.md',
                                     'tasks/bug-triage.md', 'schemas/assessment.schema.json'})
        self.assertEqual(len(hashes), 3)
        self.assertIn(json.dumps(packet, ensure_ascii=False), text)
        self.assertNotIn('Expected judgments', text)

    def test_pr_response_schema_binds_head_inventory_and_finding_paths(self):
        packet = {'head_sha': 'a'*40, 'files': [{'path': 'src/a.py'}, {'path': 'src/b.py'}]}
        _, _, schema = runner.payload('pr-review', packet, 'security')
        self.assertEqual(schema['properties']['head_sha'], {'enum': ['a'*40]})
        inventory = schema['properties']['reviewed_files']
        self.assertEqual(inventory['items'], {'enum': ['src/a.py', 'src/b.py']})
        self.assertEqual(inventory['minItems'], 2)
        self.assertEqual(inventory['maxItems'], 2)
        self.assertTrue(inventory['uniqueItems'])
        self.assertEqual(schema['properties']['findings']['items']['properties']['path'],
                         {'enum': ['src/a.py', 'src/b.py']})
        self.assertEqual(schema['properties']['feedback']['items']['properties']['path'],
                         {'enum': ['src/a.py', 'src/b.py']})
        valid = {'head_sha': 'a'*40, 'personality': 'security',
                 'conclusion': 'no_blocking_findings', 'summary': 'Fixture', 'findings': [], 'feedback': [],
                 'reviewed_files': ['src/a.py', 'src/b.py'], 'security_notes': [],
                 'missing_context': [], 'verification_boundary': 'Fixture'}
        runner.Draft202012Validator(schema).validate(valid)
        for change in ['head', 'missing', 'extra', 'duplicate']:
            bad = copy.deepcopy(valid)
            if change == 'head': bad['head_sha'] = 'b'*40
            if change == 'missing': bad['reviewed_files'] = ['src/a.py']
            if change == 'extra': bad['reviewed_files'] = ['src/a.py', 'src/b.py', 'src/c.py']
            if change == 'duplicate': bad['reviewed_files'] = ['src/a.py', 'src/a.py']
            with self.subTest(change=change), self.assertRaises(ValidationError):
                runner.Draft202012Validator(schema).validate(bad)
        _, _, empty = runner.payload('pr-review', {'head_sha': 'a'*40, 'files': []}, 'security')
        self.assertEqual(empty['properties']['reviewed_files']['maxItems'], 0)
        self.assertEqual(empty['properties']['findings']['maxItems'], 0)

    def test_hidden_sentinel_never_enters_payload(self):
        packet = evaluation_runtime.packet_for('BT007')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            allowed = ('personalities/common.md', 'personalities/developer.md',
                       'tasks/bug-triage.md', 'schemas/assessment.schema.json')
            for name in allowed:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            for name in ('evaluator/reference.json', 'manifests/hidden.json'):
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('{"hidden": "EVALUATOR_ONLY_SENTINEL_DO_NOT_LEAK"}')
            with patch.object(runner, 'ROOT', root):
                text, _, _ = runner.payload('bug-triage', packet, 'developer')
            self.assertNotIn('EVALUATOR_ONLY_SENTINEL_DO_NOT_LEAK', text)

    def test_shared_pm_revision_reaches_both_tasks_without_reference_leakage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = ('personalities/common.md', 'personalities/product-manager.md',
                     'personalities/developer.md', 'tasks/bug-triage.md', 'tasks/pr-review.md',
                     'schemas/assessment.schema.json', 'runtime/schemas/pr-assessment.schema.json')
            for name in files:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            hidden = root / 'evaluator/pilot/BT011/reference.json'
            hidden.parent.mkdir(parents=True)
            hidden.write_text('{"pm_criterion": "EVALUATOR_JOURNEY_SENTINEL"}')
            with patch.object(runner, 'ROOT', root):
                before = {(task, role): runner.payload(task, {}, role)
                          for task in ('bug-triage', 'pr-review')
                          for role in ('product-manager', 'developer')}
                for name, marker in (('common', 'COMMON_PERSPECTIVE_REVISION'),
                                     ('product-manager', 'PM_JOURNEY_REVISION')):
                    target = root / 'personalities' / (name + '.md')
                    target.write_text(target.read_text() + '\n' + marker + '\n')
                for (task, role), (_, old_hashes, old_schema) in before.items():
                    with self.subTest(task=task, role=role):
                        text, hashes, schema = runner.payload(task, {}, role)
                        changed = {name for name in hashes if hashes[name] != old_hashes[name]}
                        expected = {'personalities/common.md'}
                        if role == 'product-manager':
                            expected.add('personalities/product-manager.md')
                        self.assertEqual(changed, expected)
                        self.assertEqual(schema, old_schema)
                        self.assertIn('COMMON_PERSPECTIVE_REVISION', text)
                        self.assertEqual('PM_JOURNEY_REVISION' in text, role == 'product-manager')
                        self.assertNotIn('EVALUATOR_JOURNEY_SENTINEL', text)

    def test_environment_uses_actual_private_working_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with patch.dict(os.environ, {"PWD": "/wrong", "OPENCODE_CONFIG_CONTENT": "untrusted"}):
                env = runner.isolated_environment(directory)
            self.assertEqual(env["PWD"], str(directory))
            self.assertNotIn("OPENCODE_CONFIG_CONTENT", env)
            self.assertEqual(env["OPENCODE_CONFIG_DIR"], str(directory / "config"))

    def test_local_provider_is_explicit_and_denies_other_providers(self):
        config = runner.configuration(ROOT / 'config/local.example.json')
        for alias in ('granite-local', 'lfm3-local'):
            settings = runner.model_settings(alias, config)
            native = runner.runtime_config(settings)
            model = settings['id'].split('/', 1)[1]
            self.assertEqual(set(native['providers']), {'local'})
            provider = native['providers']['local']
            self.assertEqual(provider['settings']['baseURL'], settings['local_base_url'])
            self.assertEqual(provider['package'], '@opencode/ai/providers/openai-compatible')
            self.assertEqual(provider['env'], [])
            expected = {'temperature': settings['temperature'], 'max_tokens': 4096}
            if alias == 'granite-local':
                expected['chat_template_kwargs'] = {'enable_thinking': False}
            self.assertEqual(provider['models'][model]['body'], expected)
            self.assertEqual(native['model'], settings['id'])
            self.assertEqual(native['agents']['assessment']['model'], settings['id'])
            self.assertEqual(native['experimental']['policies'], [
                {'action': 'provider.use', 'resource': '*', 'effect': 'deny'},
                {'action': 'provider.use', 'resource': 'local', 'effect': 'allow'}])
            self.assertFalse(native['compaction']['auto'])
            self.assertEqual(native['permissions'],
                             [{'action': '*', 'resource': '*', 'effect': 'deny'}])

    def test_local_endpoint_rejects_remote_ambiguous_and_hosted_settings(self):
        settings = runner.configuration(ROOT / 'config/local.example.json')['models']['granite-local']
        for endpoint in (None, 'http://localhost:8082/v1', 'https://127.0.0.1:8082/v1',
                         'http://192.168.1.2:8082/v1', 'http://example.com:8082/v1',
                         'http://127.0.0.1/v1', 'http://127.0.0.1:0/v1',
                         'http://127.0.0.1:99999/v1', 'http://user@127.0.0.1:8082/v1',
                         'http://127.0.0.1:8082/v1?target=hosted',
                         'http://127.0.0.1:8082/v1#fragment', 'http://127.0.0.1:8082/other'):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                runner.runtime_config(dict(settings, local_base_url=endpoint))
        for extra in ({'id': 'openrouter/example'}, {'provider_routing': {}},
                      {'reasoning_effort': 'high'}, {'enable_thinking': 'false'}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                runner.runtime_config(dict(settings, **extra))
        ipv6 = dict(settings, local_base_url='http://[::1]:8082/v1')
        self.assertEqual(runner.local_endpoint(ipv6), ipv6['local_base_url'])

    def test_local_environment_excludes_credentials_proxies_and_user_stores(self):
        inherited = {'OPENROUTER_API_KEY': 'secret', 'HTTP_PROXY': 'http://proxy',
                     'ALL_PROXY': 'http://proxy', 'OPENCODE_MODELS_URL': 'https://hosted',
                     'OPENCODE_CONFIG_CONTENT': 'untrusted', 'UNEXPECTED_TOKEN': 'secret'}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, inherited):
            directory = Path(tmp)
            env = runner.isolated_environment(directory, local=True)
            for key in inherited:
                self.assertNotIn(key, env)
            for kind in ('CONFIG', 'DATA', 'CACHE', 'STATE'):
                self.assertEqual(env[f'XDG_{kind}_HOME'], str(directory / kind.lower()))
            self.assertEqual(env['OPENCODE_DISABLE_MODELS_FETCH'], '1')
            self.assertEqual(env['OPENCODE_DISABLE_AUTOUPDATE'], '1')
            self.assertIn('PATH', env)

    def test_lan_endpoint_requires_exact_private_address_opt_in(self):
        config = runner.configuration(ROOT / 'config/trusted-lan.example.json')
        for alias in config['models']:
            settings = runner.model_settings(alias, config)
            self.assertIn('192.168.1.100', runner.local_endpoint(settings))
            self.assertEqual(runner.runtime_config(settings)['experimental']['policies'][-1],
                             {'action': 'provider.use', 'resource': 'local', 'effect': 'allow'})
        settings = config['models']['granite-local']
        for trusted in ([], ['192.168.27.12'], ['8.8.8.8'], ['127.0.0.1'], ['localhost'],
                        ['::1'], [None], '192.168.1.100'):
            with self.subTest(trusted=trusted), self.assertRaises(ValueError):
                runner.local_endpoint(dict(settings, trusted_lan_hosts=trusted))
        with self.assertRaises(ValueError):
            runner.local_endpoint(dict(settings, local_base_url='http://8.8.8.8:8082/v1'))

    def test_live_registry_check_rejects_hosted_activation_and_model_overrides(self):
        endpoint = 'http://127.0.0.1:8082/v1'
        package = '@opencode/ai/providers/openai-compatible'
        provider = {'id': 'local', 'activation': 'enabled', 'package': package,
                    'settings': {'baseURL': endpoint}}
        model = {'providerID': 'local', 'id': 'fixture', 'modelID': 'fixture',
                 'enabled': True, 'package': package, 'settings': {'baseURL': endpoint}}
        env = {'OPENCODE_SERVER_USERNAME': 'opencode', 'OPENCODE_SERVER_PASSWORD': 'private-test-password'}
        for mode in ('valid', 'hosted', 'provider-endpoint', 'model-endpoint', 'model-identity',
                     'missing-model', 'disabled-model'):
            providers, models = [copy.deepcopy(provider)], [copy.deepcopy(model)]
            if mode == 'hosted':
                providers.append(dict(provider, id='opencode'))
            if mode == 'provider-endpoint':
                providers[0]['settings']['baseURL'] = 'https://hosted.example/v1'
            if mode == 'model-endpoint':
                models[0]['settings']['baseURL'] = 'https://hosted.example/v1'
            if mode == 'model-identity':
                models[0]['modelID'] = 'substitute'
            if mode == 'missing-model':
                models = []
            if mode == 'disabled-model':
                models[0]['enabled'] = False
            replies = [io.BytesIO(json.dumps({'data': value}).encode())
                       for value in (providers, models)]
            with self.subTest(mode=mode), patch('opencode_server.urllib.request.urlopen', side_effect=replies), \
                    patch('opencode_server.time.monotonic', side_effect=[0, 6]):
                if mode == 'valid':
                    routing = runner.verify_local_provider('http://fixture', Path('/tmp'), env,
                                                           endpoint, 'fixture')
                    self.assertEqual(routing['active_providers'], ['local'])
                    self.assertNotIn(env['OPENCODE_SERVER_PASSWORD'], json.dumps(routing))
                else:
                    with self.assertRaises(ValueError):
                        runner.verify_local_provider('http://fixture', Path('/tmp'), env,
                                                     endpoint, 'fixture')

    def test_local_registry_readiness_waits_without_accepting_hosted_provider(self):
        endpoint = 'http://192.168.1.100:8082/v1'
        package = '@opencode/ai/providers/openai-compatible'
        hosted = {'id': 'opencode', 'activation': 'enabled'}
        local = {'id': 'local', 'activation': 'enabled', 'package': package,
                 'settings': {'baseURL': endpoint}}
        model = {'providerID': 'local', 'id': 'fixture', 'modelID': 'fixture',
                 'enabled': True, 'package': package, 'settings': {'baseURL': endpoint}}
        replies = [io.BytesIO(json.dumps({'data': data}).encode())
                   for data in ([hosted], [local], [model])]
        env = {'OPENCODE_SERVER_USERNAME': 'opencode', 'OPENCODE_SERVER_PASSWORD': 'private'}
        with patch('opencode_server.urllib.request.urlopen', side_effect=replies) as fetch, \
                patch('opencode_server.time.monotonic', side_effect=[0, 1]), \
                patch('opencode_server.time.sleep'):
            routing = runner.verify_local_provider('http://fixture', Path('/tmp'), env, endpoint, 'fixture')
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(routing['active_providers'], ['local'])
        self.assertEqual(routing['registry_checks'], 2)

    def test_local_policy_failure_is_retained_without_submitting_packet(self):
        config = runner.configuration(ROOT / 'config/local.example.json')
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / 'opencode'
            executable.write_text('#!/usr/bin/env python3\nprint("fixture-version")\n')
            executable.chmod(0o700)
            with patch.object(runner, 'private_server', side_effect=lambda executable, directory, env, agent:
                              nullcontext(('http://fixture', env))), \
                    patch.object(runner, 'verify_local_provider', side_effect=ValueError('Local-only policy failed')), \
                    patch.object(runner, 'command') as command:
                out = Path(tmp) / 'out'
                result = runner.assess('bug-triage', evaluation_runtime.packet_for('BT001'), 'developer',
                                       'granite-local', out, config, executable=str(executable))
            command.assert_not_called()
            self.assertEqual(result['status'], 'failed')
            self.assertIn('Local-only policy failed', result['error'])
            self.assertTrue((out / 'result.json').exists())
            self.assertFalse((out / 'assessment.json').exists())

    def test_baseline_is_explicit_control(self):
        text, hashes, schema = runner.payload('bug-triage', evaluation_runtime.packet_for('BT007'),
                                             'baseline', 'common-only')
        self.assertEqual(schema['properties']['personality'], {'const': 'baseline'})
        self.assertEqual(len(hashes), 2)
        for role, variant in [('developer', 'common-only'), ('baseline', 'current')]:
            with self.assertRaises(ValueError):
                runner.payload('bug-triage', {}, role, variant)

    def test_instance_variant_changes_only_the_format_instruction(self):
        for task, role in (("bug-triage", "developer"), ("pr-review", "sre")):
            with self.subTest(task=task):
                packet = evaluation_runtime.packet_for('BT007') if task == 'bug-triage' else {'head_sha': 'a' * 40}
                current, hashes, schema = runner.payload(task, packet, role)
                clarified, new_hashes, new_schema = runner.payload(task, packet, role, 'json-instance-v1')
                self.assertNotIn(runner.INSTANCE_INSTRUCTION, current)
                self.assertEqual(clarified.count(runner.INSTANCE_INSTRUCTION), 1)
                self.assertEqual(clarified.replace(runner.INSTANCE_INSTRUCTION, '', 1), current)
                self.assertEqual(new_hashes, hashes)
                self.assertEqual(new_schema, schema)
        with self.assertRaises(ValueError):
            runner.payload('bug-triage', {}, 'baseline', 'json-instance-v1')

    def test_path_and_model_allowlists(self):
        for case in ('../BT007', 'BT007/input.json', 'bt007'):
            with self.assertRaises(ValueError): evaluation_runtime.packet_for(case)
        with self.assertRaises(ValueError): runner.payload('../secrets', {}, 'sre')
        with self.assertRaises(ValueError): runner.payload('bug-triage', {}, '../security')
        with self.assertRaises(ValueError): runner.model_settings('implicit-model', runner.configuration())

    def test_github_url_rejects_shell_and_other_origins(self):
        self.assertEqual(pr_evidence.parse_url('https://github.com/canonical/snap-openstack/pull/994'),
                         ('canonical', 'snap-openstack', '994'))
        for url in ('https://github.com/a/b/pull/1;id', 'https://github.com/a/b/pull/1?x=y',
                    'https://github.com@evil.test/a/b/pull/1', 'https://github.com/../b/pull/1',
                    'https://github.com/a/b/pull/1\n', 'http://github.com/a/b/pull/1'):
            with self.subTest(url=url), self.assertRaises(ValueError): pr_evidence.parse_url(url)

    def test_gitlink_snapshot_does_not_require_submodule_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(['git', 'init', '--bare', str(repo)], check=True, capture_output=True)
            tree = subprocess.check_output(
                ['git', '-C', str(repo), 'mktree', '--missing'],
                input=b'160000 commit ' + b'a' * 40 + b'\tmodule\n').decode().strip()
            entry = pr_evidence.read_blob(repo, tree, 'module')
            self.assertEqual(entry, {'binary': True, 'sha256': runner.digest(
                b'160000 commit ' + b'a' * 40 + b'\tmodule\0')})
            self.assertIsNone(pr_evidence.read_blob(repo, tree, 'absent'))

    def test_import_context_is_static(self):
        files = [{'path':'app.py','head':{'content': 'from service import helper\nraise RuntimeError("never execute")'}}]
        self.assertEqual(pr_evidence.imported_context(files, {'service/helper.py','service/__init__.py','other.py'}),
                         {'service/helper.py','service/__init__.py'})

    def test_import_context_still_skips_tests_and_relative_imports(self):
        files = [{'path': 'tests/test_app.py', 'head': {'content': 'import service.helper\n'}},
                 {'path': 'app.py', 'head': {'content': 'from . import other\nfrom .service import helper\n'}},
                 {'path': 'gone.py', 'head': None}]
        self.assertEqual(pr_evidence.imported_context(files, {'service/helper.py', 'other.py'}), set())

    def test_robot_context_follows_resources_and_their_libraries(self):
        suite = ('*** Settings ***\nDocumentation    Fixture.\n'
                 'Resource        ../resources/harness.resource\nLibrary    OperatingSystem\n'
                 '\n*** Keywords ***\nResource    ../resources/not_a_setting.resource\n')
        resource = ('*** Settings ***\nLibrary         harness.py\nLibrary    Collections\n'
                    'Resource    second_hop.resource\n')
        blobs = {'tests/robot/resources/harness.resource': resource,
                 'tests/robot/resources/harness.py': 'class harness: pass\n',
                 'tests/robot/resources/second_hop.resource': '*** Settings ***\nLibrary    deep.py\n',
                 'tests/robot/resources/not_a_setting.resource': '', 'tests/robot/resources/deep.py': ''}
        files = [{'path': 'tests/robot/suite/suite.robot', 'head': {'content': suite}}]
        self.assertEqual(pr_evidence.robot_context(files, set(blobs), blobs.get), {
            'tests/robot/resources/harness.resource':
                'Robot Framework Resource imported by tests/robot/suite/suite.robot',
            'tests/robot/resources/harness.py':
                'Robot Framework Library imported by tests/robot/resources/harness.resource'})

    def test_robot_context_resolves_relative_nested_and_curdir_paths(self):
        suite = ('*** Setting ***\nResource    nested/local.resource\n'
                 'Resource    ${CURDIR}/../shared/common.resource\n'
                 '| Resource | piped.resource |\n'
                 'Resource    ../../../outside.resource\nResource    ${ROOT}/variable.resource\n'
                 'Resource    missing.resource\n')
        tree = {'robot/suites/nested/local.resource', 'robot/shared/common.resource',
                'robot/suites/piped.resource', 'outside.resource', 'variable.resource'}
        files = [{'path': 'robot/suites/suite.robot', 'head': {'content': suite}}]
        self.assertEqual(list(pr_evidence.robot_context(files, tree, {}.get)),
                         ['robot/suites/nested/local.resource', 'robot/shared/common.resource',
                          'robot/suites/piped.resource'])

    def test_robot_library_given_as_path_or_module_name(self):
        suite = ('*** Settings ***\nLibrary    helpers/keywords.py\nLibrary    lib.module\n'
                 'Library    lib.classes.Keywords    WITH NAME    K\nLibrary    Collections\n')
        tree = {'robot/helpers/keywords.py', 'robot/lib/module.py', 'robot/lib/classes.py', 'collections.py'}
        files = [{'path': 'robot/suite.robot', 'head': {'content': suite}}]
        self.assertEqual(list(pr_evidence.robot_context(files, tree, {}.get)),
                         ['robot/helpers/keywords.py', 'robot/lib/module.py', 'robot/lib/classes.py'])

    def test_go_context_includes_unchanged_files_of_the_same_package(self):
        blobs = {'pkg/store/helper.go': '// Copyright fixture\n\n// Package store keeps state.\npackage store\n',
                 'pkg/store/helper_test.go': 'package store\n',
                 'pkg/store/doc.go': 'package other\n',
                 'pkg/store/sub/deep.go': 'package store\n',
                 'pkg/cache/cache.go': 'package store\n',
                 'pkg/store/changed.go': 'package store\n'}
        files = [{'path': 'pkg/store/store.go', 'head': {'content': '/* package fake */\npackage store\n'}},
                 {'path': 'pkg/store/changed.go', 'head': {'content': 'package store\n'}},
                 {'path': 'pkg/cache/cache_test.go', 'head': {'content': 'package store\n'}}]
        tree = set(blobs) | {'pkg/store/store.go'}
        self.assertEqual(pr_evidence.go_package_context(files, tree, blobs.get), {
            'pkg/store/helper.go': 'unchanged file in the same Go package as pkg/store/store.go'})

    def test_context_budget_caps_files_and_bytes_and_records_omissions(self):
        blobs = {'a.go': 'x' * 40, 'b.go': 'x' * 70, 'c.go': 'x' * 30, 'd.go': 'x' * 10}
        found = {path: 'reason ' + path for path in blobs}
        with patch.object(pr_evidence, 'CONTEXT_BYTE_LIMIT', 100), \
                patch.object(pr_evidence, 'CONTEXT_FILE_LIMIT', 2):
            kept, omitted = pr_evidence.budgeted(found, blobs.get, 'Go')
        self.assertEqual(kept, {'a.go': 'reason a.go', 'c.go': 'reason c.go'})
        self.assertEqual(omitted, {
            'b.go': 'reason b.go; omitted by the Go context budget (2 files, 100 bytes)',
            'd.go': 'reason d.go; omitted by the Go context budget (2 files, 100 bytes)'})

    def test_microceph_shaped_pr_includes_unchanged_resource_and_python_harness(self):
        env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_SYSTEM': os.devnull,
               'GIT_AUTHOR_NAME': 'Fixture', 'GIT_AUTHOR_EMAIL': 'fixture@example.invalid',
               'GIT_COMMITTER_NAME': 'Fixture', 'GIT_COMMITTER_EMAIL': 'fixture@example.invalid'}
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)/'microceph'
            def run(*args):
                return subprocess.run(['git', '-c', 'commit.gpgsign=false', '-C', str(repo), *args],
                                      env=env, check=True, capture_output=True, text=True).stdout.strip()
            def commit(files):
                for name, text in files.items():
                    (repo/name).parent.mkdir(parents=True, exist_ok=True)
                    (repo/name).write_text(text)
                run('add', '.'); run('commit', '-m', 'Fixture')
                return run('rev-parse', 'HEAD')
            repo.mkdir(); run('init', '-b', 'main')
            base = commit({
                'tests/robot/resources/microceph_harness.resource':
                    '*** Settings ***\nLibrary         OperatingSystem\nLibrary         microceph_harness.py\n'
                    '\n*** Keywords ***\nInstall And Bootstrap MicroCeph\n'
                    '    Install MicroCeph From Local Snap\n',
                'tests/robot/resources/microceph_harness.py':
                    'SNAP_INTERFACES = ("hardware-observe",)\n\nclass microceph_harness:\n'
                    '    def install_microceph_from_local_snap(self):\n'
                    '        return ["snap connect microceph:" + i for i in SNAP_INTERFACES]\n',
                'tests/robot/resources/replication.resource': '*** Settings ***\nLibrary    replication.py\n',
                'tests/robot/resources/replication.py': 'class replication: pass\n'})
            head = commit({'tests/robot/rbd-mapping-test/rbd_mapping_test.robot':
                           '*** Settings ***\nResource        ../resources/microceph_harness.resource\n'
                           '\n*** Keywords ***\nSet Up RBD Cluster\n    Install And Bootstrap MicroCeph\n'})
            run('update-ref', 'refs/pull/1/head', head)
            info = {'title': 'Fixture', 'base': {'sha': base, 'ref': 'main', 'repo': {'private': False}},
                    'head': {'sha': head, 'repo': {'private': False}}}
            original_git = pr_evidence.git
            def git(target, *args):
                args = [str(repo) if a == 'https://github.com/example/repo.git' else a for a in args]
                return original_git(target, *args)
            for limit, kept in [(None, ['tests/robot/resources/microceph_harness.py',
                                        'tests/robot/resources/microceph_harness.resource']),
                                (1, ['tests/robot/resources/microceph_harness.resource'])]:
                budget = patch.object(pr_evidence, 'CONTEXT_FILE_LIMIT', limit) if limit else nullcontext()
                with self.subTest(file_limit=limit), budget, \
                        patch.object(pr_evidence, 'git', side_effect=git), \
                        patch.object(pr_evidence, 'github', return_value={'merge_base_commit': {'sha': base}}):
                    out = Path(tmp)/f'snapshot-{limit}'
                    packet = pr_evidence.prepare('https://github.com/example/repo/pull/1', out, info=info)
                    metadata = json.loads((out/'metadata.json').read_text())
                    self.assertEqual([entry['path'] for entry in packet['files']],
                                     ['tests/robot/rbd-mapping-test/rbd_mapping_test.robot'])
                    self.assertEqual([entry['path'] for entry in packet['context']], kept)
                    self.assertEqual(metadata['context_files'], kept)
                    reasons = {entry['path']: entry['reason'] for entry in packet['context']}
                    self.assertEqual(reasons['tests/robot/resources/microceph_harness.resource'],
                                     'Robot Framework Resource imported by '
                                     'tests/robot/rbd-mapping-test/rbd_mapping_test.robot')
                    if limit is None:
                        self.assertIn('hardware-observe', packet['context'][0]['head']['content'])
                        self.assertEqual(packet['omitted_context'], [])
                    else:
                        self.assertEqual(packet['omitted_context'], [{
                            'path': 'tests/robot/resources/microceph_harness.py',
                            'reason': 'Robot Framework Library imported by '
                                      'tests/robot/resources/microceph_harness.resource; omitted by the '
                                      'Robot Framework context budget (1 files, 200000 bytes)'}])
                    self.assertEqual(metadata['omitted_context'],
                                     [entry['path'] for entry in packet['omitted_context']])
                    schema = json.loads((ENGINE_ROOT / 'runtime/schemas/pr-packet.schema.json').read_text())
                    from jsonschema import Draft202012Validator
                    Draft202012Validator(schema).validate(packet)

    def test_generated_file_patterns(self):
        for path in ('uv.lock', 'poetry.lock', 'Cargo.lock', 'yarn.lock', 'Pipfile.lock',
                     'pnpm-lock.yaml', 'package-lock.json', 'npm-shrinkwrap.json',
                     'bun.lockb', 'go.sum', 'gradle.lockfile', 'sunbeam-python/uv.lock'):
            self.assertTrue(pr_evidence.is_generated_file(path), path)
        for path in ('src/app.py', 'docs/lock.md', 'locker.py', 'go.summ', 'lock',
                     'package-lock.json.bak'):
            self.assertFalse(pr_evidence.is_generated_file(path), path)

    def test_generated_lockfiles_are_excluded_from_blobs_but_not_the_diff(self):
        info = {'base': {'sha': 'b'*40, 'repo': {'private': False}},
                'head': {'sha': 'a'*40, 'repo': {'private': False}}, 'title': 'Fixture'}
        diff = ('diff --git a/src/app.py b/src/app.py\n'
                '--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n-old\n+new\n'
                'diff --git a/uv.lock b/uv.lock\n'
                '--- a/uv.lock\n+++ b/uv.lock\n@@ -1 +1 @@\n-old\n+new\n')

        def git(repo, *args):
            if args[0] == 'rev-parse':
                return b'a'*40
            if args[0] == 'diff' and '--name-only' in args:
                return b'src/app.py\0uv.lock\0go.sum\0'
            if args[0] == 'diff':
                return diff.encode()
            return b''

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(pr_evidence, 'github', return_value={
                    'merge_base_commit': {'sha': 'b'*40}}), \
                patch.object(pr_evidence, 'git', side_effect=git):
            out = Path(tmp)/'snapshot'
            packet = pr_evidence.prepare('https://github.com/example/repo/pull/1', out,
                                          info=info)
            metadata = json.loads((out/'metadata.json').read_text())
        self.assertEqual([entry['path'] for entry in packet['files']], ['src/app.py'])
        self.assertEqual([entry['path'] for entry in packet['excluded_files']],
                         ['uv.lock', 'go.sum'])
        self.assertIn('diff --git a/uv.lock b/uv.lock', packet['diff'])
        self.assertEqual(metadata['changed_files'], ['src/app.py', 'uv.lock', 'go.sum'])
        self.assertEqual(metadata['excluded_files'], ['uv.lock', 'go.sum'])
        schema = json.loads((ENGINE_ROOT / 'runtime/schemas/pr-packet.schema.json').read_text())
        from jsonschema import Draft202012Validator
        Draft202012Validator(schema).validate(packet)

    def test_collection_refusals_do_not_write_a_packet(self):
        info = {'base': {'sha': 'b'*40, 'repo': {'private': False}},
                'head': {'sha': 'a'*40, 'repo': {'private': False}}, 'title': 'Fixture'}
        for fetched_head, limit, code in [('c'*40, 2000000, 'pr_head_changed'),
                                          ('a'*40, 1, 'packet_too_large')]:
            def git(repo, *args):
                return fetched_head.encode() if args[0] == 'rev-parse' else b''
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(pr_evidence, 'github', return_value={
                        'merge_base_commit': {'sha': 'b'*40}}), \
                    patch.object(pr_evidence, 'git', side_effect=git):
                out = Path(tmp)/'snapshot'
                with self.assertRaises(ValueError) as caught:
                    pr_evidence.prepare('https://github.com/example/repo/pull/1', out,
                                        max_bytes=limit, info=info)
                self.assertEqual(getattr(caught.exception, 'code', None), code)
                self.assertFalse((out/'packet.json').exists())

    def test_location_head_and_inventory_validation(self):
        packet = {'head_sha': 'a'*40, 'files':[{'path':'deleted.py','head':None,
                   'base':{'content':'old\n','line_count':1}}]}
        value = dict(head_sha='a'*40,personality='developer',conclusion='request_changes',summary='Fixture',
                     findings=[dict(path='deleted.py',line=1,side='base',title='Fixture',
                                    trigger='Fixture',mechanism='Fixture',consequence='Fixture',
                                    evidence='Fixture',verification_needed='Fixture',label='issue',blocking=True,
                                    merge_reason='Required requests fail.', explanation='The deleted check was required.',
                                    requested_change='Restore the validation.')], feedback=[],
                     security_notes=[],verification_boundary='Static fixture only',
                     reviewed_files=['deleted.py'],missing_context=[])
        schema = runner.schema_for('pr-review','developer')
        runner.validate_assessment(value,'pr-review',packet,'developer',schema)
        for mutation in ('line','side','head','inventory'):
            bad = copy.deepcopy(value)
            if mutation == 'line': bad['findings'][0]['line'] = 2
            if mutation == 'side': bad['findings'][0]['side'] = 'head'
            if mutation == 'head': bad['head_sha'] = 'b'*40
            if mutation == 'inventory': bad['reviewed_files'] = []
            with self.subTest(mutation=mutation), self.assertRaises((ValueError,ValidationError)) as caught:
                runner.validate_assessment(bad,'pr-review',packet,'developer',schema)
            expected = {'line': 'finding_location_invalid', 'side': 'finding_location_invalid',
                        'head': 'head_mismatch', 'inventory': 'file_inventory_mismatch'}
            self.assertEqual(getattr(caught.exception, 'code', None), expected[mutation])

    def test_new_models_forward_endpoint_restrictions_without_changing_controls(self):
        config = runner.configuration()
        for alias in ('qwen3.8-27b', 'minimax-m3.1-flash'):
            settings = config['models'][alias]
            native = runner.runtime_config(settings)
            provider, model = settings['id'].split('/', 1)
            body = native['providers'][provider]['models'][model]['body']
            self.assertEqual(body['provider'], settings['provider_routing'])
            self.assertFalse(body['provider']['allow_fallbacks'])
            self.assertTrue(body['provider']['require_parameters'])
            self.assertTrue(body['provider']['zdr'])
            body['provider']['only'].append('unexpected')
            self.assertNotIn('unexpected', settings['provider_routing']['only'])
        for alias in ('deepseek-v4-flash', 'glm-5.3-flash'):
            settings = config['models'][alias]
            provider, model = settings['id'].split('/', 1)
            body = runner.runtime_config(settings)['providers'][provider]['models'][model]['body']
            self.assertEqual(body, {'temperature': 0, 'max_tokens': 32768, 'reasoning': {'effort': 'high'}})
        self.assertEqual(config['roles'], {'developer': 'deepseek-v4-flash', 'sre': 'glm-5.3-flash',
                                         'product-manager': 'deepseek-v4-flash', 'security': 'glm-5.3-flash',
                                         'qa-tester': 'deepseek-v4-flash'})

    def test_structured_response_uses_the_schema_and_requires_capable_routing(self):
        settings = runner.configuration()['models']['qwen3.8-27b']
        schema = json.loads((ROOT/'runtime/schemas/pr-assessment.schema.json').read_text())
        original = copy.deepcopy(settings)
        native = runner.runtime_config(settings, schema=schema)
        body = native['providers']['openrouter']['models']['qwen/qwen3.8-27b']['body']
        self.assertEqual(body['response_format'], {'type': 'json_schema', 'json_schema': {
            'name': 'review_assessment', 'strict': True, 'schema': schema}})
        self.assertEqual(body['provider'], {**settings['provider_routing'], 'require_parameters': True})
        body['response_format']['json_schema']['schema']['required'].clear()
        self.assertTrue(schema['required'])
        self.assertEqual(settings, original)
        self.assertNotIn('response_format', runner.runtime_config(settings)['providers'][
            'openrouter']['models']['qwen/qwen3.8-27b']['body'])

    def test_generated_command_config_is_current_and_restricts_shell(self):
        actual = json.loads((ROOT / '.opencode/opencode.json').read_text())
        self.assertEqual(actual, configure_opencode.project_config())
        rules = actual['agents']['review-coordinator']['permissions']
        self.assertEqual(rules[0]['effect'],'deny')
        self.assertEqual(sum(r['effect']=='allow' for r in rules),1)
        for char in ';|&$`\n':
            self.assertIn({'action':'shell','resource':'*'+char+'*','effect':'deny'},rules)
        command = (ROOT / '.opencode/commands/review-pr.md').read_text()
        self.assertNotIn('!`',command)
        self.assertIn('agent: review-coordinator',command)

    def test_fake_cli_retains_success_and_protocol_failures(self):
        packet = evaluation_runtime.packet_for('BT001')
        fixture = test_pilot.FormatTests().assessment()
        script = '''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
if sys.argv[1]=='--version': print('fixture-1');sys.exit()
value=json.loads(Path(os.environ['FIXTURE']).read_text())
mode=os.environ['FIXTURE_MODE']
if mode=='invalid-schema': value.pop('summary')
if mode=='structured' and sys.argv[1]=='run':
 native=json.loads(Path('.opencode/opencode.json').read_text())
 body=native['providers']['openrouter']['models']['deepseek/deepseek-v4-flash']['body']
 assert body['response_format']['json_schema']['strict'] is True
 assert body['provider']['require_parameters'] is True
if sys.argv[1]=='run':
 print(json.dumps({'sessionID':'fixture-session','type':'text','part':{'text':'{' if mode=='invalid-json' else json.dumps(value)}}));sys.exit()
model='openrouter/deepseek/deepseek-v4-flash' if mode!='substitution' else 'other/model'
provider,model=model.split('/',1)
content=[{'type':'tool'}] if mode=='tool' else [{'type':'text'}]
print(json.dumps({'info':({'model':{'providerID':provider,'id':model},'tokens':{},'cost':0} if mode!='missing-model' else {}),
 'messages':[{'type':'user','text':Path('payload.txt').read_text() if mode!='missing-payload' else 'missing'},
 {'type':'assistant','finish':'length' if mode=='truncated' else 'stop','content':content}]}))
'''
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            executable = tmp / 'opencode'
            executable.write_text(script)
            executable.chmod(0o700)
            fixture_path = tmp / 'fixture.json'
            fixture_path.write_text(json.dumps(fixture))
            for mode in ('valid','substitution','tool','missing-payload','truncated','missing-model','invalid-json','invalid-schema','structured'):
                with self.subTest(mode=mode), patch.object(runner, 'private_server', side_effect=lambda executable, directory, env, agent: nullcontext(('http://fixture', env))), patch.dict(os.environ, {'FIXTURE':str(fixture_path),'FIXTURE_MODE':mode}):
                    out=tmp / mode
                    result=runner.assess('bug-triage',packet,'developer','deepseek-v4-flash',out,
                                         executable=str(executable),timeout=10, structured_output=mode=='structured')
                    self.assertEqual(result['status'],'valid' if mode in ('valid','structured') else 'failed')
                    expected_failure = {'substitution': 'model_mismatch', 'tool': 'unexpected_tool_activity',
                                        'missing-payload': 'payload_not_verified', 'truncated': 'incomplete_model_output',
                                        'missing-model': 'invalid_session_metadata', 'invalid-json': 'invalid_assessment_json',
                                        'invalid-schema': 'invalid_assessment'}
                    if mode in ('valid','structured'):
                        self.assertNotIn('failure_code', result)
                    else:
                        self.assertEqual(result['failure_code'], expected_failure[mode])
                    self.assertTrue((out/'session.json').exists())
                    self.assertTrue((out/'response.txt').exists())
                    self.assertEqual(json.loads((out/'result.json').read_text())['status'],result['status'])

    def test_provider_http_failures_are_classified_without_exporting_response_text(self):
        script = """#!/usr/bin/env python3
import json, os, sys
if sys.argv[1] == '--version':
 print('fixture-1'); sys.exit()
assert sys.argv[1] == 'run'
print(json.dumps({'type': 'error', 'error': {'type': 'APIError',
 'status': json.loads(os.environ['STATUS']), 'message': 'DO_NOT_EXPORT_PROVIDER_PAYLOAD',
 'response': 'DO_NOT_EXPORT_PROVIDER_PAYLOAD'}}))
sys.exit(1)
"""
        cases = [(401, 'provider_authentication_failed'), (403, 'provider_access_denied'),
                 (429, 'provider_rate_limited'), (503, 'provider_unavailable'),
                 (400, 'provider_request_failed'), ('sensitive-value', 'model_command_failed')]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); executable = root/'opencode'
            executable.write_text(script); executable.chmod(0o700)
            for index, (status, code) in enumerate(cases):
                with self.subTest(status=status), \
                        patch.object(runner, 'private_server', side_effect=lambda executable, directory, env, agent:
                                     nullcontext(('http://fixture', env))), \
                        patch.dict(os.environ, {'STATUS': json.dumps(status)}):
                    result = runner.assess('bug-triage', evaluation_runtime.packet_for('BT001'),
                        'developer', 'deepseek-v4-flash', root/str(index), executable=str(executable), timeout=10)
                self.assertEqual(result['status'], 'failed')
                self.assertEqual(result['failure_code'], code)
                if isinstance(status, int): self.assertEqual(result['provider_http_status'], status)
                else: self.assertNotIn('provider_http_status', result)
                self.assertNotIn('DO_NOT_EXPORT_PROVIDER_PAYLOAD', result['error'])

    def test_timeout_is_bounded_and_records_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            fake=tmp/'slow'
            fake.write_text('#!/usr/bin/env python3\nimport sys,time\nif sys.argv[1]=="--version": print("fixture");sys.exit()\ntime.sleep(30)\n')
            fake.chmod(0o700)
            with patch.object(runner, 'private_server', side_effect=lambda executable, directory, env, agent: nullcontext(('http://fixture', env))):
                result=runner.assess('bug-triage',evaluation_runtime.packet_for('BT001'),'developer','deepseek-v4-flash',tmp/'out',
                                 executable=str(fake),timeout=0.1)
            self.assertEqual(result['exit_code'],'timeout')
            self.assertEqual(result['failure_code'], 'model_timeout')
            self.assertEqual(result['status'],'failed')
            self.assertTrue((tmp/'out/result.json').exists())

    def test_failed_role_has_no_invented_conclusion(self):
        comment=runner.render_comment({'head_sha':'a'*40},[{'personality':'security','model':'example/model','status':'failed'}])
        self.assertIn('No valid conclusion',comment)
        self.assertNotIn('no_blocking_findings',comment)
        self.assertIn('nothing was posted',comment)


class BenchmarkCliTests(unittest.TestCase):
    def test_provider_forwards_explicit_registry_to_shared_cli(self):
        config = {'model': 'granite-local', 'registry': {
            'models': {'granite-local': runner.configuration(ROOT / 'config/trusted-lan.example.json')['models']['granite-local']}}}
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / 'uv'
            fake.write_text('#!' + sys.executable + '\nimport json,sys\n'
                            'print(json.dumps({"output": json.load(sys.stdin)}))\n')
            fake.chmod(0o700)
            script = """import Provider from './benchmarks/provider.mjs';
let config='';for await(const part of process.stdin) config+=part;
const provider=new Provider({config:JSON.parse(config)});
console.log(JSON.stringify(await provider.callApi(JSON.stringify({case:'BT005',personality:'developer'}))));
"""
            result = subprocess.run(['node', '--input-type=module', '-e', script], cwd=EVAL_ROOT,
                                    input=json.dumps(config), text=True, capture_output=True,
                                    env={**os.environ, 'PATH': tmp + os.pathsep + os.environ['PATH']})
            self.assertEqual(result.returncode, 0, result.stderr)
            request = json.loads(result.stdout)['output']
            self.assertEqual(request['config'], config['registry'])
            self.assertEqual(request['model'], 'granite-local')
            self.assertEqual(request['packet'], evaluation_runtime.packet_for('BT005'))
            self.assertNotIn('case', request)

    def test_benchmark_stdin_registry_reaches_assessment(self):
        config = runner.configuration(ROOT / 'config/trusted-lan.example.json')
        request = {'packet': evaluation_runtime.packet_for('BT005'), 'personality': 'developer', 'model': 'lfm3-local', 'config': config}
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner, 'runs_root', return_value=Path(tmp)), \
                patch.object(sys, 'argv', ['review_runner.py', 'benchmark']), \
                patch.object(sys, 'stdin', io.StringIO(json.dumps(request))), \
                patch.object(sys, 'stdout', io.StringIO()) as output, \
                patch.object(runner, 'assess', return_value={'status': 'failed', 'error': 'fixture'}) as assess:
            runner.main()
            self.assertEqual(assess.call_args.kwargs['config'], config)
            self.assertEqual(assess.call_args.args[3], 'lfm3-local')
            self.assertEqual(json.loads(output.getvalue())['error'], 'fixture')

    def test_format_cli_freezes_packet_and_passes_uncached_repeat_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'benchmarks').mkdir()
            for name in ('run.mjs', 'format-ab.json'):
                (root / 'benchmarks' / name).write_bytes((EVAL_ROOT / 'benchmarks' / name).read_bytes())
            fake = root / 'node_modules/.bin/promptfoo'
            fake.parent.mkdir(parents=True)
            fake.write_text('#!' + sys.executable + '\nimport json,sys\nfrom pathlib import Path\n'
                            'Path(sys.argv[sys.argv.index("--output")+1]).write_text(json.dumps(sys.argv[1:]))\n')
            fake.chmod(0o700)
            packet = root / "saved packet's copy.json"
            packet.write_text(json.dumps({'task': 'pr-review', 'head_sha': 'a' * 40}))
            result = subprocess.run(['node', str(root / 'benchmarks/run.mjs'), 'format-ab.json', '3', str(packet)],
                                    cwd=root, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            folder, = (root / 'runs').glob('format-ab-*')
            self.assertEqual((folder / 'packet.json').read_bytes(), packet.read_bytes())
            metadata = json.loads((folder / 'experiment.json').read_text())
            self.assertEqual(metadata['expected_attempts'], 12)
            self.assertEqual(metadata['pr_packet_sha256'], runner.digest(packet.read_bytes()))
            config = json.loads((folder / 'config.json').read_text())
            for test in config['tests']:
                if test['vars']['task'] == 'pr-review':
                    self.assertEqual(json.loads(test['vars']['packet_json']), str(folder / 'packet.json'))
            args = json.loads((folder / 'results.json').read_text())
            self.assertEqual(args[args.index('--repeat') + 1], '3')
            for flag in ('--no-cache', '--no-share'):
                self.assertIn(flag, args)

    def test_screening_cli_covers_four_models_with_current_prompts_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'benchmarks').mkdir()
            for name in ('run.mjs', 'model-screening.json'):
                (root / 'benchmarks' / name).write_bytes((EVAL_ROOT / 'benchmarks' / name).read_bytes())
            fake = root / 'node_modules/.bin/promptfoo'
            fake.parent.mkdir(parents=True)
            fake.write_text('#!' + sys.executable + '\nimport json,sys\nfrom pathlib import Path\n'
                            'Path(sys.argv[sys.argv.index("--output")+1]).write_text(json.dumps(sys.argv[1:]))\n')
            fake.chmod(0o700)
            packet = root / 'saved.json'
            packet.write_text(json.dumps({'task': 'pr-review', 'head_sha': 'a' * 40}))
            result = subprocess.run(['node', str(root / 'benchmarks/run.mjs'), 'model-screening.json', '3', str(packet)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            folder, = (root / 'runs').glob('model-screening-*')
            metadata = json.loads((folder / 'experiment.json').read_text())
            self.assertEqual(metadata['purpose'], 'compatibility_and_format')
            self.assertEqual(metadata['expected_attempts'], 24)
            self.assertEqual(metadata['variants'], ['current'])
            self.assertEqual(set(metadata['models']), {'deepseek-v4-flash', 'glm-5.3-flash',
                                                      'qwen3.8-27b', 'minimax-m3.1-flash'})

    def test_format_cli_rejects_missing_packet_and_extra_arguments(self):
        for args in (['format-ab.json', '3'], ['smoke.json', '1', 'extra'], ['format-ab.json', '0', 'packet']):
            with self.subTest(args=args):
                result = subprocess.run(['node', str(EVAL_ROOT / 'benchmarks/run.mjs'), *args],
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Expected CONFIG REPEAT', result.stderr)


if __name__ == '__main__': unittest.main()
