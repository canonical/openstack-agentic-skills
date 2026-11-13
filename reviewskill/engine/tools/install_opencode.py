"""Install the shared command, coordinator and skill without editing user config."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

from configure_opencode import ROOT, command_text, project_config, skill_text

RECEIPT = 'review-personalities-install.json'
FILES = ('commands/review-pr.md', 'agents/review-coordinator.md', 'skills/review-pr/SKILL.md')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def files_for(root=ROOT):
    agent = project_config(root)['agents']['review-coordinator'].copy()
    body = agent.pop('system')
    # JSON values are valid YAML flow values; no YAML runtime dependency required.
    frontmatter = '\n'.join(key + ': ' + json.dumps(value) for key, value in agent.items())
    return dict(zip(FILES, (command_text(root), '---\n' + frontmatter + '\n---\n' + body + '\n', skill_text(root))))


def safe_target(directory, relative):
    path = directory / relative
    for entry in (path, *path.parents):
        if entry == directory:
            break
        if entry.is_symlink():
            raise ValueError('Refusing symlink at ' + str(entry))
    return path


def previous_receipt(directory):
    path = safe_target(directory, RECEIPT)
    if not path.exists():
        return None
    value = json.loads(path.read_text())
    if (not isinstance(value, dict) or value.get('package') != 'review-personalities'
            or not isinstance(value.get('files'), dict) or set(value['files']) != set(FILES)
            or any(not isinstance(digest, str) or len(digest) != 64
                   or any(c not in '0123456789abcdef' for c in digest)
                   for digest in value['files'].values())):
        raise ValueError('Unrecognized install receipt; refusing to modify it')
    return value


def install(directory, root=ROOT):
    directory = Path(directory).expanduser().resolve()
    contents = files_for(root)
    previous = previous_receipt(directory)
    # Preflight every resource before changing any file; never overwrite unrelated
    # content or discard edits to an earlier installation.
    for relative, text in contents.items():
        path = safe_target(directory, relative)
        if not path.exists():
            continue
        digest = sha(path.read_bytes())
        if digest == sha(text.encode()):
            continue
        if previous is None or digest != previous['files'][relative]:
            raise ValueError('Existing file is unowned or modified: ' + str(path))
    for relative, text in contents.items():
        path = safe_target(directory, relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    receipt = {'package': 'review-personalities', 'version': 1, 'checkout': str(root.resolve()),
               'files': {name: sha(text.encode()) for name, text in contents.items()}}
    (directory / RECEIPT).write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def uninstall(directory):
    directory = Path(directory).expanduser().resolve()
    previous = previous_receipt(directory)
    if previous is None:
        raise ValueError('No review-personalities installation receipt')
    for relative, digest in previous['files'].items():
        path = safe_target(directory, relative)
        if path.exists() and sha(path.read_bytes()) != digest:
            raise ValueError('Installed file was modified: ' + str(path))
    for relative in previous['files']:
        safe_target(directory, relative).unlink(missing_ok=True)
    (directory / RECEIPT).unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['install', 'uninstall'])
    base = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home() / '.config')))
    parser.add_argument('--config-dir', type=Path, default=base / 'opencode')
    args = parser.parse_args()
    try:
        if args.action == 'install':
            result = install(args.config_dir)
            print(json.dumps({'installed': list(result['files']), 'config_dir': str(args.config_dir.expanduser().resolve()),
                              'checkout': result['checkout']}, indent=2))
        else:
            uninstall(args.config_dir)
            print('Removed owned review-personalities files; other configuration unchanged.')
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
