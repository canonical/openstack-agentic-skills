import test, {after} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,mkdtempSync,rmSync,existsSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {spawn} from 'node:child_process';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {EventEmitter,once} from 'node:events';
import {PassThrough} from 'node:stream';
import {setup,reviewCommand} from '../../reviewskill/engine/plugin/index.mjs';
import {validateUrl, invocation, runReview} from '../../reviewskill/engine/plugin/runner.mjs';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../reviewskill/engine');
const resource=JSON.parse(readFileSync(path.join(root,'plugin/resources.json')));
const previousRuns=process.env.REVIEW_RUNS_DIR;
const temporaryRuns=mkdtempSync(path.join(tmpdir(),'review-plugin-tests-'));
process.env.REVIEW_RUNS_DIR=temporaryRuns;
after(()=>{rmSync(temporaryRuns,{recursive:true,force:true});
  if(previousRuns===undefined) delete process.env.REVIEW_RUNS_DIR; else process.env.REVIEW_RUNS_DIR=previousRuns;});


test('URL validation rejects additional instructions and non-GitHub origins',()=>{
  for(const url of ['https://github.com/a/b/pull/1;echo bad','https://evil.test/a/b/pull/1',
    'https://github.com/a/b/pull/1\n','https://github.com/../b/pull/1','https://github.com/a/b/pull/1?x=1'])
    assert.throws(()=>validateUrl(url,resource.url_pattern));
  assert.equal(validateUrl('https://github.com/a/b/pull/1',resource.url_pattern),'https://github.com/a/b/pull/1');
});
test('runtime env and fixed argv keep package read-only',()=>{
  const url='https://github.com/a/b/pull/1';
  const spec=invocation(root,url,{XDG_CACHE_HOME:'/tmp/review-test-cache',XDG_DATA_HOME:'/tmp/review-test-data'});
  assert.equal(spec.args.at(-1),url);assert.ok(!spec.args.includes('--out'));
  assert.ok(spec.env.UV_PROJECT_ENVIRONMENT.startsWith('/tmp/review-test-cache/'));
  assert.equal(spec.env.REVIEW_RUNS_DIR,'/tmp/review-test-data/review-personalities/runs');
  assert.equal(spec.env.PYTHONDONTWRITEBYTECODE,'1');
});
test('one registry shares native command skill agent and typed tool',async()=>{
  let agent,skill,tool,command;const calls=[];
  const ctx={agent:{transform:async cb=>cb({update:(id,cb)=>{agent={id};cb(agent);}})},
    skill:{transform:async cb=>cb({add:v=>skill=v})},tool:{transform:async cb=>cb({add:v=>tool=v})},
    command:{transform:async cb=>cb({add:v=>command=v})},session:{
      switchAgent:async v=>calls.push(['agent',v]),switchModel:async v=>calls.push(['model',v]),
      prompt:async v=>calls.push(['prompt',v])}};
  await setup(ctx);
  assert.equal(skill.content,resource.skill.content);
  assert.equal(tool.name,'review_pr');assert.equal(tool.options.permission,'review_pr');assert.equal(tool.options.codemode,false);
  assert.deepEqual(agent.permissions.filter(r=>r.effect==='allow').map(r=>r.action),['review_pr','skill']);
  assert.equal(command.name,'review-pr');
  await assert.rejects(()=>command.execute({prompt:{text:'not a URL'},sessionID:'test'}));
  assert.equal(calls.length,0);
  await assert.rejects(()=>command.execute({prompt:{text:'https://github.com/a/b/pull/1',files:[{}]},sessionID:'test'}));
  let preflight;
  await reviewCommand(ctx,async(_root,_url,options)=>{preflight=options;return {metadata:{exit_code:0}};})({sessionID:'test',prompt:{text:'https://github.com/a/b/pull/1'},delivery:'queue'});
  assert.equal(preflight.preflight,true);
  assert.equal(calls[0][1].agent,'review-coordinator');
  assert.ok(calls[2][1].text.startsWith(skill.content));assert.equal(calls[2][1].delivery,'queue');
});
test('spawn is shell-free and reports nonzero exit without manufacturing success',async()=>{
  let observed;
  const fake=(exe,args,options)=>{observed={exe,args,options};const child=new EventEmitter();
    child.stdout=new PassThrough();child.stderr=new PassThrough();
    setImmediate(()=>{child.stdout.end('retained draft');child.stderr.end('test diagnostic');child.emit('close',1,null);});return child;};
  const result=await runReview(root,'https://github.com/a/b/pull/1',{spawnProcess:fake});
  assert.equal(observed.exe,'uv');assert.equal(observed.options.shell,false);
  assert.equal(result.metadata.exit_code,1);assert.match(result.content,/retained draft/);
  assert.match(result.content,/no successful review is implied/);
});
test('already cancelled requests never spawn',async()=>{
  const controller=new AbortController();controller.abort();
  await assert.rejects(()=>runReview(root,'https://github.com/a/b/pull/1',{
    signal:controller.signal,spawnProcess:()=>assert.fail('must not spawn')}),/cancelled/);
});

