// Contributor notices use trusted metadata only; they never authorize inference.
const {publicRepository, hasReviewPermission} = require('./gate.cjs');
const ACTIONS = new Set(['opened', 'reopened', 'synchronize', 'ready_for_review']);
const SHA = /^[0-9a-f]{40}$/;

async function notify({api, context, post}) {
  if (context.eventName !== 'pull_request_target' || !ACTIONS.has(context.payload.action)) return false;
  const repository = `${context.repo.owner}/${context.repo.repo}`;
  const number = context.payload.number;
  const head = context.payload.pull_request?.head?.sha;
  if (!/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repository)
      || repository.split('/').some(part => part === '.' || part === '..')
      || context.payload.repository?.full_name !== repository
      || !Number.isSafeInteger(number) || number <= 0 || !SHA.test(head || '')) {
    throw new Error('Invalid approval notice context');
  }
  const prPath = `/repos/${repository}/pulls/${number}`;
  const current = async () => {
    try {return await api(prPath);} catch (error) {
      if (error.status === 404) return null;
      throw error;
    }
  };
  const eligible = pr => pr?.number === number && pr.state === 'open' && pr.draft !== true
    && pr.base?.repo?.full_name === repository && publicRepository(pr.base?.repo)
    && publicRepository(pr.head?.repo) && pr.head.sha === head;
  const pr = await current();
  if (!eligible(pr) || await hasReviewPermission(api, repository, pr.user?.login)) return false;
  const marker = `<!-- agentic-review:approval-required:${head} -->`;
  for (let page = 1; ; page++) {
    const comments = await api(`/repos/${repository}/issues/${number}/comments?per_page=100&page=${page}`);
    if (comments.some(comment => comment.user?.login === 'github-actions[bot]'
        && comment.user.type === 'Bot' && comment.body?.includes(marker))) return false;
    if (comments.length < 100) break;
  }
  // Avoid posting an obsolete command when a push arrived during pagination.
  if (!eligible(await current())) return false;
  await post(`${marker}
Automated review requires maintainer approval for this pull request.

A maintainer with write access can approve a review of commit \`${head}\` by commenting:

\`\`\`text
/approve review ${head}
\`\`\`

Alternatively, use \`/review ${head}\` to request a review of the same commit.

Approval applies only to this revision. New commits require a new approval.`);
  return true;
}

module.exports = {notify};
