// Deterministic admission for public PR reviews. No PR code or model calls.
const fs = require('node:fs');
const path = require('node:path');

const SHA = /^[0-9a-f]{40}$/;
const LOGIN = /^[A-Za-z0-9][A-Za-z0-9-]*\[bot\]$/;
const HUMAN_LOGIN = /^[A-Za-z0-9][A-Za-z0-9-]*$/;
const ROLES = new Set(['admin', 'maintain', 'write']);
const PR_ACTIONS = new Set(['opened', 'reopened', 'synchronize', 'ready_for_review']);
const FIELDS = ['version', 'run_id', 'repository', 'event', 'kind', 'actor', 'pr', 'head', 'comment_id'];

function command(body) {
  if (typeof body !== 'string') return null;
  const match = /^(\/approve review|\/review)(?: ([0-9a-f]{40}))?$/.exec(body.trim());
  return match ? {kind: match[1] === '/review' ? 'review' : 'approve', head: match[2]} : null;
}

function positive(value) {
  return typeof value === 'string' && /^[1-9][0-9]*$/.test(value);
}

function publicRepository(repo) {
  return repo && repo.private === false && (repo.visibility == null || repo.visibility === 'public');
}

async function hasReviewPermission(api, repository, login) {
  if (typeof login !== 'string' || (!HUMAN_LOGIN.test(login) && !LOGIN.test(login))) return false;
  try {
    const data = await api(`/repos/${repository}/collaborators/${encodeURIComponent(login)}/permission`);
    return ROLES.has(data.permission);
  } catch (error) {
    if (error.status !== 404) throw error;
    return false;
  }
}

function origin(context, inputs) {
  const event = context.payload;
  if (context.eventName === 'pull_request_target' && PR_ACTIONS.has(event.action)) {
    return {kind: 'automatic', pr: event.number, head: event.pull_request?.head?.sha, comment_id: null};
  }
  if (context.eventName === 'issue_comment' && event.action === 'created' && event.issue?.pull_request) {
    const parsed = command(event.comment?.body);
    if (parsed) return {...parsed, pr: event.issue.number, comment_id: event.comment.id};
  }
  if (context.eventName === 'workflow_dispatch' && positive(inputs.number) && SHA.test(inputs.head || '')) {
    return {kind: 'manual', pr: Number(inputs.number), head: inputs.head, comment_id: null};
  }
  return null;
}

