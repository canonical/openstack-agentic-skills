"""Install a packed, unpublished plugin through OpenCode using a loopback registry.

No npm publication: the fixture accepts GET only. Official dependency metadata
is proxied read-only; the plugin package is served from the supplied tarball.
"""
import argparse
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import shutil
import threading
import time
import urllib.parse
import urllib.request

from opencode_server import private_server
from review_runner import isolated_environment


def packed_runtime(tarball):
    required = {'package.json', 'plugin/index.mjs', 'plugin/runner.mjs', 'plugin/resources.json',
                'tools/assessment.py', 'tools/artifacts.py', 'tools/routing_policy.py', 'tools/personality_registry.py', 'tools/review_policy.py',
                  'config/review.json', 'runtime/schemas/review-policy.schema.json',
                  'runtime/schemas/policy-findings.schema.json', 'personalities/maintainer.md', 'tools/review_runner.py', 'tools/lifecycle.py',
                'personalities/common.md', 'personalities/developer.md', 'personalities/sre.md',
                'personalities/product-manager.md', 'personalities/security.md', 'personalities/qa-tester.md',
                '.opencode/skills/review-pr/SKILL.md', 'pyproject.toml', 'uv.lock'}
    files = {}
    with tarfile.open(tarball) as archive:
        for member in archive.getmembers():
            name = Path(member.name)
            if name.is_absolute() or '..' in name.parts or name.parts[0] != 'package' or member.issym() or member.islnk():
                raise ValueError('Unsafe npm archive member')
            relative = name.relative_to('package')
            if {'evaluator', 'runs', 'node_modules', '.git', 'cases', 'tests', 'manifests'} & set(relative.parts) or relative.name in {'.npmrc','.env'}:
                raise ValueError('Excluded data in runtime package')
            if member.isfile():files[str(relative)]=archive.extractfile(member).read()
    if not required <= set(files):raise ValueError('Incomplete runtime package')
    package = json.loads(files['package.json'])
    if package.get('dependencies'):raise ValueError('Unexpected runtime npm dependencies')
    return package, files


