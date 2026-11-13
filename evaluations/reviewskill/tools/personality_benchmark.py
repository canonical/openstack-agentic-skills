"""Frozen full-personality matrix plus matched QA calibration; no semantic judge."""
import argparse
import concurrent.futures
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys

from evaluation_runtime import runner, ROOT, ENGINE_ROOT
from artifacts import private_directory, write_private
import evaluate
from evidence_version import packet_digest

MODELS=['deepseek-v4-flash','glm-5.3-flash','qwen3.8-27b','minimax-m3.1-flash']


def plan(pr_packet, seed=20261027):
    settings=runner.configuration()
    cases={f'BT{n:03}':evaluate.reference_for(f'BT{n:03}')[0] for n in range(1,13)}
    packets={**cases,'PR994':runner.read(pr_packet)}
    models={name:runner.model_settings(name,settings) for name in MODELS}
    attempts=[]
    # The control trial 1 on BT010 is also the matrix's sole QA/BT010 trial.
    for trial in range(1,4):
        blocks=[(packet,variant) for packet in ['BT010','PR994'] for variant in ['current','qa-ledger-v1']]
        random.Random(seed+trial).shuffle(blocks)
        for packet,variant in blocks:
            for model in MODELS:
                main=packet=='BT010' and variant=='current' and trial==1
                attempts.append({'task':'bug-triage' if packet=='BT010' else 'pr-review',
                    'case':packet,'personality':'qa-tester','model':model,'variant':variant,'trial':trial,
                    'cohorts':['qa-calibration','main-matrix'] if main else ['qa-calibration']})
    for case in cases:
        for role in runner.ROLES:
            if case=='BT010' and role=='qa-tester':continue
            for model in MODELS:
                attempts.append({'task':'bug-triage','case':case,'personality':role,'model':model,
                                 'variant':'current','trial':1,'cohorts':['main-matrix']})
    for i,a in enumerate(attempts):
        a['id']=f"attempt-{i+1:04}"
        packet=packets[a['case']]
        text,_,schema=runner.payload(a['task'],packet,a['personality'],a['variant'])
        a['payload_sha256']=runner.digest(text.encode())
        a['packet_sha256']=packet_digest(packet)
    refs={case:runner.read(ROOT/f'evaluator/pilot/{case}/reference.json') for case in cases}
    return {'version':1,'purpose':'development_model_selection','seed':seed,'timeout_seconds':900,
            'workers':4,'models':models,'expected_attempts':len(attempts),
            'expected_main_matrix':240,'expected_qa_calibration':48,
            'main_matrix_repeats':1,'qa_calibration_repeats':3,'semantic_status':'pending_assistant_review',
            'independent_human_review':False,'packets':packets,'references':refs,
            'attempts':attempts}


def summarize(value, rows):
    main=[r for r in rows if 'main-matrix' in r['attempt']['cohorts']]
    lines=['# Per-personality development benchmark','',
           f"Scheduled {value['expected_attempts']}; recorded {len(rows)}. Main matrix: {len(main)}/240.",
           'All failures remain in scheduled denominators. Semantic scores are pending; no model winner follows from scalar checks.','',
           '| Personality | Model | Scheduled | Recorded | Valid | Scalar pass | Median seconds | Reported cost (coverage) |',
           '| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |']
    import statistics
    for role in runner.ROLES:
        for model in value['models']:
            chosen=[r for r in main if r['attempt']['personality']==role and r['attempt']['model']==model]
            latencies=[r['result']['elapsed_seconds'] for r in chosen if 'elapsed_seconds' in r['result']]
            costs=[r['result']['cost'] for r in chosen if r['result'].get('cost') is not None]
            median=f'{statistics.median(latencies):.1f}' if latencies else 'unavailable'
            total=f'{sum(costs):.6f} ({len(costs)}/{len(chosen)})' if costs else 'unavailable'
            lines.append(f"| {role} | {model} | 12 | {len(chosen)} | {sum(r['result']['status']=='valid' for r in chosen)} | "
                         f"{sum(r.get('scalar',{}).get('pass',False) for r in chosen)} | {median} | {total} |")
    lines+=['','QA calibration is a separate matched control/candidate cohort; its repeats are not additional independent bugs.',
            'The main table uses exactly one current-prompt trial per case/personality/model. Cost values are reported upstream, not independently metered.','']
    return '\n'.join(lines)