test('mid-flight cancellation terminates the actual subprocess group',async()=>{
  const controller=new AbortController();let child;
  const promise=runReview(root,'https://github.com/a/b/pull/1',{
    signal:controller.signal,spawnProcess:(_exe,_args,options)=>{
      child=spawn(process.execPath,['-e','setInterval(()=>{},1000)'],options);return child;}});
  const rejected=assert.rejects(promise,/Review cancelled/);
  await once(child,'spawn');controller.abort();await rejected;
  assert.ok(child.exitCode!==null || child.signalCode!==null);
});

test('default review deadline permits the second wave of personality assessments',async t=>{
  t.mock.timers.enable({apis:['setTimeout']});
  const child=new EventEmitter();child.stdout=new PassThrough();child.stderr=new PassThrough();
  const promise=runReview(root,'https://github.com/a/b/pull/1',{spawnProcess:()=>child});
  // Four 15-minute roles can be followed by the fifth role in a second wave.
  t.mock.timers.tick(25*60_000);
  child.stdout.end('finished second wave');child.stderr.end();child.emit('close',0,null);
  const result=await promise;
  assert.equal(result.metadata.exit_code,0);
  assert.match(result.content,/finished second wave/);
});


test('private scope rejection occurs before coordinator model or session changes',async()=>{
  const ctx={session:{switchAgent:()=>assert.fail('agent must not switch'),
    switchModel:()=>assert.fail('model must not switch'),prompt:()=>assert.fail('no hosted prompt')}};
  const execute=reviewCommand(ctx,async()=>({metadata:{exit_code:2},content:'private PR'}));
  await assert.rejects(()=>execute({sessionID:'test',prompt:{text:'https://github.com/a/b/pull/1'}}),
    /visibility was not confirmed/);
});


test('visibility preflight neither creates evidence directories nor invokes a review',async()=>{
  const data=path.join(temporaryRuns,'preflight-must-not-create');
  const before=process.env.REVIEW_RUNS_DIR;process.env.REVIEW_RUNS_DIR=data;
  try {
    let args;
    const fake=(_exe,values)=>{args=values;const child=new EventEmitter();
      child.stdout=new PassThrough();child.stderr=new PassThrough();
      setImmediate(()=>{child.stdout.end('public');child.stderr.end();child.emit('close',0,null);});return child;};
    const result=await runReview(root,'https://github.com/a/b/pull/1',{preflight:true,spawnProcess:fake});
    assert.equal(result.metadata.exit_code,0);assert.equal(args.at(-3),'check-public-pr');
    assert.equal(existsSync(data),false);
  } finally {process.env.REVIEW_RUNS_DIR=before;}
});
