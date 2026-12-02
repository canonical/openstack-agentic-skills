"""Read target-branch policy and collect backport facts without a checkout."""
import base64
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = '.github/review-policy.yml'
MAX_SOURCE_BYTES = 65536
MAX_COMMITS = 50
SHA = re.compile(r'[0-9a-f]{40}\Z')
DEFAULT_BACKPORTS = {
    'target_branches': ['stable/*'],
    'source_branch': 'main',
    'provenance': 'upstream-or-explained-direct-fix',
    'adapted_pick_requires_explanation': True,
}


class PolicyLoader(yaml.SafeLoader):
    pass


def unique_mapping(loader, node):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        if not isinstance(key, str) or key in result:
            raise ValueError('Policy keys must be unique strings')
        result[key] = loader.construct_object(value_node)
    return result


PolicyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)


def source_path(path):
    if (not isinstance(path, str) or not path or '\\' in path
            or any(ord(c) < 32 for c in path) or PurePosixPath(path).is_absolute()
            or any(p in {'', '.', '..', '.git'} for p in path.split('/'))):
        raise ValueError('Policy sources must be exact repository-relative paths')
    return path


def policy_blob(repo, revision, path, git):
    source_path(path)
    record = git(repo, 'ls-tree', '-z', revision, '--', path)
    if not record:
        return None
    if record.split(b' ', 1)[0] not in {b'100644', b'100755'}:
        raise ValueError('Policy sources must be regular tracked files')
    if int(git(repo, 'cat-file', '-s', f'{revision}:{path}')) > MAX_SOURCE_BYTES:
        raise ValueError('Policy source exceeds 64 KiB')
    return git(repo, 'show', f'{revision}:{path}').decode('utf-8')


def load_policy(repo, revision, git):
    text = policy_blob(repo, revision, POLICY_PATH, git)
    config = {'version': 1}
    if text is not None:
        # Reject expansion, cycles and implicit merge keys before construction.
        if any(isinstance(t, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken, yaml.tokens.TagToken))
               for t in yaml.scan(text)):
            raise ValueError('Policy aliases, anchors and explicit tags are unsupported')
        config = yaml.load(text, Loader=PolicyLoader)
        schema = json.loads((ROOT / 'runtime/schemas/review-policy.schema.json').read_text())
        Draft202012Validator(schema).validate(config)
    config['backports'] = {**DEFAULT_BACKPORTS, **config.get('backports', {})}
    if 'additional_roles' not in config:
        config['additional_roles'] = ['maintainer']
    requirements = config.get('requirements', [])
    if len({r['id'] for r in requirements}) != len(requirements):
        raise ValueError('Duplicate policy requirement IDs')
    if any(r['id'].startswith('backports.') for r in requirements):
        raise ValueError('Backport rule IDs are reserved')
    if 'backports' in config:
        object_git(repo, 'check-ref-format', 'refs/heads/' + config['backports']['source_branch'])
    sources = []
    source_warnings = []
    for path in config.get('rule_sources', ['AGENTS.md', 'CONTRIBUTING.md']):
        try:
            content = policy_blob(repo, revision, path, git)
        except (ValueError, UnicodeError):
            if 'rule_sources' in config:
                raise
            source_warnings.append({'path': path, 'reason': 'unsupported_optional_source'})
            continue
        if content is None:
            if 'rule_sources' in config:
                raise ValueError('Declared policy source is missing')
            continue
        sources.append({'path': path, 'content': content,
                        'sha256': hashlib.sha256(content.encode()).hexdigest()})
    value = {'config': config, 'sources': sources, 'source_warnings': source_warnings,
             'present': text is not None}
    fingerprint = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
    return {**value, 'revision': revision, 'sha256': fingerprint}


