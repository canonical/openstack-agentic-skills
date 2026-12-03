"""Real Git backport replay and policy trust boundaries; no model calls."""
import base64
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'reviewskill/engine/tools'))
import review_policy as policy
import review_runner as runner
import pr_evidence
from personality_registry import registry, default_roles

POLICY = '''version: 1
additional_roles: [maintainer]
rule_sources: [AGENTS.md]
backports:
  target_branches: ["stable/**"]
  source_branch: main
  provenance: upstream-or-explained-direct-fix
  adapted_pick_requires_explanation: true
'''


class RepositoryPolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_SYSTEM': os.devnull,
                    'GIT_AUTHOR_NAME': 'Fixture', 'GIT_AUTHOR_EMAIL': 'fixture@example.invalid',
                    'GIT_COMMITTER_NAME': 'Fixture', 'GIT_COMMITTER_EMAIL': 'fixture@example.invalid'}
        self.git('init', '-b', 'main')
        (self.repo/'setting.txt').write_text('old\n')
        self.base = self.commit('Base fixture')

    def git(self, *args, check=True):
        result = subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                                 '-C', str(self.repo), *args], env=self.env,
                                check=check, capture_output=True, text=True)
        return result.stdout.strip()

    def commit(self, message):
        self.git('add', '.'); self.git('commit', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def read_git(self, repo, *args):
        return policy.object_git(repo, *args).stdout

    def pick(self):
        (self.repo/'setting.txt').write_text('new\n')
        source = self.commit('Upstream change')
        self.git('switch', '-c', 'stable/test', self.base)
        self.git('cherry-pick', '-x', source)
        return source, {'sha': self.git('rev-parse', 'HEAD'), 'message': self.git('log', '-1', '--format=%B')}

    def test_clean_and_modified_picks_compare_actual_trees(self):
        source, candidate = self.pick()
        clean = policy.analyze_backports(self.repo, [candidate], source)[0]
        self.assertEqual(clean['status'], 'clean')
        self.assertEqual(clean['expected_tree'], clean['candidate_tree'])
        (self.repo/'setting.txt').write_text('new \n')
        self.git('add', '.'); self.git('commit', '--amend', '--no-edit')
        adapted = {**candidate, 'sha': self.git('rev-parse', 'HEAD')}
        result = policy.analyze_backports(self.repo, [adapted], source)[0]
        self.assertEqual(result['status'], 'adapted')
        self.assertEqual(result['reason'], 'tree_differs')

    def test_evaluation_scenarios_use_the_same_real_git_collector(self):
        cases = json.loads((REPO/'evaluations/reviewskill/cases/maintainer/scenarios.json').read_text())
        for case in cases:
            with self.subTest(case=case['id']):
                self.git('switch', '--detach', self.base)
                (self.repo/'setting.txt').write_text('new\n'); source = self.commit('Upstream change')
                self.git('switch', '-C', 'stable/evaluation', self.base)
                self.git('cherry-pick', '-x', source)
                (self.repo/'setting.txt').write_text(case['candidate_content'])
                self.git('add', '.')
                self.git('commit', '--amend', '--no-edit')
                candidate = {'sha': self.git('rev-parse', 'HEAD'), 'message': self.git('log', '-1', '--format=%B')}
                if not case['source_available']:
                    candidate['message'] = '(cherry picked from commit '+'f'*40+')'
                result = policy.analyze_backports(self.repo, [candidate], source)[0]
                self.assertEqual(result['status'], case['expected_git_status'])

    def test_conflict_resolution_is_an_adaptation(self):
        (self.repo/'setting.txt').write_text('upstream\n'); source = self.commit('Upstream')
        self.git('switch', '-c', 'stable/test', self.base)
        (self.repo/'setting.txt').write_text('stable\n'); self.commit('Stable change')
        (self.repo/'setting.txt').write_text('resolved\n')
        candidate = self.commit('Resolve for stable\n\n(cherry picked from commit '+source+')')
        result = policy.analyze_backports(self.repo, [{'sha': candidate,
            'message': self.git('log', '-1', '--format=%B')}], source)[0]
        self.assertEqual((result['status'], result['reason']), ('adapted', 'replay_conflicts'))

    def test_missing_source_and_unsupported_merge_are_unknown(self):
        source, candidate = self.pick()
        missing = {**candidate, 'message': '(cherry picked from commit '+'f'*40+')'}
        self.assertEqual(policy.analyze_backports(self.repo, [missing], source)[0]['status'], 'unknown')
        root = {**candidate, 'message': '(cherry picked from commit '+self.base+')'}
        result = policy.analyze_backports(self.repo, [root], source)[0]
        self.assertEqual(result['reason'], 'merge_or_root_commit_unsupported')

    def test_hostile_merge_driver_cannot_execute(self):
        (self.repo/'.gitattributes').write_text('setting.txt merge=evil\n')
        self.base = self.commit('Attribute fixture')
        source, candidate = self.pick()
        sentinel = self.repo/'must-not-exist'
        self.git('config', 'merge.evil.driver', 'touch '+str(sentinel))
        result = policy.analyze_backports(self.repo, [candidate], source)[0]
        self.assertEqual(result['reason'], 'custom_merge_configuration_unsupported')
        self.assertFalse(sentinel.exists())
        self.git('config', '--unset', 'merge.evil.driver')
        global_config = self.repo/'global-config'
        global_config.write_text('[merge "evil"]\n driver = touch '+str(sentinel)+'\n')
        with patch.dict(os.environ, {'GIT_CONFIG_GLOBAL': str(global_config)}):
            self.assertEqual(policy.analyze_backports(self.repo, [candidate], source)[0]['status'], 'clean')
        self.assertFalse(sentinel.exists())

    def test_target_policy_is_pinned_and_content_freshness_ignores_unrelated_base_advances(self):
        (self.repo/'.github').mkdir(); (self.repo/'.github/review-policy.yml').write_text(POLICY)
        (self.repo/'AGENTS.md').write_text('Keep stable fixes focused.\n')
        base = self.commit('Trusted policy')
        original = policy.load_policy(self.repo, base, self.read_git)
        (self.repo/'other.txt').write_text('Unrelated\n'); advanced = self.commit('Other change')
        self.assertEqual(policy.load_policy(self.repo, advanced, self.read_git)['sha256'], original['sha256'])
        (self.repo/'.github/review-policy.yml').write_text('version: 1\nadditional_roles: []\n')
        head = self.commit('PR tries to disable Maintainer')
        self.assertEqual(policy.load_policy(self.repo, base, self.read_git)['config']['additional_roles'], ['maintainer'])
        self.assertNotEqual(policy.load_policy(self.repo, head, self.read_git)['sha256'], original['sha256'])
        self.assertIn('backports.provenance', policy.rules(original, 'stable/test'))
        self.assertNotIn('backports.provenance', policy.rules(original, 'main'))

    def test_central_stable_defaults_and_target_branch_overrides(self):
        for branch in ['stable/2026.1', 'main', 'feature/test']:
            with self.subTest(branch=branch):
                loaded = policy.load_policy(self.repo, self.base, self.read_git)
                stable = branch.startswith('stable/')
                self.assertFalse(loaded['present'])
                self.assertEqual(loaded['config']['additional_roles'], ['maintainer'])
                self.assertEqual('backports.provenance' in policy.rules(loaded, branch), stable)
                self.assertEqual(loaded['config']['backports']['source_branch'], 'main')
        (self.repo/'.github').mkdir()
        (self.repo/'.github/review-policy.yml').write_text(
            'version: 1\nbackports:\n  source_branch: master\n'
            '  adapted_pick_requires_explanation: false\n')
        revision = self.commit('Override source and rationale policy')
        loaded = policy.load_policy(self.repo, revision, self.read_git)
        self.assertEqual(loaded['config']['additional_roles'], ['maintainer'])
        self.assertEqual(loaded['config']['backports']['source_branch'], 'master')
        self.assertEqual(set(policy.rules(loaded, 'stable/test')), {'backports.provenance'})
        (self.repo/'.github/review-policy.yml').write_text(
            'version: 1\nadditional_roles: []\nbackports:\n  target_branches: []\n')
        revision = self.commit('Explicit target-branch opt out')
        loaded = policy.load_policy(self.repo, revision, self.read_git)
        self.assertEqual(loaded['config']['additional_roles'], [])
        self.assertEqual(policy.rules(loaded, 'stable/test'), {})

    def test_policy_rejects_duplicate_keys_aliases_tags_unknown_fields_and_unsafe_sources(self):
        (self.repo/'.github').mkdir()
        for text in ['version: 1\nversion: 1\n', 'version: 1\nx: &x [*x]\n',
                     '!!python/object:os.system {}', 'version: 2\n', 'version: 1\ncommands: [id]\n',
                     'version: 1\nrule_sources: [../secret]\n']:
            with self.subTest(text=text):
                (self.repo/'.github/review-policy.yml').write_text(text)
                revision = self.commit('Invalid fixture')
                with self.assertRaises(Exception):
                    policy.load_policy(self.repo, revision, self.read_git)

    def test_symlink_and_oversized_rule_sources_are_rejected(self):
        (self.repo/'.github').mkdir(); (self.repo/'.github/review-policy.yml').write_text(POLICY)
        (self.repo/'AGENTS.md').symlink_to('/etc/passwd'); revision = self.commit('Symlink fixture')
        with self.assertRaisesRegex(ValueError, 'regular'):
            policy.load_policy(self.repo, revision, self.read_git)
        (self.repo/'AGENTS.md').unlink(); (self.repo/'AGENTS.md').write_text('x'*(policy.MAX_SOURCE_BYTES+1))
        revision = self.commit('Oversized fixture')
        with self.assertRaisesRegex(ValueError, '64 KiB'):
            policy.load_policy(self.repo, revision, self.read_git)

    def test_actual_backport_cli_reports_clean_adapted_and_unknown(self):
        source, candidate = self.pick()
        command = [sys.executable, str(REPO/'reviewskill/engine/tools/review_runner.py'), 'check-backport',
                   '--repository', str(self.repo), '--source-ref', source, '--commits', candidate['sha']]
        result = subprocess.run(command, capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)[0]['status'], 'clean')
        (self.repo/'setting.txt').write_text('adapted\n')
        self.git('add', '.'); self.git('commit', '--amend', '--no-edit')
        command[-1] = self.git('rev-parse', 'HEAD')
        result = subprocess.run(command, capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)[0]['status'], 'adapted')
        self.git('commit', '--amend', '-m', 'Direct stable fix without provenance')
        command[-1] = self.git('rev-parse', 'HEAD')
        result = subprocess.run(command, capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)[0]['status'], 'unknown')

    def test_registry_preserves_defaults_and_binds_the_requested_role(self):
        self.assertEqual(default_roles(), runner.ROLES)
        self.assertIn('maintainer', registry())
        with self.assertRaises(ValueError):
            runner.schema_for('bug-triage', 'maintainer')
        schema = runner.schema_for('pr-review', 'maintainer')
        self.assertEqual(schema['properties']['personality'], {'enum': ['maintainer']})
        self.assertIn('policy_findings', schema['required'])
        config = runner.configuration(); custom = copy.deepcopy(config)
        custom['personalities']['release-owner'] = {**custom['personalities']['maintainer'],
                                                  'label': 'Release owner', 'policy_findings': False}
        self.assertIn('release-owner', runner.schema_for('pr-review', 'release-owner', custom)['properties']['personality']['enum'])
        custom['personalities']['release-owner']['prompt'] = '../evil.md'
        with self.assertRaises(ValueError):
            registry(custom)

    def test_collector_applies_central_policy_and_replays_a_real_backport_without_consumer_config(self):
        source, candidate = self.pick()
        self.git('update-ref', 'refs/pull/1/head', candidate['sha'])
        info = {'title': 'Backport fixture', 'body': '',
                'base': {'sha': self.base, 'ref': 'stable/test',
                         'repo': {'private': False, 'full_name': 'example/repo'}},
                'head': {'sha': candidate['sha'], 'repo': {'private': False}}}
        original_git = pr_evidence.git
        def git(repo, *args):
            args = [str(self.repo) if a == 'https://github.com/example/repo.git' else a for a in args]
            return original_git(repo, *args)
        def api(path, **kwargs):
            if '/compare/' in path: return {'merge_base_commit': {'sha': self.base}}
            if '/commits?' in path: return [{'sha': candidate['sha'], 'commit': {'message': candidate['message']}}]
            raise AssertionError(path)
        for target in ['stable/test', 'main']:
            with self.subTest(target=target):
                info['base']['ref'] = target
                with patch.object(pr_evidence, 'git', side_effect=git), patch.object(pr_evidence, 'github', side_effect=api):
                    packet = pr_evidence.prepare('https://github.com/example/repo/pull/1',
                                                 self.repo/('snapshot-'+target.replace('/', '-')), info=info)
                self.assertEqual(packet['repository_policy']['config']['additional_roles'], ['maintainer'])
                self.assertFalse(packet['repository_policy']['present'])
                self.assertTrue(any(c['kind'] == 'commit' for c in packet['maintainer_checks']))
                checks = [c for c in packet['maintainer_checks'] if c['kind'] == 'backport']
                if target == 'main':
                    self.assertEqual(checks, [])
                    self.assertEqual(packet['policy_rules'], {})
                else:
                    self.assertEqual(len(checks), 1)
                    self.assertEqual(checks[0]['status'], 'clean')
                    self.assertEqual(checks[0]['source'], source)

    def test_collector_preserves_nonconsecutive_sources_and_isolates_missing_sources(self):
        sources = []
        for number in range(1, 7):
            (self.repo/f'file{number}.txt').write_text(f'upstream {number}\n')
            sources.append(self.commit(f'Upstream {number}'))
        self.git('switch', '-c', 'stable/test', self.base)
        candidates = []
        for source in [sources[1], sources[3]]:
            self.git('cherry-pick', '-x', source)
            candidates.append({'sha': self.git('rev-parse', 'HEAD'),
                               'commit': {'message': self.git('log', '-1', '--format=%B')}})
        for missing in [False, True]:
            with self.subTest(missing=missing):
                values = copy.deepcopy(candidates)
                if missing:
                    values[1]['commit']['message'] = '(cherry picked from commit '+'f'*40+')'
                bare = self.repo/('bare-'+str(missing)+'.git')
                self.git('init', '--bare', str(bare))
                loaded = policy.load_policy(self.repo, self.base, self.read_git)
                checks = policy.collect_checks(bare, loaded, 'stable/test', 'unused', self.repo.as_uri(),
                                               lambda path: values, pr_evidence.git, values[-1]['sha'])
                backports = [c for c in checks if c['kind'] == 'backport']
                self.assertEqual([c['id'] for c in backports], ['backport:1', 'backport:2'])
                self.assertEqual([c['status'] for c in backports], ['clean', 'unknown' if missing else 'clean'])

    def test_implicit_unreadable_sources_are_reported_but_explicit_sources_are_required(self):
        (self.repo/'AGENTS.md').symlink_to('/etc/passwd')
        (self.repo/'CONTRIBUTING.md').write_text('x'*(policy.MAX_SOURCE_BYTES+1))
        revision = self.commit('Optional unsupported rule files')
        loaded = policy.load_policy(self.repo, revision, self.read_git)
        self.assertEqual(loaded['sources'], [])
        self.assertEqual({w['path'] for w in loaded['source_warnings']}, {'AGENTS.md', 'CONTRIBUTING.md'})
        (self.repo/'.github').mkdir()
        (self.repo/'.github/review-policy.yml').write_text('version: 1\nrule_sources: [AGENTS.md]\n')
        revision = self.commit('Require unsupported rule file')
        with self.assertRaisesRegex(ValueError, 'regular'):
            policy.load_policy(self.repo, revision, self.read_git)

    def test_legacy_model_overrides_apply_to_maintainer_without_hosted_fallback(self):
        for filename in ['local.example.json', 'trusted-lan.example.json']:
            config = runner.configuration(runner.ROOT/'config'/filename)
            self.assertEqual(runner.role_model('maintainer', config), config['roles']['developer'])
            runner.validate_roles([*runner.ROLES, 'maintainer'], config)
        config['roles']['maintainer'] = 'lfm3-local'
        self.assertEqual(runner.role_model('maintainer', config), 'lfm3-local')
        inherited = {'models': runner.configuration()['models'], 'default_roles': ['developer']}
        with patch.object(runner, 'read', return_value=inherited):
            self.assertEqual(runner.configuration()['roles'], {'developer': 'deepseek-v4-flash'})

    def test_api_policy_preflight_matches_git_without_reading_pr_source(self):
        (self.repo/'.github').mkdir()
        (self.repo/'.github/review-policy.yml').write_text(POLICY)
        (self.repo/'AGENTS.md').write_text('Trusted requirements\n')
        revision = self.commit('Policy fixture')
        read_blobs = []
        def api(path):
            kind, sha = path.split('/')[-2:]
            if kind == 'trees':
                values = []
                for record in self.read_git(self.repo, 'ls-tree', '-z', sha).split(b'\0'):
                    if not record: continue
                    meta, name = record.decode().split('\t')
                    mode, typ, oid = meta.split()
                    values.append({'path': name, 'mode': mode, 'type': typ, 'sha': oid,
                                   'size': int(self.git('cat-file', '-s', oid))})
                return {'tree': values, 'truncated': False}
            self.assertEqual(kind, 'blobs')
            content = self.read_git(self.repo, 'cat-file', 'blob', sha)
            read_blobs.append(sha)
            return {'encoding': 'base64', 'size': len(content),
                    'content': base64.b64encode(content).decode()}
        self.assertEqual(policy.load_policy_metadata('example/repo', revision, api),
                         policy.load_policy(self.repo, revision, self.read_git))
        self.assertNotIn(self.git('rev-parse', revision+':setting.txt'), read_blobs)
        self.assertEqual(len(read_blobs), 2)

    def test_commit_budget_is_unknown_and_does_not_fetch_more_history(self):
        with patch.object(policy, 'object_git', side_effect=AssertionError('Git called')):
            checks = policy.collect_checks(self.repo, {}, 'stable/test', '/repos/example/repo/pulls/1',
                                           'unused', lambda path: [{}]*(policy.MAX_COMMITS+1),
                                           lambda *args: self.fail('Fetch called'), 'a'*40)
        self.assertEqual(checks[-1]['status'], 'unknown')
        self.assertEqual(checks[-1]['reason'], 'commit_budget_exceeded')

    def test_optional_commit_metadata_failure_is_unknown_without_replaying(self):
        def unavailable(path): raise OSError('Synthetic API failure')
        with patch.object(policy, 'object_git', side_effect=AssertionError('Git called')):
            checks = policy.collect_checks(self.repo, {}, 'stable/test', '/repos/example/repo/pulls/1',
                                           'unused', unavailable,
                                           lambda *args: self.fail('Fetch called'), 'a'*40)
        self.assertEqual(checks[-1]['status'], 'unknown')
        self.assertEqual(checks[-1]['reason'], 'commit_metadata_unavailable')

    def test_malformed_commit_metadata_is_unknown(self):
        for raw in ([None], [{'sha': None}], [{'sha': 'a'*40, 'commit': None}]):
            with self.subTest(raw=raw):
                checks = policy.collect_checks(self.repo, {}, 'main', 'unused', 'unused',
                                               lambda path: raw, self.read_git, 'a'*40)
                self.assertEqual(checks[-1]['reason'], 'commit_inventory_unverified')

    def test_policy_findings_cannot_invent_rule_references_or_override_clean_git_facts(self):
        value = {'head_sha': 'a'*40, 'personality': 'maintainer', 'conclusion': 'request_changes',
                 'summary': 'Missing rationale', 'findings': [], 'feedback': [], 'reviewed_files': [],
                 'security_notes': [], 'missing_context': [], 'verification_boundary': 'Fixture',
                 'policy_findings': [{'rule_id': 'backports.adaptation-explained',
                                      'check_ids': ['backport:1'], 'summary': 'Missing rationale',
                                      'recommendation': 'Explain adaptation.', 'label': 'chore', 'blocking': True,
                                      'merge_reason': 'The required adaptation rationale is absent.',
                                      'explanation': 'The collected adaptation has no explanation.',
                                      'missing_context_reference': None}]}
        packet = {'head_sha': 'a'*40, 'files': [],
                  'policy_rules': {'backports.adaptation-explained': 'Explain adaptations.'},
                  'maintainer_checks': [{'id': 'backport:1', 'status': 'adapted'}]}
        schema = runner.schema_for('pr-review', 'maintainer')
        runner.validate_assessment(value, 'pr-review', packet, 'maintainer', schema)
        for change in ['rule', 'check', 'clean']:
            altered = copy.deepcopy(value); evidence = copy.deepcopy(packet)
            if change == 'rule': altered['policy_findings'][0]['rule_id'] = 'invented'
            if change == 'check': altered['policy_findings'][0]['check_ids'] = ['invented']
            if change == 'clean': evidence['maintainer_checks'][0]['status'] = 'clean'
            with self.subTest(change=change), self.assertRaises(ValueError):
                runner.validate_assessment(altered, 'pr-review', evidence, 'maintainer', schema)

        value['conclusion'] = 'needs_more_evidence'
        value['missing_context'] = ['Upstream replay history is unavailable.']
        value['policy_findings'][0].update(label='question',
            missing_context_reference=value['missing_context'][0])
        packet['maintainer_checks'][0]['status'] = 'unknown'
        runner.validate_assessment(value, 'pr-review', packet, 'maintainer', schema)
        packet['maintainer_checks'][0]['status'] = 'clean'
        with self.assertRaises(runner.AssessmentError) as error:
            runner.validate_assessment(value, 'pr-review', packet, 'maintainer', schema)
        self.assertEqual(error.exception.code, 'adaptation_evidence_missing')
        packet['maintainer_checks'][0]['status'] = 'unknown'
        value['policy_findings'][0]['check_ids'] = ['invented']
        with self.assertRaises(runner.AssessmentError) as error:
            runner.validate_assessment(value, 'pr-review', packet, 'maintainer', schema)
        self.assertEqual(error.exception.code, 'policy_reference_invalid')
