import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {createHash, randomUUID} from 'node:crypto';
import path from 'node:path';
process.umask(0o077);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const [config, repeat, packetPath, ...extra] = process.argv.slice(2);
const usesPacket = ['format-ab.json', 'model-screening.json'].includes(config);
if (!['smoke.json', 'matrix.json', 'format-ab.json', 'model-screening.json'].includes(config) || !/^[1-9][0-9]*$/.test(repeat)
    || extra.length || (usesPacket ? !packetPath : packetPath)) {
  throw new Error('Expected CONFIG REPEAT; packet experiments additionally require a saved PR packet path');
}
mkdirSync(path.join(root, 'runs'), {recursive: true});
const name = `${config.replace('.json','')}-${usesPacket ? randomUUID() : Date.now()}`;
let configPath = path.join(root, 'benchmarks', config);
let output = path.join(root, 'runs', name + '.json');
if (usesPacket) {
  const data = readFileSync(path.resolve(packetPath));
  const packet = JSON.parse(data);
  if (packet.task !== 'pr-review' || !/^[0-9a-f]{40}$/.test(packet.head_sha)) {
    throw new Error('Expected a saved pinned PR evidence packet');
  }
  const directory = path.join(root, 'runs', name);
  mkdirSync(directory);
  const snapshot = path.join(directory, 'packet.json');
  writeFileSync(snapshot, data);
  const settings = JSON.parse(readFileSync(configPath, 'utf8'));
  for (const test of settings.tests) {
    if (test.vars.task === 'pr-review') test.vars.packet_json = JSON.stringify(snapshot);
  }
  for (const provider of settings.providers) provider.id = 'file://' + path.join(root, 'benchmarks/provider.mjs');
  configPath = path.join(directory, 'config.json');
  output = path.join(directory, 'results.json');
  writeFileSync(configPath, JSON.stringify(settings, null, 2));
  writeFileSync(path.join(directory, 'experiment.json'), JSON.stringify({
    purpose: config === 'format-ab.json' ? 'format_only' : 'compatibility_and_format', semantic_status: 'not_graded', repeats: Number(repeat),
    expected_attempts: settings.tests.length * settings.providers.length * Number(repeat),
    pr_packet_sha256: createHash('sha256').update(data).digest('hex'), head_sha: packet.head_sha,
    template_sha256: createHash('sha256').update(readFileSync(path.join(root, 'benchmarks', config))).digest('hex'),
    source_packet: path.resolve(packetPath), variants: [...new Set(settings.tests.map(test => test.vars.variant))],
    models: settings.providers.map(provider => provider.config.model),
  }, null, 2));
  console.log((config === 'format-ab.json' ? 'Format comparison artifacts: ' : 'Model screening artifacts: ') + directory);
}
const child = spawnSync(path.join(root, 'node_modules/.bin/promptfoo'), ['eval', '--config',
  configPath, '--repeat', repeat, '--no-cache', '--no-share',
  '--no-progress-bar', '--max-concurrency', '4', '--output', output],
  {cwd: root, stdio: 'inherit', env: {...process.env, PROMPTFOO_DISABLE_TELEMETRY: '1'}});
process.exit(child.status ?? 1);
