const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {main} = require('../../automation/review/usage.cjs');

test('complete session credits reach the native guard and Actions summary', async () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'review-usage-'));
  const file = path.join(directory, 'review-usage.jsonl');
  const outputPath = path.join(directory, 'agent_usage.jsonl');
  const exports = [];
  const summaries = [];
  const core = {exportVariable: (...args) => exports.push(args),
    summary: {addRaw: value => ({write: async () => summaries.push(value)})}};
  try {
    fs.writeFileSync(file, '{"ai_credits":7}\n{"ai_credits":2}\n');
    await main({core, path: file, outputPath});
    assert.deepEqual(exports, [['GH_AW_AIC', '9']]);
    assert.equal(fs.readFileSync(outputPath, 'utf8'), fs.readFileSync(file, 'utf8'));
    assert.equal(fs.statSync(outputPath).mode & 0o777, 0o600);
    assert.match(summaries[0], /9\.0000 AI credits/);
    assert.match(summaries[0], /not provider billing/);
  } finally {
    fs.rmSync(directory, {recursive: true});
  }
});

test('missing totals preserve the conservative guard and invalid totals fail without leaking input', async () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'review-usage-'));
  const file = path.join(directory, 'review-usage.jsonl');
  const outputPath = path.join(directory, 'agent_usage.jsonl');
  const notices = [];
  const core = {notice: message => notices.push(message),
    exportVariable: () => assert.fail('Unavailable usage must not export credits')};
  try {
    await main({core, path: file, outputPath});
    assert.match(notices[0], /conservative estimate/);
    assert.equal(fs.existsSync(outputPath), false);
    for (const content of ['', 'SOURCE_DO_NOT_LOG', 'null', '[]', '{}',
      '{"ai_credits":0}', '{"ai_credits":-1}', '{"ai_credits":"2"}',
      '{"ai_credits":true}', '{"ai_credits":1e999}',
      '{"ai_credits":1,"source":"SOURCE_DO_NOT_LOG"}',
      '{"ai_credits":1e308}\n{"ai_credits":1e308}']) {
      fs.writeFileSync(file, content);
      await assert.rejects(main({core, path: file, outputPath}), /^Error: Invalid review usage (accounting|total)$/);
      assert.equal(fs.existsSync(outputPath), false);
    }
  } finally {
    fs.rmSync(directory, {recursive: true});
  }
});