def load_policy_metadata(repository, revision, api):
    """Read only governing policy blobs before private PR source collection."""
    trees, blobs = {}, {}

    def entry(path):
        tree = revision
        parts = path.split('/')
        for index, name in enumerate(parts):
            if tree not in trees:
                if len(trees) >= 32:
                    raise ValueError('Policy directory lookup budget exceeded')
                data = api(f'repos/{repository}/git/trees/{tree}')
                if data.get('truncated'):
                    raise ValueError('Incomplete policy directory')
                trees[tree] = {v['path']: v for v in data['tree']}
            value = trees[tree].get(name)
            if value is None:
                return None
            if not isinstance(value.get('sha'), str) or not SHA.fullmatch(value['sha']):
                raise ValueError('Invalid policy object identity')
            if index == len(parts)-1:
                return value
            if value['type'] != 'tree':
                return None
            tree = value['sha']

    def read_git(repo, command, *args):
        path = args[-1] if command == 'ls-tree' else args[-1].split(':', 1)[1]
        value = entry(path)
        if command == 'ls-tree':
            if value is None:
                return b''
            return f"{value['mode']} {value['type']} {value['sha']}\t{path}\0".encode()
        size = value.get('size')
        if command == 'cat-file' and size is not None:
            return str(size).encode()
        sha = value['sha']
        if sha not in blobs:
            data = api(f'repos/{repository}/git/blobs/{sha}')
            if data['size'] > MAX_SOURCE_BYTES or data['encoding'] != 'base64':
                raise ValueError('Unsupported policy blob')
            content = base64.b64decode(''.join(data['content'].split()), validate=True)
            if len(content) != data['size']:
                raise ValueError('Invalid policy blob size')
            blobs[sha] = content
        return str(len(blobs[sha])).encode() if command == 'cat-file' else blobs[sha]

    return load_policy(ROOT, revision, read_git)


def stable_target(policy, branch):
    return any(fnmatch.fnmatchcase(branch, pattern)
               for pattern in policy['config'].get('backports', {}).get('target_branches', []))


def rules(policy, branch):
    result = {r['id']: r['description'] for r in policy['config'].get('requirements', [])}
    if stable_target(policy, branch):
        result['backports.provenance'] = 'Identify the upstream source or explain the direct stable fix.'
        if policy['config']['backports'].get('adapted_pick_requires_explanation', True):
            result['backports.adaptation-explained'] = 'Explain and validate adaptations to the upstream change.'
    return result


def object_git(repo, *args, check=True):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
               GIT_CONFIG_NOSYSTEM='1', GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1')
    return subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false',
                           '-c', 'core.attributesFile=/dev/null', '-C', str(repo), *args],
                          env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=60, check=check, umask=0o077)


def analyze_backports(repo, commits, source_tip):
    """Replay ordinary picks in Git's object database; never run target code."""
    checks = []
    custom_driver = object_git(repo, 'config', '--includes', '--get-regexp', r'^merge\..*\.driver$',
                               check=False)
    for index, commit in enumerate(commits, 1):
        sha = commit['sha']
        check = {'id': f'backport:{index}', 'kind': 'backport', 'candidate': sha,
                 'status': 'unknown', 'reason': 'source_missing'}
        matches = re.findall(r'\(cherry picked from commit ([0-9a-f]{40})\)', commit['message'])
        if len(set(matches)) == 1:
            source = matches[0]; check['source'] = source
            try:
                candidate = object_git(repo, 'show', '-s', '--format=%T%n%P', sha).stdout.decode().splitlines()
                original = object_git(repo, 'show', '-s', '--format=%T%n%P', source).stdout.decode().splitlines()
                candidate_parents = candidate[1].split() if len(candidate) > 1 else []
                original_parents = original[1].split() if len(original) > 1 else []
                if len(candidate_parents) != 1 or len(original_parents) != 1:
                    check['reason'] = 'merge_or_root_commit_unsupported'
                elif custom_driver.returncode != 1:
                    check['reason'] = 'custom_merge_configuration_unsupported'
                elif object_git(repo, 'merge-base', '--is-ancestor', source, source_tip,
                                check=False).returncode != 0:
                    check['reason'] = 'source_ancestry_unverified'
                else:
                    replay = object_git(repo, 'merge-tree', '--write-tree',
                                        '--merge-base=' + original_parents[0], candidate_parents[0], source,
                                        check=False)
                    if replay.returncode == 1:
                        check.update(status='adapted', reason='replay_conflicts')
                    elif replay.returncode == 0:
                        expected = replay.stdout.decode().splitlines()[0]
                        check.update(status='clean' if expected == candidate[0] else 'adapted',
                                     reason='tree_match' if expected == candidate[0] else 'tree_differs',
                                     expected_tree=expected, candidate_tree=candidate[0])
                    else:
                        check['reason'] = 'replay_unavailable'
            except (subprocess.SubprocessError, OSError, UnicodeError, IndexError):
                check['reason'] = 'history_unavailable'
        elif matches:
            check['reason'] = 'ambiguous_source'
        checks.append(check)
    return checks