def execute(value, out):
    out=Path(out).resolve();private_directory(out, exist_ok=False)
    write_private(out/'plan.json', json.dumps(value,indent=2))
    rows=[]
    def one(a):
        packet=value['packets'][a['case']]
        text,_,_=runner.payload(a['task'],packet,a['personality'],a['variant'])
        if runner.digest(text.encode())!=a['payload_sha256']:raise ValueError('Prompt drift after plan freeze')
        config=runner.configuration()
        if runner.model_settings(a['model'],config)!=value['models'][a['model']]:raise ValueError('Model setting drift')
        result=runner.assess(a['task'],packet,a['personality'],a['model'],out/a['id'],config,a['variant'],value['timeout_seconds'])
        row={'attempt':a,'result':result}
        if result['status']=='valid' and a['task']=='bug-triage':
            assessment=runner.read(Path(result['artifact_dir'])/'assessment.json')
            row['scalar']=evaluate.scalar_boundaries(assessment,a['case'],a['personality'])
        return row
    with concurrent.futures.ThreadPoolExecutor(max_workers=value['workers']) as pool:
        futures={pool.submit(one,a):a for a in value['attempts']}
        for future in concurrent.futures.as_completed(futures):
            a=futures[future]
            try:row=future.result()
            except Exception as error:row={'attempt':a,'result':{'status':'failed','error':str(error),'failure_stage':'benchmark'}}
            rows.append(row);rows.sort(key=lambda r:r['attempt']['id'])
            write_private(out/'results.json', json.dumps(rows,indent=2))
            write_private(out/'report.md', summarize(value,rows))
            print(f"{len(rows)}/{value['expected_attempts']} {a['id']} {a['case']} {a['personality']} {a['model']} {a['variant']}: {row['result']['status']}",flush=True)
    return rows


def freeze(out, pr_packet=None):
    out = Path(out).resolve()
    private_directory(out, exist_ok=False)
    source = out / 'source'
    private_directory(source, exist_ok=False)
    files = {}
    components = [('reviewskill/engine', ENGINE_ROOT), ('evaluations/reviewskill', ROOT)]
    for prefix, component in components:
        paths = subprocess.check_output(
            ['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z', '--', '.'],
            cwd=component).decode().split('\0')
        for name in sorted(set(filter(None, paths))):
            original = component / name
            if not original.is_file():
                continue
            relative = prefix + '/' + name
            target = source / relative
            private_directory(target.parent, exist_ok=True)
            shutil.copyfile(original, target)
            files[relative] = runner.digest(target.read_bytes())
    if pr_packet is not None:
        write_private(out / 'pr-packet.json', Path(pr_packet).read_bytes())
    repository = ROOT.parents[1]
    receipt = {
        'source_commit': subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=repository, text=True).strip(),
        'working_diff_sha256': runner.digest(subprocess.check_output(
            ['git', 'diff', 'HEAD', '--binary', '--no-ext-diff', '--no-textconv', '--',
             'reviewskill/engine', 'evaluations/reviewskill'], cwd=repository)),
        'source_files': files,
        'pr_packet_sha256': runner.digest((out / 'pr-packet.json').read_bytes())
            if pr_packet is not None else None,
    }
    write_private(out / 'source-receipt.json', json.dumps(receipt, indent=2))
    return source


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pr-packet',type=Path,required=True);parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--execute',action='store_true');parser.add_argument('--frozen-source',action='store_true')
    args=parser.parse_args()
    if not args.execute:
        value=plan(args.pr_packet);print(json.dumps({k:v for k,v in value.items() if k not in ['packets','references','attempts']},indent=2));return
    if not args.frozen_source:
        source=freeze(args.out,args.pr_packet)
        env=dict(__import__('os').environ);env['UV_PROJECT_ENVIRONMENT']=env.get('UV_PROJECT_ENVIRONMENT') or str(ROOT/'.venv')
        code=subprocess.call(['uv','run','--frozen','--project',str(source/'reviewskill/engine'),'python',str(source/'evaluations/reviewskill/tools/personality_benchmark.py'),
                              '--pr-packet',str(args.out.resolve()/'pr-packet.json'),'--out',str(args.out.resolve()/'run'),
                              '--execute','--frozen-source'],cwd=source,env=env)
        raise SystemExit(code)
    value=plan(args.pr_packet);rows=execute(value,args.out)
    raise SystemExit(any(r['result']['status']!='valid' for r in rows))


if __name__=='__main__':main()
