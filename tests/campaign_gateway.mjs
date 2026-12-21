/** Exercise the real DumbMCP SDK path with disposable local operator approvals.
 * node tests/campaign_gateway.mjs /absolute/DumbMCP /absolute/python
 */
import assert from 'node:assert/strict';
import { spawn, execFileSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { once } from 'node:events';
import { mkdtemp, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const [dumbmcp, python] = process.argv.slice(2);
if (!dumbmcp || !python) throw new Error('Supply DumbMCP checkout and Python executable');
const temp = await mkdtemp(join(tmpdir(),'campaign-gateway-'));
const db = join(temp,'study.sqlite');
const actor = 'disposable-test';
const env = {...process.env,SISYPHUS_READER_TOKEN:randomBytes(32).toString('base64url')};
const py = (...args) => JSON.parse(execFileSync(python,['-B','campaign.py','--db',db,...args],{cwd:root}));
const node = process.execPath;
const launch = join(root,'labs_gateway.mjs');
let host;
try {
  const prep = ['prepare',root,'Test','Python','synapse.py','def','return','def','--limit','1'];
  const first = py(...prep).campaign;
  const second = py(...prep).campaign;
  const config = {dumbmcp:resolve(dumbmcp),python:resolve(python),db,campaigns:[first,second],reader:actor};
  const hostFile = join(temp,'host.json');
  const clientFile = join(temp,'client.json');
  await writeFile(hostFile,JSON.stringify(config));
  host = spawn(node,[launch,'serve',hostFile],{env,windowsHide:true,stdio:['ignore','pipe','inherit']});
  const lines = createInterface({input:host.stdout});
  const ready = await Promise.race([once(lines,'line'),once(host,'exit').then(()=>{throw new Error('Gateway exited');})]);
  const {endpoint} = JSON.parse(ready[0]);
  await writeFile(clientFile,JSON.stringify({dumbmcp:config.dumbmcp,endpoint}));
  const call = (...args) => JSON.parse(execFileSync(node,[launch,'call',clientFile,...args],{env,timeout:5000})).result;
  for (const action of ['start','checkpoint','resume','step']) {
    const before = call('inspect',first);
    const packet = call(action,first);
    assert.equal(call('inspect',first).head,before.head);
    assert.equal(packet.preview.actor,actor);
    py('apply',first,action,'--actor',actor,'--approval',packet.approval);
  }
  assert.equal(call('inspect',first).state,'complete');
  assert.equal(call('compare',first,second).left.length,1);
  const beforeStop = call('inspect',second);
  const stop = call('stop',second);
  assert.equal(call('inspect',second).head,beforeStop.head);
  assert.equal(stop.preview.actor,actor);
  py('apply',second,'stop','--actor',actor,'--approval',stop.approval);
  assert.equal(call('inspect',second).state,'stopped');
  console.log('Five transition previews left state untouched; local applies, inspect and compare passed.');
} finally {
  if (host && host.exitCode === null && host.signalCode === null) {
    const closed = once(host,'exit');
    host.kill();
    await closed;
  }
  await rm(temp,{recursive:true,force:true});
}
