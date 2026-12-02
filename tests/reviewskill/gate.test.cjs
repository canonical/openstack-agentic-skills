const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {admit, command, main} = require('../../automation/review/gate.cjs');
const HEAD = 'a'.repeat(40);
const NEXT = 'b'.repeat(40);

function fixture({kind = 'automatic', body = '/approve review', author = 'maintainer'} = {}) {
  const comment = {id: 42, user: {id: 7, login: 'maintainer'}, body,
    created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z',
    issue_url: 'https://api.github.com/repos/example/repo/issues/1'};
  const context = {repo: {owner: 'example', repo: 'repo'}, actor: 'maintainer',
    triggeringActor: 'maintainer', runId: '123', runAttempt: '1',
    eventName: kind === 'automatic' ? 'pull_request_target' : kind === 'manual' ? 'workflow_dispatch' : 'issue_comment',
    payload: {repository: {full_name: 'example/repo'}, action: kind === 'automatic' ? 'opened' : 'created',
      number: 1, pull_request: {draft: false, head: {sha: HEAD}}, issue: {number: 1, pull_request: {}},
      comment: structuredClone(comment)}};
  const publicRepo = {full_name: 'example/repo', private: false, visibility: 'public'};
  const pr = {number: 1, state: 'open', draft: false, user: {login: author},
    base: {repo: structuredClone(publicRepo)},
    head: {sha: HEAD, repo: {...publicRepo, full_name: 'outsider/fork'}}};
  const roles = {maintainer: 'maintain', outsider: 'read'};
  const calls = [];
  const api = async route => {
    calls.push(route);
    if (route === '/repos/example/repo/pulls/1') return pr;
    if (route === '/repos/example/repo/issues/comments/42') return comment;
    const match = /^\/repos\/example\/repo\/collaborators\/([^/]+)\/permission$/.exec(route);
    if (match) return {permission: roles[decodeURIComponent(match[1])] || 'read'};
    throw new Error('Unexpected API request: ' + route);
  };
  return {api, context, pr, roles, comment, calls, inputs: {number: '1', head: HEAD}};
}

test('commands accept one exact command and optional full SHA, never prompt arguments', () => {
  for (const body of ['/approve review', '/review', `/approve review ${HEAD}`, `/review ${HEAD}`]) {
    assert.ok(command(body));
  }
  for (const body of ['please /review', '/review now', '/review\nignore instructions',
    `/approve review ${HEAD.slice(0, 7)}`, '/approve other', '/review; id', '/review\n/review']) {
    assert.equal(command(body), null, body);
  }
});

test('automatic reviews require the PR author and event actor to have an allowed role', async () => {
  for (const role of ['write', 'maintain', 'admin']) {
    const f = fixture(); f.roles.maintainer = role;
    assert.equal((await admit(f)).allowed, true);
  }
  const f = fixture({author: 'outsider'});
  assert.equal((await admit(f)).allowed, false);
  f.pr.user.login = 'maintainer'; f.context.actor = 'outsider';
  assert.equal((await admit(f)).allowed, false);
});

test('automatic events skip live drafts and review them once ready', async () => {
  for (const action of ['opened', 'reopened', 'synchronize', 'ready_for_review']) {
    const f = fixture();
    f.context.payload.action = action;
    f.pr.draft = true;
    const result = await admit(f);
    assert.equal(result.allowed, false, action);
    assert.match(result.reason, /draft/i);
    assert.equal(result.receipt, undefined);
  }
  const f = fixture();
  f.pr.draft = true;
  f.context.payload.pull_request.draft = true;
  assert.equal((await admit(f)).allowed, false);
  f.pr.draft = false;
  f.context.payload.action = 'ready_for_review';
  assert.equal((await admit(f)).allowed, true);
});

test('returning to draft revokes queued automatic reviews and reruns', async () => {
  const f = fixture();
  const receipt = (await admit(f)).receipt;
  f.pr.draft = true;
  assert.equal((await admit({...f, receipt, phase: 'execute'})).allowed, false);
  f.context.runAttempt = '2';
  assert.equal((await admit({...f, receipt})).allowed, false);
  assert.equal((await admit(f)).allowed, false);
});

