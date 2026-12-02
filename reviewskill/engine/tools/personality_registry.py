"""Validated, centrally owned role definitions shared by CLI and publication."""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = json.loads((ROOT / 'config/review.json').read_text())


def registry(config=None):
    config = DEFAULT if config is None else config
    entries = config.get('personalities', DEFAULT['personalities'])
    if not isinstance(entries, dict) or not entries or len(entries) > 16:
        raise ValueError('Expected a bounded personality registry')
    for name, entry in entries.items():
        if not re.fullmatch(r'[a-z][a-z0-9-]*', name) or not isinstance(entry, dict):
            raise ValueError('Invalid personality identity')
        if set(entry) - {'label', 'prompt', 'model', 'tasks', 'policy_findings', 'legacy_model_role'}:
            raise ValueError('Unknown personality settings')
        if (not isinstance(entry.get('label'), str) or not entry['label'].strip()
                or len(entry['label']) > 80
                or any(c in entry['label'] for c in '\n\r|')
                or not isinstance(entry.get('prompt'), str)
                or not re.fullmatch(r'personalities/[a-z][a-z0-9-]*\.md', entry['prompt'])
                or not isinstance(entry.get('tasks'), list) or not entry['tasks']
                or not all(isinstance(t, str) for t in entry['tasks'])
                or len(set(entry['tasks'])) != len(entry['tasks'])
                or set(entry['tasks']) - {'pr-review', 'bug-triage'}
                or not isinstance(entry.get('model'), str) or not entry['model']
                or type(entry.get('policy_findings', False)) is not bool):
            raise ValueError('Invalid personality definition')
        if ('legacy_model_role' in entry and (not isinstance(entry['legacy_model_role'], str)
                                             or entry['legacy_model_role'] not in entries)):
            raise ValueError('Unknown legacy model role')
    return entries


def default_roles(config=None, task='pr-review'):
    config = DEFAULT if config is None else config
    roles = config.get('default_roles', list(config.get('roles', DEFAULT['default_roles'])))
    entries = registry(config)
    if (not isinstance(roles, list) or not roles or len(set(roles)) != len(roles)
            or any(r not in entries for r in roles)):
        raise ValueError('Invalid default personalities')
    return tuple(r for r in roles if task in entries[r]['tasks'])


def role_model(role, config):
    roles = config.get('roles', {})
    definition = registry(config)[role]
    if role in roles:
        return roles[role]
    # Legacy configs own their routes through scalar assignments, including
    # local-only installations. New roles inherit an explicitly named route.
    if 'personalities' not in config and definition.get('legacy_model_role') in roles:
        return roles[definition['legacy_model_role']]
    return definition['model']