def collect_checks(repo, policy, branch, url_path, remote, api, git, head):
    checks = [{'id': 'pr:metadata', 'kind': 'metadata', 'status': 'observed', 'head': head,
               'target_branch': branch}]
    try:
        raw = api(url_path + '/commits?per_page=100&page=1')
    except (OSError, ValueError):
        return checks + [{'id': 'backport:collection', 'kind': 'backport', 'status': 'unknown',
                          'reason': 'commit_metadata_unavailable'}]
    if not isinstance(raw, list):
        return checks + [{'id': 'backport:collection', 'kind': 'backport', 'status': 'unknown',
                          'reason': 'commit_inventory_unverified'}]
    if len(raw) > MAX_COMMITS:
        return checks + [{'id': 'backport:collection', 'kind': 'backport', 'status': 'unknown',
                          'reason': 'commit_budget_exceeded'}]
    commits = []
    for index, value in enumerate(raw, 1):
        sha = value.get('sha') if isinstance(value, dict) else None
        details = value.get('commit') if isinstance(value, dict) else None
        if (not isinstance(sha, str) or not SHA.fullmatch(sha)
                or not isinstance(details, dict) or not isinstance(details.get('message'), str)):
            return checks + [{'id': 'backport:collection', 'kind': 'backport', 'status': 'unknown',
                              'reason': 'commit_inventory_unverified'}]
        commit = {'sha': sha, 'message': details['message']}
        commits.append(commit)
        checks.append({'id': f'commit:{index}', 'kind': 'commit', 'status': 'observed', **commit,
                       'signature_verified': (details['verification'].get('verified')
                                              if isinstance(details.get('verification'), dict) else None)})
    if not commits or commits[-1]['sha'] != head or len({c['sha'] for c in commits}) != len(commits):
        return checks + [{'id': 'backport:collection', 'kind': 'backport', 'status': 'unknown',
                          'reason': 'commit_inventory_unverified'}]
    if not stable_target(policy, branch):
        return checks
    source_branch = policy['config']['backports']['source_branch']
    object_git(repo, 'check-ref-format', 'refs/heads/' + source_branch)
    try:
        # Fetch candidate parents first: a later depth-two fetch can otherwise
        # shorten the source ancestry needed to verify nonconsecutive picks.
        git(repo, 'fetch', '--depth=2', '--no-tags', remote, *sorted(c['sha'] for c in commits))
        git(repo, 'fetch', '--depth=128', '--no-tags', remote,
            f'refs/heads/{source_branch}:refs/review/source')
        source_tip = git(repo, 'rev-parse', 'refs/review/source').decode().strip()
        # Claims outside this bounded source history remain per-commit unknowns;
        # fetching untrusted trailer SHAs can abort evidence for valid picks.
        for check in analyze_backports(repo, commits, source_tip):
            checks.append({**check, 'source_tip': source_tip, 'source_branch': source_branch})
    except (subprocess.SubprocessError, OSError):
        checks.append({'id': 'backport:collection', 'kind': 'backport', 'status': 'unknown',
                       'reason': 'history_unavailable'})
    return checks
