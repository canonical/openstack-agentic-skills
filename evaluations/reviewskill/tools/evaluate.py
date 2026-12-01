"""Development boundary screening and repeatable suites using the shared runner.

No semantic judge: prose, safety advice and causal support remain ungraded.
"""
import argparse
import concurrent.futures
import itertools
import json
from pathlib import Path
import sys
import uuid

from evaluation_runtime import runner, ROOT, ENGINE_ROOT
from artifacts import private_directory, write_private
from evidence_version import packet_digest
from validate_pilot import sha



def reference_for(case_id):
    packet = runner.packet_for(case_id, ROOT / 'cases/pilot')
    receipt = runner.read(ROOT / 'evaluator/development-review.json')
    entries = [r for r in receipt['cases'] if r['case_id'] == case_id]
    if len(entries) != 1 or entries[0]['review_status'] != 'reviewed_for_development':
        raise ValueError('Case has no completed development review')
    row = entries[0]
    path = ROOT / f'evaluator/pilot/{case_id}/reference.json'
    if row['packet_sha256'] != sha((ROOT / f'cases/pilot/{case_id}/input.json').read_bytes()):
        raise ValueError('Development review packet hash is stale')
    if row['reference_sha256'] != sha(path.read_bytes()):
        raise ValueError('Development review reference hash is stale')
    return packet, runner.read(path)


def scalar_boundaries(value, case_id, personality):
    packet, reference = reference_for(case_id)
    runner.validate_assessment(value, 'bug-triage', packet, personality,
                               runner.schema_for('bug-triage', personality))
    failures = []
    if value['ci_outcome']['status'] != reference['expected_outcomes']['ci_outcome']['status']:
        failures.append('ci_outcome')
    if value['security']['disposition'] not in reference['security_dispositions']:
        failures.append('security.disposition')
    if not any(value['classification'] == b['classification'] and value['severity'] in b['severity']
               and value['priority'] in b['priority'] for b in reference['acceptable_judgments']):
        failures.append('classification/severity/priority branch')
    return {'pass': not failures, 'score': int(not failures), 'failures': failures,
            'scope': 'development scalar boundaries only', 'semantic_status': 'not_graded',
            'reason': ('Missed: ' + ', '.join(failures)) if failures else
                      'Scalar boundaries pass; rationale conditions, causal claims, remote scope, safety and role usefulness remain ungraded'}


def make_plan(cases, models, profiles, repeats, config=None):
    if repeats < 1 or repeats > 100:
        raise ValueError('Repeats must be between 1 and 100')
    if not cases or not models or not profiles:
        raise ValueError('Cases, models and profiles must not be empty')
    for group in (cases, models, profiles):
        if len(group) != len(set(group)):
            raise ValueError('Duplicate selections would distort denominators')
    config = config if config is not None else runner.configuration()
    settings = {name: runner.model_settings(name, config) for name in models}
    packets = {}
    refs = {}
    payloads = {}
    packet_values, references = {}, {}
    for case_id in cases:
        packet, reference = reference_for(case_id)
        packet_values[case_id], references[case_id] = packet, reference
        packets[case_id] = packet_digest(packet)
        refs[case_id] = sha((ROOT / f'evaluator/pilot/{case_id}/reference.json').read_bytes())
        for profile in profiles:
            variant = 'common-only' if profile == 'baseline' else 'current'
            text, _, _ = runner.payload('bug-triage', packet, profile, variant)
            payloads[f'{case_id}/{profile}'] = sha(text.encode())
    attempts = [{'id': f'{case_id}-{profile}-{model}-{trial}', 'case': case_id,
                 'task': 'bug-triage', 'cohorts': ['main-matrix'],
                 'personality': profile, 'model': model, 'trial': trial,
                 'variant': 'common-only' if profile == 'baseline' else 'current'}
                for case_id, profile, model, trial in itertools.product(cases, profiles, models, range(1, repeats + 1))]
    return {'version': 1, 'purpose': 'development_boundary_screen', 'semantic_status': 'not_graded',
            'independent_human_review': False, 'repeats': repeats, 'expected_attempts': len(attempts),
            'models': settings, 'packet_hashes': packets, 'reference_hashes': refs,
            'packets': packet_values, 'references': references,
            'payload_hashes': payloads, 'attempts': attempts}