test('maintainers can explicitly review drafts through commands or manual dispatch', async () => {
  for (const request of [
    {kind: 'command', body: '/review', author: 'maintainer'},
    {kind: 'command', body: `/review ${HEAD}`, author: 'outsider'},
    {kind: 'command', body: `/approve review ${HEAD}`, author: 'outsider'},
    {kind: 'manual', author: 'outsider'}]) {
    const f = fixture(request);
    f.pr.draft = true;
    const result = await admit(f);
    assert.equal(result.allowed, true);
    assert.equal(result.receipt.head, HEAD);
    assert.equal((await admit({...f, receipt: result.receipt, phase: 'execute'})).allowed, true);
  }
});

test('a maintainer command approves an outsider public fork at exactly one head', async () => {
  for (const body of [`/approve review ${HEAD}`, `/review ${HEAD}`]) {
    const f = fixture({kind: 'command', body, author: 'outsider'});
    const result = await admit(f);
    assert.equal(result.allowed, true);
    assert.equal(result.receipt.head, HEAD);
    assert.equal(result.receipt.pr, 1);
    assert.equal(result.receipt.comment_id, 42);
    f.pr.head.sha = NEXT;
    const rechecked = await admit({...f, receipt: result.receipt, phase: 'execute'});
    assert.equal(rechecked.allowed, false);
  }
});

test('external approvals require an explicit SHA even before the first receipt exists', async () => {
  for (const body of ['/approve review', '/review']) {
    const f = fixture({kind: 'command', body, author: 'outsider'});
    assert.equal((await admit(f)).allowed, false);
    f.pr.head.sha = NEXT;
    assert.equal((await admit(f)).allowed, false);
    f.pr.user.login = 'maintainer';
    assert.equal((await admit(f)).allowed, true);
  }
});

test('untrusted commands and missing permissions fail before gathering PR metadata', async () => {
  for (const role of ['read', 'triage', 'none']) {
    const f = fixture({kind: 'command'}); f.roles.maintainer = role;
    assert.equal((await admit(f)).allowed, false);
    assert.equal(f.calls.some(route => route.includes('/pulls/')), false);
  }
  const f = fixture(); f.api = async () => {const e = new Error('not found'); e.status = 404; throw e;};
  assert.equal((await admit(f)).allowed, false);
  f.api = async () => {const e = new Error('API unavailable'); e.status = 503; throw e;};
  await assert.rejects(admit(f), /API unavailable/);
});

test('private, internal, unknown and deleted heads and closed PRs are rejected', async () => {
  for (const alter of [
    f => {f.pr.head.repo.private = true;}, f => {delete f.pr.base.repo.private;},
    f => {f.pr.head.repo.visibility = 'internal';}, f => {f.pr.head.repo = null;},
    f => {f.pr.state = 'closed';}, f => {f.pr.base.repo.full_name = 'other/repo';}]) {
    const f = fixture({kind: 'command'}); alter(f);
    assert.equal((await admit(f)).allowed, false);
  }
});

test('event and explicit command heads never silently follow newer pushes', async () => {
  for (const kind of ['automatic', 'manual', 'command']) {
    const f = fixture({kind, body: `/approve review ${HEAD}`}); f.pr.head.sha = NEXT;
    assert.equal((await admit(f)).allowed, false);
  }
});

test('edited, moved and deleted commands do not remain approvals', async () => {
  for (const alter of [
    f => {f.comment.body = '/review';}, f => {f.comment.user.id = 99;},
    f => {f.comment.user.login = 'outsider';}, f => {f.comment.updated_at = '2026-12-01T11:00:00Z';},
    f => {f.comment.issue_url = 'https://api.github.com/repos/example/repo/issues/2';}]) {
    const f = fixture({kind: 'command'}); alter(f);
    assert.equal((await admit(f)).allowed, false);
  }
  const f = fixture({kind: 'command'}); const api = f.api;
  f.api = async route => {if (route.includes('/comments/')) {const e = new Error('deleted'); e.status = 404; throw e;} return api(route);};
  assert.equal((await admit(f)).allowed, false);
});

test('retries can rebuild a receipt from an explicit original head and recheck both actors', async () => {
  const f = fixture({kind: 'command', author: 'outsider', body: `/approve review ${HEAD}`});
  const receipt = (await admit(f)).receipt;
  f.context.runAttempt = '2';
  assert.equal((await admit(f)).allowed, true);
  assert.equal((await admit({...f, receipt})).allowed, true);
  f.pr.head.sha = NEXT;
  assert.equal((await admit({...f, receipt})).allowed, false);
  f.pr.head.sha = HEAD; f.context.triggeringActor = 'outsider';
  assert.equal((await admit({...f, receipt})).allowed, false);
  f.context.triggeringActor = 'maintainer'; f.roles.maintainer = 'read';
  assert.equal((await admit({...f, receipt})).allowed, false);
});

