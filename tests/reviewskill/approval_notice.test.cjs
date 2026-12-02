const {test} = require('node:test');
const assert = require('node:assert/strict');
const {notify} = require('../../automation/review/approval_notice.cjs');
const HEAD = 'a'.repeat(40);
const NEXT = 'b'.repeat(40);

function fixture() {
  const context = {eventName: 'pull_request_target', repo: {owner: 'example', repo: 'repo'},
    payload: {action: 'opened', number: 1, repository: {full_name: 'example/repo'},
      pull_request: {head: {sha: HEAD}}}};
  const pr = {number: 1, state: 'open', draft: false, user: {login: 'contributor'},
    base: {repo: {full_name: 'example/repo', private: false}},
    head: {sha: HEAD, repo: {full_name: 'contributor/repo', private: false}}};
  const comments = [];
  const calls = [];
  const roles = {contributor: 'read'};
  const api = async route => {
    calls.push(route);
    if (route === '/repos/example/repo/pulls/1') return pr;
    if (route.startsWith('/repos/example/repo/issues/1/comments?')) {
      const page = Number(new URL('https://api.github.com' + route).searchParams.get('page'));
      return comments.slice((page - 1) * 100, page * 100);
    }
    const match = route.match(/^\/repos\/example\/repo\/collaborators\/([^/]+)\/permission$/);
    if (match) return {permission: roles[match[1]] || 'read'};
    throw new Error('Unexpected request: ' + route);
  };
  const posted = [];
  const post = async body => {
    posted.push(body);
    comments.push({body, user: {login: 'github-actions[bot]', type: 'Bot'}});
  };
  return {context, pr, comments, calls, roles, api, post, posted};
}

test('external PRs receive professional commands for the current commit and each new push', async () => {
  const f = fixture();
  assert.equal(await notify(f), true);
  assert.match(f.posted[0], /Automated review requires maintainer approval/);
  assert.ok(f.posted[0].includes(`/approve review ${HEAD}`));
  assert.ok(f.posted[0].includes(`/review ${HEAD}`));
  assert.equal(await notify(f), false);
  for (const action of ['synchronize', 'reopened', 'ready_for_review']) {
    f.context.payload.action = action;
    assert.equal(await notify(f), false);
  }
  f.pr.head.sha = f.context.payload.pull_request.head.sha = NEXT;
  f.context.payload.action = 'synchronize';
  assert.equal(await notify(f), true);
  assert.equal(f.posted.length, 2);
  assert.ok(f.posted[1].includes(`/approve review ${NEXT}`));
});

test('draft contributor PRs remain quiet until marked ready', async () => {
  for (const action of ['opened', 'reopened', 'synchronize', 'ready_for_review']) {
    const f = fixture();
    f.context.payload.action = action;
    f.pr.draft = true;
    assert.equal(await notify(f), false, action);
    assert.equal(f.posted.length, 0);
    assert.equal(f.calls.some(route => route.includes('/comments?')), false);
    f.pr.draft = false;
    f.context.payload.action = 'ready_for_review';
    assert.equal(await notify(f), true);
    assert.equal(f.posted.length, 1);
  }
});

test('maintainer PRs, unsupported events and nonpublic or stale PRs receive no notice', async () => {
  for (const alter of [
    f => {f.roles.contributor = 'write';}, f => {f.roles.contributor = 'maintain';},
    f => {f.roles.contributor = 'admin';}, f => {f.context.eventName = 'issue_comment';},
    f => {f.context.payload.action = 'closed';}, f => {f.pr.state = 'closed';},
    f => {f.pr.base.repo.private = true;}, f => {delete f.pr.head.repo.private;},
    f => {f.pr.head.repo = null;}, f => {f.pr.head.sha = NEXT;},
    f => {f.pr.base.repo.full_name = 'other/repo';}]) {
    const f = fixture(); alter(f);
    assert.equal(await notify(f), false);
    assert.equal(f.posted.length, 0);
  }
});

test('deduplication paginates and only trusts notices posted by GitHub Actions', async () => {
  const f = fixture(); await notify(f); const notice = f.comments.pop();
  f.comments.push(...Array.from({length: 100}, () => ({body: 'Discussion', user: {login: 'user', type: 'User'}})), notice);
  assert.equal(await notify(f), false);
  assert.ok(f.calls.some(route => route.endsWith('page=2')));
  f.comments.at(-1).user = {login: 'contributor', type: 'User'};
  assert.equal(await notify(f), true);
});

test('permission API failures do not produce approval notices', async () => {
  const f = fixture(); const api = f.api;
  f.api = async route => {
    if (route.includes('/permission')) {const error = new Error('Unavailable'); error.status = 503; throw error;}
    return api(route);
  };
  await assert.rejects(notify(f), /Unavailable/);
  assert.equal(f.posted.length, 0);
});

test('a push, closure or return to draft during pagination suppresses an obsolete notice', async () => {
  for (const change of [f => {f.pr.head.sha = NEXT;}, f => {f.pr.state = 'closed';},
    f => {f.pr.draft = true;}]) {
    const f = fixture(); const api = f.api;
    f.api = async route => {const result = await api(route); if (route.includes('/comments?')) change(f); return result;};
    assert.equal(await notify(f), false);
    assert.equal(f.posted.length, 0);
  }
});

test('invalid context and submission failures cannot silently claim a posted notice', async () => {
  const f = fixture(); f.context.payload.number = '../2';
  await assert.rejects(notify(f), /Invalid approval notice context/);
  assert.equal(f.calls.length, 0);
  const g = fixture();
  g.post = async () => {throw new Error('Forbidden');};
  await assert.rejects(notify(g), /Forbidden/);
});