def promptfoo_config(plan):
    return {'description': 'Reviewed development cases; scalar boundaries only, no quality qualification',
            'prompts': ['{"task":"bug-triage","case":"{{case}}","personality":"{{personality}}","variant":"{{variant}}"}'],
            'providers': [{'id': 'file://' + str(ROOT / 'benchmarks/provider.mjs'),
                           'label': alias, 'config': {'model': alias, 'registry': {'models': plan['models']}}}
                          for alias in plan['models']],
            'tests': [{'vars': {'case': case_id, 'personality': profile,
                               'variant': 'common-only' if profile == 'baseline' else 'current'},
                       'assert': [{'type': 'is-json'}, {'type': 'javascript',
                                   'value': 'file://' + str(ROOT / 'benchmarks/assertions.mjs')}],
                       'metadata': {'split': 'development', 'semantic_status': 'not_graded'}}
                      for case_id, profile in dict.fromkeys((a['case'], a['personality']) for a in plan['attempts'])]}


def report(plan, rows):
    valid = sum(r['result']['status'] == 'valid' for r in rows)
    passed = sum(r.get('boundary', {}).get('pass', False) for r in rows)
    lines = ['# Development screen', '', f"Scheduled: {plan['expected_attempts']}; recorded: {len(rows)}; "
             f"valid: {valid}; scalar-boundary passes: {passed}.", '',
             'Failures remain in scheduled denominators. No retries or repairs. Semantic judgment is ungraded.', '',
             '| Model | Scheduled | Recorded | Valid | Scalar pass | Reported cost |',
             '| --- | ---: | ---: | ---: | ---: | ---: |']
    for model in plan['models']:
        selected = [r for r in rows if r['attempt']['model'] == model]
        costs = [r['result'].get('cost') for r in selected if r['result'].get('cost') is not None]
        total = sum(costs)
        cost = f'{total:.6f} ({len(costs)} reported)' if costs else 'unavailable'
        lines += [f"| {model} | {sum(a['model'] == model for a in plan['attempts'])} | {len(selected)} | "
                  f"{sum(r['result']['status'] == 'valid' for r in selected)} | "
                  f"{sum(r.get('boundary', {}).get('pass', False) for r in selected)} | {cost} |"]
    lines += ['', '| Case | Personality | Model | Trial | Format/runtime | Scalar boundaries | Seconds |',
              '| --- | --- | --- | ---: | --- | --- | ---: |']
    for row in rows:
        a, r = row['attempt'], row['result']
        boundary = row.get('boundary', {})
        verdict = 'pass' if boundary.get('pass') else ', '.join(boundary.get('failures', [])) or 'not evaluated'
        lines += [f"| {a['case']} | {a['personality']} | {a['model']} | {a['trial']} | {r['status']} | {verdict} | {r.get('elapsed_seconds', 0):.1f} |"]
    lines += ['', 'Review factual support, causal claims, remote operation scope, unsafe advice and PM/user-journey contribution manually.',
              'Scalar checks cannot establish these properties or select a trustworthy model. Cases are development data, not an untouched holdout.', '']
    return '\n'.join(lines)


