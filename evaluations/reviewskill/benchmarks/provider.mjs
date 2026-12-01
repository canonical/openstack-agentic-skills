// Thin Promptfoo adapter: execute exactly the shared CLI, never interpolate a shell.
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {readFileSync} from 'node:fs';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const engine = path.resolve(root, '../../reviewskill/engine');
export default class ReviewProvider {
  constructor(options) { this.config = options.config; }
  id() { return `review:${this.config.model}`; }
  async callApi(prompt) {
    let request;
    try { request = JSON.parse(prompt); }
    catch { return {error: 'Prompt must be a JSON assessment invocation'}; }
    try {
      if ((request.task || 'bug-triage') === 'bug-triage') {
        if (!/^BT[0-9]{3}$/.test(request.case)) throw new Error('Invalid case id');
        request.packet = JSON.parse(readFileSync(path.join(root,'cases/pilot',request.case,'input.json')));
        delete request.case;
      } else {
        request.packet = JSON.parse(readFileSync(request.packet));
      }
    } catch { return {error: 'Unable to load the selected evidence packet'}; }
    request.model = this.config.model;
    if (this.config.registry) request.config = this.config.registry;
    return await new Promise(resolve => {
      const child = spawn('uv', ['run', '--frozen', '--project', engine, 'python',
        path.join(engine, 'tools/review_runner.py'), 'benchmark'], {cwd: root, shell: false, env: {...process.env,
          UV_PROJECT_ENVIRONMENT: process.env.UV_PROJECT_ENVIRONMENT || path.join(root,'.venv'),
          REVIEW_RUNS_DIR: process.env.REVIEW_RUNS_DIR || path.join(root,'runs')}});
      let output = '', error = '';
      child.stdout.on('data', data => output += data);
      child.stderr.on('data', data => error += data);
      child.on('error', () => resolve({error: 'Unable to execute the shared review runner'}));
      child.on('close', code => {
        if (code !== 0) return resolve({error: `Shared runner exited ${code}: ${error.slice(-1000)}`});
        try { resolve(JSON.parse(output)); }
        catch { resolve({error: 'Shared runner returned invalid provider JSON'}); }
      });
      child.stdin.end(JSON.stringify(request));
    });
  }
}
