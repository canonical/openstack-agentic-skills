// Evaluator-only scalar checks. This code and references never enter model payloads.
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const engine = path.resolve(root, '../../reviewskill/engine');
export default function(output, context) {
  const child = spawnSync('uv', ['run', '--frozen', '--project', engine, 'python',
    path.join(root, 'tools/evaluate.py'), 'check', '--case', context.vars.case,
    '--personality', context.vars.personality], {cwd: root, env: {...process.env,
      UV_PROJECT_ENVIRONMENT: process.env.UV_PROJECT_ENVIRONMENT || path.join(root,'.venv')}, input: output, encoding: 'utf8', timeout: 30000});
  if (child.error || child.status !== 0) return {pass: false, score: 0, reason: 'Boundary checker failed'};
  try { return JSON.parse(child.stdout); }
  catch { return {pass: false, score: 0, reason: 'Invalid boundary checker response'}; }
}
