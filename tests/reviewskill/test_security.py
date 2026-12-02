"""Private evidence boundaries; fixtures never submit private code to a model."""
import copy
import os
import json
import io
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
import sys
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
from routing_policy import require_approved_route, visibility
from artifacts import private_open
import opencode_server


class PrivateReviewTests(unittest.TestCase):
    def test_private_and_unknown_prs_fail_before_evidence_collection(self):
        for private in (True, None):
            info = {'base': {'repo': {'private': private}},
                    'head': {'repo': {'private': private}}}
            with self.subTest(private=private), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(runner, 'metadata', return_value=info), \
                    patch.object(runner, 'prepare', side_effect=AssertionError('Private evidence collected')):
                with self.assertRaisesRegex(ValueError, 'approved'):
                    runner.review_pr('https://github.com/example/repo/pull/1', Path(tmp)/'review',
                                     roles=['developer'])

    def test_private_policy_selected_routes_are_checked_before_pr_source_collection(self):
        config = runner.configuration()
        local = runner.configuration(ROOT/'config/local.example.json')['models']['granite-local']
        config['models']['granite-local'] = local
        config['roles'] = {role: 'granite-local' for role in runner.ROLES}
        config['personalities']['release-owner'] = {**config['personalities']['maintainer'],
                                                   'label': 'Release owner'}
        info = {'base': {'sha': 'b'*40, 'repo': {'private': True}},
                'head': {'sha': 'a'*40, 'repo': {'private': True}}}
        for extra in ['maintainer', 'release-owner']:
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(runner, 'metadata', return_value=info), \
                    patch.object(runner, 'policy_metadata', create=True,
                                 return_value={'config': {'additional_roles': [extra]}}) as policy, \
                    patch.object(runner, 'prepare', side_effect=AssertionError('Private source collected')) as collect:
                with self.assertRaisesRegex(ValueError, 'approved'):
                    runner.review_pr('https://github.com/example/repo/pull/1', Path(tmp)/'review', config)
                policy.assert_called_once()
                collect.assert_not_called()

    def test_retained_bug_evidence_is_owner_only_under_permissive_umask(self):
        # Use a real, schema-valid fixture without any model calls.
        packet = evaluation_runtime.packet_for('BT005')
        def failed(task, packet, role, model, out, *args):
            return {'personality': role, 'model': model, 'status': 'failed'}
        previous = os.umask(0o022)
        try:
            with tempfile.TemporaryDirectory() as tmp, patch.object(runner, 'assess', side_effect=failed):
                out = Path(tmp)/'review'
                runner.review_bug(packet, out, roles=['developer'])
                for path in (out, *out.rglob('*')):
                    with self.subTest(path=path.relative_to(out)):
                        self.assertEqual(path.stat().st_mode & 0o077, 0)
        finally:
            os.umask(previous)

    def test_visibility_requires_affirmative_public_metadata(self):
        public = {'private': False, 'visibility': 'public'}
        self.assertEqual(visibility({'base': {'repo': public}, 'head': {'repo': public}}), 'public')
        self.assertEqual(visibility({'base': {'repo': public}, 'head': {'repo': None}}), 'unknown')
        self.assertEqual(visibility({'base': {'repo': public},
                                     'head': {'repo': {'private': True}}}), 'private')
        self.assertEqual(visibility({'base': {'repo': {'visibility': 'internal'}}}), 'private')

    def test_approval_and_every_hosted_route_constraint_are_required(self):
        settings = copy.deepcopy(runner.model_settings('deepseek-v4-flash', runner.configuration()))
        settings.update(private_pr_approved=True, provider_routing={
            'only': ['approved-provider'], 'allow_fallbacks': False,
            'require_parameters': True, 'zdr': True})
        require_approved_route(settings, 'private')
        actual = runner.runtime_config(settings)['providers']['openrouter']['models'][
            'deepseek/deepseek-v4-flash']['body']['provider']
        self.assertEqual(actual, settings['provider_routing'])
        for key in settings['provider_routing']:
            bad = copy.deepcopy(settings)
            del bad['provider_routing'][key]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'approved'):
                require_approved_route(bad, 'private')
        for value in (False, 'true', None):
            bad = copy.deepcopy(settings)
            bad['private_pr_approved'] = value
            with self.subTest(approval=value), self.assertRaisesRegex(ValueError, 'approved'):
                require_approved_route(bad, 'private')
        settings['id'] = 'another-provider/model'
        with self.assertRaisesRegex(ValueError, 'approved'):
            require_approved_route(settings, 'private')
        require_approved_route({'id': 'local/example'}, 'unknown')
        require_approved_route({'id': 'openrouter/example'}, 'public')

    def test_single_assessment_cannot_bypass_private_route_policy(self):
        packet = {'task': 'pr-review', 'visibility': 'private',
                  'url': 'https://github.com/example/repo/pull/1', 'title': 'Fixture',
                  'author_description': '', 'base_sha': 'a'*40, 'merge_base_sha': 'a'*40,
                  'head_sha': 'b'*40, 'diff': '', 'files': [], 'context': []}
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(runner, 'private_server', side_effect=AssertionError('Model started')):
            out = Path(tmp)/'attempt'
            with self.assertRaisesRegex(ValueError, 'approved'):
                runner.assess('pr-review', packet, 'developer', 'deepseek-v4-flash', out)
            self.assertFalse(out.exists())

    def test_coordinator_wrapper_refuses_private_even_with_approved_roles(self):
        config = copy.deepcopy(runner.configuration())
        for settings in config['models'].values():
            settings.update(private_pr_approved=True, provider_routing={
                'only': ['approved-provider'], 'allow_fallbacks': False,
                'require_parameters': True, 'zdr': True})
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(runner, 'metadata', return_value={
                    'base': {'repo': {'private': True}}, 'head': {'repo': {'private': True}}}), \
                patch.object(runner, 'prepare', side_effect=AssertionError('Evidence collected')):
            with self.assertRaisesRegex(ValueError, 'public PRs only'):
                runner.review_pr('https://github.com/example/repo/pull/1', Path(tmp)/'review',
                                 config, public_only=True)

    def test_capture_files_are_private_and_symlinks_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runner.command([sys.executable, '-c', 'print("fixture")'], root, {},
                           root/'stdout', root/'stderr', 10)
            self.assertEqual((root/'stdout').stat().st_mode & 0o777, 0o600)
            self.assertEqual((root/'stderr').stat().st_mode & 0o777, 0o600)
            (root/'link').symlink_to(root/'stdout')
            with self.assertRaises(OSError):
                with private_open(root/'link'):
                    pass
            self.assertEqual((root/'stdout').read_text(), 'fixture\n')

    def test_private_hosted_sessions_isolate_data_and_copy_only_provider_auth(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / 'original/opencode'
            original.mkdir(parents=True)
            credentials = {'openrouter': {'type': 'api', 'key': 'fixture-openrouter'},
                           'unrelated': {'type': 'api', 'key': 'fixture-other'}}
            (original / 'auth.json').write_text(json.dumps(credentials))
            sandbox = root / 'sandbox'
            sandbox.mkdir()
            variables = {'PATH': os.environ.get('PATH', ''), 'HOME': str(root),
                         'XDG_DATA_HOME': str(original.parent), 'OPENROUTER_API_KEY': 'fixture-env',
                         'GH_TOKEN': 'fixture-github', 'OPENAI_API_KEY': 'fixture-other',
                         'NODE_OPTIONS': '--require=unapproved', 'OPENCODE_UNKNOWN': 'unapproved'}
            with patch.dict(os.environ, variables, clear=True):
                env = runner.isolated_environment(sandbox, sensitive=True)
            self.assertEqual(env['OPENROUTER_API_KEY'], 'fixture-env')
            for key in ['GH_TOKEN', 'OPENAI_API_KEY', 'NODE_OPTIONS', 'OPENCODE_UNKNOWN']:
                self.assertNotIn(key, env)
            self.assertEqual(Path(env['XDG_DATA_HOME']), sandbox / 'data')
            copied = sandbox / 'data/opencode/auth.json'
            self.assertEqual(json.loads(copied.read_text()), {'openrouter': credentials['openrouter']})
            self.assertEqual(copied.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads((original / 'auth.json').read_text()), credentials)

    def test_private_hosted_route_must_match_the_active_model_registry(self):
        route = {'only': ['approved-provider'], 'allow_fallbacks': False,
                 'require_parameters': True, 'zdr': True}
        settings = {'id': 'openrouter/example', 'provider_routing': route}
        native = runner.runtime_config({**settings, 'context': 1000, 'max_output': 100,
                                        'temperature': 0}, sensitive=True)
        self.assertEqual(native['model'], settings['id'])
        self.assertEqual(native['agents']['assessment']['model'], settings['id'])
        self.assertEqual(native['experimental']['policies'], [
            {'action': 'provider.use', 'resource': '*', 'effect': 'deny'},
            {'action': 'provider.use', 'resource': 'openrouter', 'effect': 'allow'}])
        model = {'providerID': 'openrouter', 'id': 'example', 'modelID': 'example',
                 'enabled': True, 'settings': {'baseURL': 'https://openrouter.ai/api/v1'},
                 'body': {'provider': route}}
        env = {'OPENCODE_SERVER_USERNAME': 'fixture', 'OPENCODE_SERVER_PASSWORD': 'fixture'}
        def response(value, extra=False):
            def opened(request, **kwargs):
                data = [{'id': 'openrouter', 'activation': 'enabled'}]
                if extra: data.append({'id': 'unapproved', 'activation': 'enabled'})
                if '/api/model?' in request.full_url: data = [value]
                return io.BytesIO(json.dumps({'data': data}).encode())
            return opened
        with patch.object(opencode_server.urllib.request, 'urlopen', side_effect=response(model)):
            verified = opencode_server.verify_hosted_route('http://fixture', Path('/tmp'), env, settings)
        self.assertEqual(verified['provider_routing'], route)
        self.assertEqual(verified['active_providers'], ['openrouter'])
        for field in ('body', 'endpoint', 'enabled', 'model', 'null_settings', 'null_endpoint', 'null_body', 'extra_provider'):
            changed = copy.deepcopy(model)
            if field == 'body': changed['body']['provider'] = {}
            elif field == 'endpoint': changed['settings']['baseURL'] = 'https://unapproved.example/v1'
            elif field == 'enabled': changed['enabled'] = False
            elif field == 'model': changed['modelID'] = 'another-model'
            elif field == 'null_settings': changed['settings'] = None
            elif field == 'null_endpoint': changed['settings']['baseURL'] = None
            elif field == 'null_body': changed['body'] = None
            with self.subTest(field=field), \
                    patch.object(opencode_server.urllib.request, 'urlopen',
                                 side_effect=response(changed, field == 'extra_provider')), \
                    patch.object(opencode_server.time, 'monotonic', side_effect=[0, 6]):
                with self.assertRaisesRegex(ValueError, 'not enforced'):
                    opencode_server.verify_hosted_route('http://fixture', Path('/tmp'), env, settings)

    def test_sensitive_environment_refuses_proxy_overrides_instead_of_bypassing(self):
        for key in ['HTTP_PROXY', 'https_proxy', 'ALL_PROXY']:
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp, \
                    patch.dict(os.environ, {key: 'http://fixture-proxy'}, clear=True):
                with self.assertRaisesRegex(ValueError, 'proxy overrides'):
                    runner.isolated_environment(Path(tmp), sensitive=True)

    def test_empty_data_home_uses_the_default_auth_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth = root / '.local/share/opencode'
            auth.mkdir(parents=True)
            (auth / 'auth.json').write_text(json.dumps({'openrouter': {'key': 'fixture'}}))
            sandbox = root / 'sandbox'
            sandbox.mkdir()
            with patch.dict(os.environ, {'HOME': str(root), 'XDG_DATA_HOME': ''}, clear=True):
                env = runner.isolated_environment(sandbox, sensitive=True)
            self.assertEqual(json.loads((Path(env['XDG_DATA_HOME'])/'opencode/auth.json').read_text()),
                             {'openrouter': {'key': 'fixture'}})

    def test_public_preflight_reads_metadata_without_collecting_or_starting_models(self):
        for scope in (True, False, None):
            info = {'base': {'repo': {'private': scope}}, 'head': {'repo': {'private': scope}}}
            with self.subTest(private=scope), \
                    patch.object(sys, 'argv', ['review_runner.py', 'check-public-pr', '--url',
                                             'https://github.com/example/repo/pull/1']), \
                    patch.object(runner, 'metadata', return_value=info), \
                    patch.object(runner, 'prepare', side_effect=AssertionError('Evidence collected')), \
                    patch.object(runner, 'assess', side_effect=AssertionError('Model started')), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                if scope is False:
                    runner.main()
                else:
                    with self.assertRaises(SystemExit) as failure:
                        runner.main()
                    self.assertEqual(failure.exception.code, 2)
