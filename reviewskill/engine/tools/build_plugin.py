"""Generate native plugin resources from the existing skill and coordinator."""
import json
from pathlib import Path
from configure_opencode import ROOT, project_config, skill_text
from pr_evidence import PR_URL


def resources():
    skill = skill_text()
    description = next(line.removeprefix('description: ') for line in skill.splitlines()
                       if line.startswith('description: '))
    agent = project_config()['agents']['review-coordinator']
    # Native integration uses one typed, shell-free tool instead of shell text.
    agent['permissions'] = [{'action': '*', 'resource': '*', 'effect': 'deny'},
                            {'action': 'review_pr', 'resource': '*', 'effect': 'allow'},
                            {'action': 'skill', 'resource': 'review-pr', 'effect': 'allow'}]
    return {'schema_version': 1, 'skill': {'name': 'review-pr', 'description': description,
            'content': skill.split('---', 2)[2].strip()}, 'coordinator': agent,
            'url_pattern': '^' + PR_URL.pattern.removesuffix(r'\Z') + '$'}


if __name__ == '__main__':
    path = ROOT / 'plugin/resources.json'
    path.write_text(json.dumps(resources(), indent=2) + '\n')
    print(path)
