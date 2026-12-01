"""Bounded private OpenCode 2 server startup; never persist its credentials."""
import base64
from contextlib import contextmanager
import os
from pathlib import Path
import re
import signal
import subprocess
import time
import tempfile
import urllib.parse
import urllib.request
import json
from lifecycle import check_stop


def verify_local_provider(url, directory, env, endpoint, model_id):
    """Fail before submitting evidence unless only the local provider is active."""
    credentials = env['OPENCODE_SERVER_USERNAME'] + ':' + env['OPENCODE_SERVER_PASSWORD']
    headers = {'Authorization': 'Basic ' + base64.b64encode(credentials.encode()).decode()}
    query = urllib.parse.urlencode({'location[directory]': str(directory)})
    request = urllib.request.Request(url + '/api/provider?' + query, headers=headers)
    deadline = time.monotonic() + 5
    checks = 0
    while True:
        check_stop()
        with urllib.request.urlopen(request, timeout=5) as response:
            providers = json.load(response)['data']
        checks += 1
        active = [p for p in providers if p.get('activation') != 'disabled']
        if len(active) == 1 and active[0]['id'] == 'local':
            break
        # Agent discovery can complete before the provider registry applies
        # project configuration. No evidence is submitted during this wait.
        if time.monotonic() >= deadline:
            raise ValueError('Local-only provider policy was not enforced by OpenCode')
        time.sleep(0.1)
    provider = active[0]
    if (provider['package'] != '@opencode/ai/providers/openai-compatible'
            or provider.get('settings', {}).get('baseURL') != endpoint):
        raise ValueError('OpenCode local provider endpoint/package mismatch')
    request = urllib.request.Request(url + '/api/model?' + query, headers=headers)
    with urllib.request.urlopen(request, timeout=5) as response:
        models = json.load(response)['data']
    selected = [m for m in models if m['providerID'] == 'local' and m['id'] == model_id]
    if (len(selected) != 1 or not selected[0].get('enabled')
            or selected[0]['package'] != provider['package']
            or selected[0].get('settings', {}).get('baseURL') != endpoint
            or selected[0]['modelID'] != model_id):
        raise ValueError('OpenCode resolved local model endpoint/identity mismatch')
    # Credentials from the registry are never retained in run artifacts.
    return {'provider': 'local', 'base_url': endpoint, 'package': provider['package'],
            'model_id': model_id, 'active_providers': ['local'], 'registry_checks': checks}


@contextmanager
def private_server(executable, directory, env, agent=None):
    directory = Path(directory)
    fd, name = tempfile.mkstemp(prefix='review-opencode-server-', suffix='.log')
    os.close(fd)
    log = Path(name)
    with log.open('wb') as output:
        process = subprocess.Popen([executable, 'serve', '--hostname', '127.0.0.1', '--port', '0'],
            cwd=directory, env=env, stdout=output, stderr=subprocess.STDOUT, start_new_session=True, umask=0o077)
        try:
            deadline = time.monotonic() + 45
            url = password = None
            while time.monotonic() < deadline:
                check_stop()
                text = log.read_text(errors='replace')
                address = re.search(r'server listening on (http://127\.0\.0\.1:[0-9]+)', text)
                credential = re.search(r'server password ([^\r\n]+)', text)
                if address and credential:
                    url, password = address[1], credential[1]
                    break
                if process.poll() is not None:
                    raise ValueError('Private OpenCode server stopped during startup')
                time.sleep(0.1)
            if not url:
                raise ValueError('Timed out starting private OpenCode server')
            headers = {'Authorization': 'Basic ' + base64.b64encode(('opencode:' + password).encode()).decode()}
            query = urllib.parse.urlencode({'location[directory]': str(directory)})
            while time.monotonic() < deadline:
                check_stop()
                request = urllib.request.Request(url + '/api/agent?' + query, headers=headers)
                with urllib.request.urlopen(request, timeout=5) as response:
                    agents = json.load(response)['data']
                if agents and (agent is None or any(a['name'] == agent for a in agents)):
                    break
                time.sleep(0.1)
            else:
                raise ValueError('Timed out waiting for OpenCode agent configuration')
            client_env = env.copy()
            client_env['OPENCODE_SERVER_PASSWORD'] = password
            client_env['OPENCODE_SERVER_USERNAME'] = 'opencode'
            yield url, client_env
        finally:
            try:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        process.wait()
            finally:
                log.unlink(missing_ok=True)


def verify_hosted_route(url, directory, env, settings):
    """Withhold private evidence unless only the approved hosted route is active."""
    provider, model_id = settings['id'].split('/', 1)
    credentials = env['OPENCODE_SERVER_USERNAME'] + ':' + env['OPENCODE_SERVER_PASSWORD']
    headers = {'Authorization': 'Basic ' + base64.b64encode(credentials.encode()).decode()}
    query = urllib.parse.urlencode({'location[directory]': str(directory)})
    deadline = time.monotonic() + 5
    checks = 0
    while True:
        check_stop()
        request = urllib.request.Request(url + '/api/provider?' + query, headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            providers = json.load(response)['data']
        active = [p['id'] for p in providers if p.get('activation') != 'disabled']
        checks += 1
        if active == [provider]:
            request = urllib.request.Request(url + '/api/model?' + query, headers=headers)
            with urllib.request.urlopen(request, timeout=5) as response:
                models = json.load(response)['data']
            selected = [m for m in models if m['providerID'] == provider and m['id'] == model_id]
            if len(selected) == 1:
                model = selected[0]
                endpoint = ((model.get('settings') or {}).get('baseURL') or '').rstrip('/')
                if (model.get('enabled') and model.get('modelID') == model_id
                        and endpoint == 'https://openrouter.ai/api/v1'
                        and (model.get('body') or {}).get('provider') == settings['provider_routing']):
                    return {'provider': provider, 'model_id': model_id, 'base_url': endpoint,
                            'provider_routing': settings['provider_routing'],
                            'active_providers': active, 'registry_checks': checks}
        if time.monotonic() >= deadline:
            raise ValueError('Approved private PR routing was not enforced by OpenCode')
        time.sleep(0.1)