def verify(tarball, out, review_url):
    out = out.resolve();out.mkdir(parents=True,exist_ok=False)
    raw = tarball.read_bytes()
    package, packed = packed_runtime(tarball)
    name, version = package['name'], package['version']
    requests = []
    class Registry(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_GET(self):
            requests.append(self.path)
            pathname = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
            if pathname == '/'+name or pathname == '/'+name+'/'+version:
                item = {**package, 'dist': {'tarball':f'http://127.0.0.1:{self.server.server_port}/{name}/-/package.tgz',
                        'shasum':hashlib.sha1(raw).hexdigest(),
                        'integrity':'sha512-'+base64.b64encode(hashlib.sha512(raw).digest()).decode()}}
                body = json.dumps(item if pathname.endswith('/'+version) else
                                  {'name':name,'dist-tags':{'latest':version},'versions':{version:item}}).encode()
            elif pathname == '/'+name+'/-/package.tgz':body=raw
            else:
                try:
                    with urllib.request.urlopen('https://registry.npmjs.org'+self.path,timeout=40) as response:body=response.read()
                except Exception:
                    self.send_error(502);return
            self.send_response(200);self.send_header('Content-Type','application/octet-stream' if pathname.endswith('.tgz') else 'application/json')
            self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    registry=ThreadingHTTPServer(('127.0.0.1',0),Registry)
    threading.Thread(target=registry.serve_forever,daemon=True).start()
    project = None
    try:
        project=Path(tempfile.mkdtemp(prefix='review-plugin-unrelated-'));env=isolated_environment(project)
        env.update(XDG_CONFIG_HOME=str(out/'config'),XDG_CACHE_HOME=str(out/'cache'),
                   REVIEW_RUNS_DIR=str(out/'reviews'),NPM_CONFIG_REGISTRY=f'http://127.0.0.1:{registry.server_port}',
                   npm_config_registry=f'http://127.0.0.1:{registry.server_port}',
                   NPM_CONFIG_CACHE=str(out/'npm-cache'),npm_config_cache=str(out/'npm-cache'))
        started=time.monotonic()
        result=subprocess.run(['opencode','plugin','add',name+'@'+version],cwd=project,env=env,capture_output=True,text=True,timeout=180)
        (out/'install-stdout.txt').write_text(result.stdout);(out/'install-stderr.txt').write_text(result.stderr)
        (out/'registry-requests.json').write_text(json.dumps(requests,indent=2))
        (out/'package-receipt.json').write_text(json.dumps({'name':name,'version':version,'tarball_sha256':hashlib.sha256(raw).hexdigest(),
                'install_exit':result.returncode,'install_seconds':time.monotonic()-started},indent=2))
        if result.returncode:raise ValueError('OpenCode plugin add failed; inspect retained install output')
        shutil.copytree(Path(env['OPENCODE_CONFIG_DIR']),out/'installed-config')
        if not any(name+'/-/package.tgz' in request for request in requests):raise ValueError('Packed plugin was not fetched from loopback registry')
        with private_server('opencode',project,env,'review-coordinator') as (url,client):
            authorization='Basic '+base64.b64encode((client['OPENCODE_SERVER_USERNAME']+':'+client['OPENCODE_SERVER_PASSWORD']).encode()).decode()
            query=urllib.parse.urlencode({'location[directory]':str(project)})
            def api(endpoint,body=None):
                req=urllib.request.Request(url+endpoint+'?'+query,data=json.dumps(body).encode() if body is not None else None,
                    headers={'Authorization':authorization,'Content-Type':'application/json'})
                with urllib.request.urlopen(req,timeout=180) as response:
                    content=response.read();return json.loads(content) if content else None
            discovery={key:api('/api/'+key) for key in ['agent','command','skill','plugin']}
            (out/'discovery.json').write_text(json.dumps(discovery,indent=2))
            if not any(x['name']=='review-pr' for x in discovery['command']['data']):raise ValueError('Native command missing')
            if not any(x['id']=='review-pr' for x in discovery['skill']['data']):raise ValueError('Native skill missing')
            if not any(x['id']=='review-coordinator' for x in discovery['agent']['data']):raise ValueError('Native coordinator missing')
            skill = next(x for x in discovery['skill']['data'] if x['id']=='review-pr')
            installed_root = Path(skill['path']).parents[3]
            for relative, content in packed.items():
                if (installed_root / relative).read_bytes() != content:
                    raise ValueError('Installed package bytes differ from tarball: ' + relative)
            (out/'installed-inventory.json').write_text(json.dumps({relative:hashlib.sha256(content).hexdigest()
                         for relative,content in packed.items()},indent=2))
            print('Installed package and native resources discovered.',flush=True)
            if review_url:
                session=api('/api/session',{'title':'Packed native review plugin verification'})['data'];sid=session['id']
                api('/api/session/'+sid+'/command',{'name':'review-pr','text':review_url})
                deadline=time.monotonic()+2150
                while time.monotonic()<deadline:
                    result=subprocess.run(['opencode','session','export','--server',url,sid],cwd=project,env=client,capture_output=True,text=True,timeout=30)
                    if result.returncode==0:
                        exported=json.loads(result.stdout);(out/'session.json').write_text(json.dumps(exported,indent=2))
                        assistants=[m for m in exported['messages'] if m['type']=='assistant']
                        if assistants and assistants[-1].get('finish')=='stop':
                            actions=[c for m in assistants for c in m.get('content',[]) if c.get('type')=='tool']
                            if actions and all(t['state']['status'] not in ['pending','running'] for t in actions):
                                (out/'tool-actions.json').write_text(json.dumps(actions,indent=2))
                                native=[t for t in actions if t['name']=='review_pr']
                                if len(native)!=1 or native[0]['state']['status']!='completed':
                                    raise ValueError('Expected one completed native review_pr invocation')
                                print('Native command completed; inspect tool/runner outcomes separately.',flush=True)
                                print('Review output directories: '+str(list((out/'reviews').glob('pr-*'))),flush=True);break
                    time.sleep(1)
                else:raise TimeoutError('Native review command exceeded verification bound')
        removed=subprocess.run(['opencode','plugin','remove',name+'@'+version],cwd=project,env=env,
                               capture_output=True,text=True,timeout=60)
        (out/'remove-stdout.txt').write_text(removed.stdout)
        (out/'remove-stderr.txt').write_text(removed.stderr)
        (out/'remove-result.json').write_text(json.dumps({'exit_code':removed.returncode},indent=2))
        if removed.returncode:raise ValueError('Native plugin removal failed')
        config=Path(env['OPENCODE_CONFIG_DIR'])/'opencode.json'
        remaining=json.loads(config.read_text()).get('plugins',[]) if config.exists() else []
        if any((entry if isinstance(entry,str) else entry.get('package'))==name+'@'+version for entry in remaining):
            raise ValueError('Plugin still present after native removal')
        print('Native plugin removal verified.',flush=True)
        print('Artifacts: '+str(out),flush=True)
    finally:
        registry.shutdown();registry.server_close()
        if project is not None:shutil.rmtree(project)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tarball',type=Path,required=True);parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--review-url',help='Optional live native command; may incur model charges')
    args=parser.parse_args();verify(args.tarball,args.out,args.review_url)