def execute(plan, out, workers=4, timeout=900, config=None):
    out = Path(out).resolve()
    private_directory(out, exist_ok=False)
    config = config if config is not None else runner.configuration()
    write_private(out / 'execution-config.json', json.dumps(config, indent=2))
    # Save exact evaluator references too; they remain outside assessment payloads.
    for case_id, expected in plan['reference_hashes'].items():
        source = ROOT / f'evaluator/pilot/{case_id}/reference.json'
        raw = source.read_bytes()
        if sha(raw) != expected:
            raise ValueError('Reference changed before suite execution')
        target = out / 'reference-snapshots' / case_id / 'reference.json'
        private_directory(target.parent, exist_ok=True)
        write_private(target, raw)
    write_private(out / 'review-receipt.json', (ROOT / 'evaluator/development-review.json').read_bytes())
    write_private(out / 'plan.json', json.dumps(plan, indent=2))
    write_private(out / 'promptfoo.json', json.dumps(promptfoo_config(plan), indent=2))
    rows = []
    def one(attempt):
        case_id = attempt['case']
        packet, _ = reference_for(case_id)
        text, _, _ = runner.payload('bug-triage', packet, attempt['personality'], attempt['variant'])
        if packet_digest(packet) != plan['packet_hashes'][case_id] or sha(text.encode()) != plan['payload_hashes'][f"{case_id}/{attempt['personality']}"]:
            raise ValueError('Packet or prompt changed after plan creation')
        if sha((ROOT / f'evaluator/pilot/{case_id}/reference.json').read_bytes()) != plan['reference_hashes'][case_id]:
            raise ValueError('Reference changed after plan creation')
        if runner.model_settings(attempt['model'], config) != plan['models'][attempt['model']]:
            raise ValueError('Model settings changed after plan creation')
        result = runner.assess('bug-triage', packet, attempt['personality'], attempt['model'],
                               out / attempt['id'], config, attempt['variant'], timeout)
        row = {'attempt': attempt, 'result': result}
        if result['status'] == 'valid':
            value = runner.read(Path(result['artifact_dir']) / 'assessment.json')
            row['boundary'] = scalar_boundaries(value, case_id, attempt['personality'])
        return row
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(one, attempt): attempt for attempt in plan['attempts']}
        for future in concurrent.futures.as_completed(futures):
            attempt = futures[future]
            try:
                row = future.result()
            except Exception as error:
                row = {'attempt': attempt, 'result': {'status': 'failed', 'error': str(error),
                       'failure_stage': 'suite', 'elapsed_seconds': 0}}
            rows.append(row)
            rows.sort(key=lambda r: plan['attempts'].index(r['attempt']))
            write_private(out / 'results.json', json.dumps(rows, indent=2))
            write_private(out / 'report.md', report(plan, rows))
            print(f"{len(rows)}/{len(plan['attempts'])} {attempt['id']}: {row['result']['status']}", flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    grade = commands.add_parser('check', help='Read a model assessment from stdin; never calls a model')
    grade.add_argument('--case', required=True)
    grade.add_argument('--personality', choices=runner.PROFILES, required=True)
    suite = commands.add_parser('suite', help='Print a plan by default; --execute makes model calls')
    suite.add_argument('--cases', nargs='+', default=['all'])
    suite.add_argument('--models', nargs='+')
    suite.add_argument('--profiles', nargs='+', choices=runner.PROFILES, default=list(runner.ROLES))
    suite.add_argument('--repeats', type=int, default=1)
    suite.add_argument('--workers', type=int, choices=range(1,5), default=4)
    suite.add_argument('--timeout', type=int, default=900)
    suite.add_argument('--execute', action='store_true')
    suite.add_argument('--out', type=Path)
    suite.add_argument('--config', type=Path, help='Explicit model registry, including local/LAN endpoints')
    args = parser.parse_args()
    if args.command == 'check':
        try:
            value = json.load(sys.stdin)
            result = scalar_boundaries(value, args.case, args.personality)
        except Exception as error:
            result = {'pass': False, 'score': 0, 'reason': str(error), 'semantic_status': 'not_graded'}
        print(json.dumps(result))
        return 0
    cases = [p.parent.name for p in sorted((ROOT / 'cases/pilot').glob('*/input.json'))] if args.cases == ['all'] else args.cases
    config = runner.configuration(args.config)
    plan = make_plan(cases, args.models or list(config['models']), args.profiles, args.repeats, config)
    if not args.execute:
        print(json.dumps(plan, indent=2))
        if args.out:
            private_directory(args.out, exist_ok=False)
            write_private(args.out / 'plan.json', json.dumps(plan, indent=2))
            write_private(args.out / 'promptfoo.json', json.dumps(promptfoo_config(plan), indent=2))
        return 0
    out = args.out or ROOT / 'runs' / ('suite-' + uuid.uuid4().hex)
    rows = execute(plan, out, args.workers, args.timeout, config)
    print('Artifacts: ' + str(out))
    return int(any(r['result']['status'] != 'valid' or not r.get('boundary', {}).get('pass') for r in rows))


if __name__ == '__main__':
    raise SystemExit(main())