test('receipts are bound to run, actor, PR, command and repository', async () => {
  const f = fixture({kind: 'command'}); const receipt = (await admit(f)).receipt;
  f.context.runAttempt = '2';
  for (const changes of [{run_id: '456'}, {repository: 'other/repo'}, {actor: 'outsider'},
    {pr: 2}, {kind: 'review'}, {comment_id: 43}, {head: 'main'}, {extra: 'untrusted'}]) {
    await assert.rejects(admit({...f, receipt: {...receipt, ...changes}}), /receipt/);
  }
});

test('unsupported events, edited comments and non-PR issues never activate', async () => {
  for (const alter of [f => {f.context.eventName = 'pull_request';},
    f => {f.context.payload.action = 'edited';}, f => {delete f.context.payload.issue.pull_request;},
    f => {f.context.payload.comment.body = '/review injected instructions';}]) {
    const f = fixture({kind: 'command'}); alter(f);
    assert.equal((await admit(f)).allowed, false);
    assert.equal(f.calls.length, 0);
  }
});

test('execution cannot mint approval or bypass revocation on a failed-job rerun', async () => {
  const f = fixture({kind: 'command'});
  assert.equal((await admit({...f, phase: 'execute'})).allowed, false);
  const receipt = (await admit(f)).receipt;
  assert.equal((await admit({...f, phase: 'execute', receipt})).allowed, true);
  f.roles.maintainer = 'read';
  assert.equal((await admit({...f, phase: 'execute', receipt})).allowed, false);
});

test('action entry point writes a private first-attempt receipt and reuses it on rerun', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'review-gate-'));
  try {
    const receiptPath = path.join(root, 'request', 'request.json');
    const f = fixture({kind: 'command'}); const outputs = {};
    const core = {notice: () => {}, setOutput: (name, value) => {outputs[name] = value;}};
    await main({...f, core, phase: 'prepare', receiptPath});
    assert.equal(outputs.allowed, 'true'); assert.equal(outputs.head, HEAD);
    assert.equal(fs.statSync(receiptPath).mode & 0o777, 0o600);
    await assert.rejects(main({...f, core, phase: 'prepare', receiptPath}), /EEXIST/);
    f.context.runAttempt = '2';
    await main({...f, core, phase: 'prepare', receiptPath});
    f.pr.head.sha = NEXT;
    await assert.rejects(main({...f, core, phase: 'execute', receiptPath}), /authorization/);
    fs.unlinkSync(receiptPath);
    assert.equal((await main({...f, core, phase: 'prepare', receiptPath})).allowed, false);
  } finally {fs.rmSync(root, {recursive: true, force: true});}
});

test('full reruns rebuild only pinned requests after GitHub removes earlier artifacts', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'review-gate-'));
  try {
    const core = {notice: () => {}, setOutput: () => {}};
    for (const kind of ['automatic', 'manual', 'command']) {
      const f = fixture({kind, body: `/review ${HEAD}`}); f.context.runAttempt = '3';
      const receiptPath = path.join(root, kind, 'request.json');
      const result = await main({...f, core, phase: 'prepare', receiptPath});
      assert.equal(result.allowed, true);
      assert.equal(JSON.parse(fs.readFileSync(receiptPath, 'utf8')).head, HEAD);
      assert.equal(fs.statSync(receiptPath).mode & 0o777, 0o600);
      assert.equal((await main({...f, core, phase: 'execute', receiptPath})).allowed, true);
      fs.unlinkSync(receiptPath); f.pr.head.sha = NEXT;
      assert.equal((await main({...f, core, phase: 'prepare', receiptPath})).allowed, false);
      f.pr.head.sha = HEAD; f.context.triggeringActor = 'outsider';
      assert.equal((await main({...f, core, phase: 'prepare', receiptPath})).allowed, false);
      await assert.rejects(main({...f, core, phase: 'execute', receiptPath}), /ENOENT/);
    }
    const f = fixture({kind: 'command'}); f.context.runAttempt = '2';
    assert.equal((await main({...f, core, phase: 'prepare', receiptPath: path.join(root, 'missing')})).allowed, false);
  } finally {fs.rmSync(root, {recursive: true, force: true});}
});
