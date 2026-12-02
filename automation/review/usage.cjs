const fs = require('node:fs');

async function main({core, path = '/tmp/gh-aw/agent/review-usage.jsonl',
                     outputPath = '/tmp/gh-aw/agent_usage.jsonl'}) {
  if (!fs.existsSync(path)) {
    core.notice('Complete review usage unavailable; the daily guard retains its conservative estimate.');
    return;
  }
  let records;
  try {
    records = fs.readFileSync(path, 'utf8').trim().split('\n').map(line => JSON.parse(line));
  } catch {
    throw new Error('Invalid review usage accounting');
  }
  if (!records.length || records.some(record => !record || typeof record !== 'object'
      || Array.isArray(record) || Object.keys(record).length !== 1
      || typeof record.ai_credits !== 'number' || !Number.isFinite(record.ai_credits)
      || record.ai_credits <= 0)) {
    throw new Error('Invalid review usage accounting');
  }
  const credits = records.reduce((sum, record) => sum + record.ai_credits, 0);
  if (!Number.isFinite(credits)) throw new Error('Invalid review usage total');
  // Publish only validated numeric records after the engine output has passed
  // the compiler's redaction and recovery-envelope checks.
  const pending = outputPath + '.pending';
  const fd = fs.openSync(pending, fs.constants.O_WRONLY | fs.constants.O_CREAT
    | fs.constants.O_TRUNC | fs.constants.O_NOFOLLOW, 0o600);
  try {
    fs.fchmodSync(fd, 0o600);
    fs.writeFileSync(fd, records.map(record => JSON.stringify(record) + '\n').join(''));
  } finally {
    fs.closeSync(fd);
  }
  fs.renameSync(pending, outputPath);
  core.exportVariable('GH_AW_AIC', String(credits));
  await core.summary.addRaw(`Review inference: ${credits.toFixed(4)} AI credits from OpenCode-reported costs. This is not provider billing.\n`).write();
}

module.exports = {main};
