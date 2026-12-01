// The native adapter owns process invocation only. All review logic stays in Python.
import {spawn} from 'node:child_process';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {homedir} from 'node:os';
import path from 'node:path';

export function validateUrl(value, pattern) {
  if (typeof value !== 'string' || !new RegExp(pattern).test(value) || /\s/.test(value))
    throw new Error('Expected exactly one HTTPS github.com OWNER/REPO/pull/NUMBER URL');
  const pieces = value.slice('https://github.com/'.length).split('/');
  if (['.', '..'].includes(pieces[0]) || ['.', '..'].includes(pieces[1]))
    throw new Error('Invalid GitHub owner/repository');
  return value;
}

export function invocation(root, url, env = process.env) {
  const lock = createHash('sha256').update(readFileSync(path.join(root, 'uv.lock'))).digest('hex').slice(0,16);
  const data = env.XDG_DATA_HOME || path.join(homedir(), '.local/share');
  const cache = env.XDG_CACHE_HOME || path.join(homedir(), '.cache');
  return {args: ['run', '--frozen', '--project', root, 'python', path.join(root, 'tools/review_runner.py'),
                'review-command', '--url', url],
    env: {...env, UV_PROJECT_ENVIRONMENT: path.join(cache, 'review-personalities', lock, 'venv'),
          REVIEW_RUNS_DIR: env.REVIEW_RUNS_DIR || path.join(data, 'review-personalities', 'runs'),
          PYTHONDONTWRITEBYTECODE: '1'}};
}

export function runReview(root, url, {signal, timeoutMs = 2_100_000, spawnProcess = spawn, preflight = false} = {}) {
  if (signal?.aborted) return Promise.reject(new Error('Review cancelled before launch'));
  const spec = invocation(root, url);
  if (preflight) spec.args[spec.args.length - 3] = 'check-public-pr';
  return new Promise((resolve, reject) => {
    const child = spawnProcess('uv', spec.args, {cwd: root, env: spec.env, shell: false,
                                               detached: process.platform !== 'win32', stdio: ['ignore','pipe','pipe']});
    let stdout = '', stderr = '', stopped = null, forceTimer;
    const terminate = reason => {
      if (stopped) return;
      stopped = reason;
      const kill = sig => {if (!child.pid) return; try {process.platform === 'win32' ? child.kill(sig) : process.kill(-child.pid,sig);} catch (error) {if(error.code!=='ESRCH') throw error;}};
      kill('SIGTERM');
      forceTimer = setTimeout(() => kill('SIGKILL'), 15_000); forceTimer.unref();
    };
    const abort = () => terminate('Review cancelled');
    signal?.addEventListener('abort', abort, {once:true});
    const timer = setTimeout(() => terminate('Review timed out'), timeoutMs); timer.unref();
    const clean = () => {clearTimeout(timer);clearTimeout(forceTimer);signal?.removeEventListener('abort',abort);};
    child.stdout.on('data',data=>stdout+=data);
    child.stderr.on('data',data=>stderr+=data);
    child.on('error',error=>{clean();reject(new Error(`Unable to start uv: ${error.message}. Install uv and Python 3.12+.`));});
    child.on('close',(code,sig)=>{clean();
      if(stopped) return reject(new Error(stopped));
      const content = [stdout.trim(), stderr.trim() ? 'Runner diagnostics:\n'+stderr.trim() : '',
        code!==0 ? `Review runner exited ${code ?? sig}; no successful review is implied.` : ''].filter(Boolean).join('\n\n');
      resolve({content, metadata:{exit_code:code, signal:sig, semantic_status:'not_graded'}});
    });
  });
}