async function admit({api, context, inputs = {}, receipt = null, phase = 'prepare'}) {
  const repository = `${context.repo.owner}/${context.repo.repo}`;
  if (!/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repository)
      || repository.split('/').some(part => part === '.' || part === '..')
      || context.payload.repository?.full_name !== repository
      || !positive(String(context.runId)) || !positive(String(context.runAttempt))) {
    throw new Error('Invalid trusted workflow context');
  }
  if (phase !== 'prepare' && phase !== 'execute') throw new Error('Invalid admission phase');
  const request = origin(context, inputs);
  const deny = reason => ({allowed: false, reason});
  if (!request) return deny('No supported review request.');
  if (!Number.isSafeInteger(request.pr) || request.pr <= 0) throw new Error('Invalid PR number');
  const retry = Number(context.runAttempt) > 1;
  // Full reruns discard earlier artifacts. Only an immutable head from the
  // original event can replace a missing receipt; never follow the live head.
  if (!receipt && (phase === 'execute' || (retry && !SHA.test(request.head || '')))) {
    return deny('Pinned request missing; post a fresh review command.');
  }
  if (!retry && phase === 'prepare' && receipt) throw new Error('Unexpected admission receipt');
  if (receipt) {
    if (JSON.stringify(Object.keys(receipt).sort()) !== JSON.stringify([...FIELDS].sort())
        || receipt.version !== 1 || receipt.run_id !== String(context.runId)
        || receipt.repository !== repository || receipt.event !== context.eventName
        || receipt.kind !== request.kind || receipt.actor !== context.actor
        || receipt.pr !== request.pr || receipt.comment_id !== request.comment_id
        || !SHA.test(receipt.head) || (request.head && request.head !== receipt.head)) {
      throw new Error('Admission receipt does not match the original request');
    }
  }
  const permissions = new Map();
  const maintainer = async login => {
    if (!permissions.has(login)) permissions.set(login, await hasReviewPermission(api, repository, login));
    return permissions.get(login);
  };
  if (!await maintainer(context.actor) || !await maintainer(context.triggeringActor)) {
    return deny('The event actor and rerun initiator must have write, maintain or admin access.');
  }
  const existing = async route => {
    try {return await api(route);} catch (error) {
      if (error.status === 404) return null;
      throw error;
    }
  };
  const pr = await existing(`/repos/${repository}/pulls/${request.pr}`);
  if (!pr || pr.number !== request.pr || pr.base?.repo?.full_name !== repository || pr.state !== 'open'
      || !publicRepository(pr.base?.repo) || !publicRepository(pr.head?.repo)
      || !SHA.test(pr.head?.sha || '')) {
    return deny('Review requires an open PR with affirmatively public base and head repositories.');
  }
  if (request.kind === 'automatic' && pr.draft === true) {
    return deny('Draft PRs are not reviewed automatically; use a maintainer /review command.');
  }
  const authorTrusted = await maintainer(pr.user?.login);
  if (request.kind === 'automatic' && !authorTrusted) {
    return deny('Awaiting a maintainer /approve review command for this contributor PR.');
  }
  if (request.comment_id !== null && !request.head && !authorTrusted) {
    return deny(`External PRs require /approve review ${pr.head.sha} or /review ${pr.head.sha}.`);
  }
  if (request.comment_id !== null) {
    if (!Number.isSafeInteger(request.comment_id) || request.comment_id <= 0) throw new Error('Invalid comment ID');
    const comment = await existing(`/repos/${repository}/issues/comments/${request.comment_id}`);
    const original = context.payload.comment;
    if (!comment || comment.id !== request.comment_id || comment.user?.login !== context.actor
        || comment.user?.id !== original.user?.id || comment.body !== original.body
        || comment.created_at !== original.created_at || comment.updated_at !== original.updated_at
        || comment.issue_url !== `https://api.github.com/repos/${repository}/issues/${request.pr}`) {
      return deny('The original maintainer command was edited, deleted or belongs to another PR.');
    }
  }
  const head = receipt?.head || request.head || pr.head.sha;
  if (!SHA.test(head || '') || head !== pr.head.sha) {
    return deny('PR head changed; post a fresh approval or review command.');
  }
  const approved = receipt || {version: 1, run_id: String(context.runId), repository,
    event: context.eventName, kind: request.kind, actor: context.actor,
    pr: request.pr, head, comment_id: request.comment_id};
  return {allowed: true, reason: 'Authorized public PR review at the pinned head.', receipt: approved};
}

async function main({api, context, inputs, core, phase, receiptPath}) {
  let receipt = null;
  if (phase === 'execute' || (Number(context.runAttempt) > 1 && fs.existsSync(receiptPath))) {
    const stat = fs.lstatSync(receiptPath);
    if (!stat.isFile() || stat.isSymbolicLink() || stat.size > 4096) throw new Error('Invalid admission file');
    receipt = JSON.parse(fs.readFileSync(receiptPath, 'utf8'));
  }
  const result = await admit({api, context, inputs, receipt, phase});
  core.notice(result.reason);
  core.setOutput('allowed', String(result.allowed));
  if (result.allowed) {
    const serialized = JSON.stringify(result.receipt);
    core.setOutput('number', String(result.receipt.pr));
    core.setOutput('head', result.receipt.head);
    if (phase === 'prepare' && !receipt) {
      fs.mkdirSync(path.dirname(receiptPath), {recursive: true, mode: 0o700});
      fs.writeFileSync(receiptPath, serialized + '\n', {mode: 0o600, flag: 'wx'});
    }
  } else if (phase === 'execute') {
    throw new Error('Review authorization or freshness check failed before inference');
  }
  return result;
}

module.exports = {admit, command, main, publicRepository, hasReviewPermission};
