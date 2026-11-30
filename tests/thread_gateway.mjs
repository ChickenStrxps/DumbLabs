/** Two fresh stdio clients share one Cortex finding through the real DumbMCP gateway.
 * node tests/thread_gateway.mjs /absolute/DumbMCP /absolute/python
 */
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { appendFile, copyFile, mkdtemp, readFile, rm } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const [dumbmcp, python] = process.argv.slice(2).map(p => resolve(p));
if (!dumbmcp || !python) throw new Error('Supply DumbMCP checkout and Python executable');
const req = createRequire(join(dumbmcp, 'package.json'));
const { Client } = req('@modelcontextprotocol/sdk/client/index.js');
const { StdioClientTransport } = req('@modelcontextprotocol/sdk/client/stdio.js');

const temp = await mkdtemp(join(tmpdir(), 'thread-gateway-'));
const db = join(temp, 'cortex.sqlite');
const open = new Set();
const save = finding => JSON.parse(execFileSync(python, ['-B', 'cortex.py', '--db', db, 'save'],
  { cwd: root, input: JSON.stringify({ status: 'observed', evidence: ['fixture'], ...finding }) })).handle;
const content = async () => createHash('sha256').update(await readFile(db)).digest('hex');

async function connect(home = root, projects = 'Alpha,Beta') {
  const client = new Client({ name: 'fresh thread', version: '1' });
  const transport = new StdioClientTransport({ command: process.execPath, stderr: 'pipe',
    args: [join(home, 'thread_gateway.mjs'), dumbmcp, python, db, projects] });
  await client.connect(transport);
  const thread = { pid: transport.pid,
    tools: async () => (await client.listTools()).tools,
    raw: (name, args = {}) => client.callTool({ name, arguments: args }),
    async call(name, args) {
      const reply = await this.raw(name, args);
      assert.ok(!reply.isError, JSON.stringify(reply.content));
      return reply.structuredContent;
    },
    async close() { open.delete(thread); await client.close(); } };
  open.add(thread);
  return thread;
}

try {
  const old = save({ project: 'Alpha', claim: 'lantern valve opens at nine', tags: ['lantern'] });
  const secret = save({ project: 'Gamma', claim: 'lantern valve private note' });
  const one = await connect();
  const two = await connect();

  const tools = await one.tools();
  assert.deepEqual(tools.map(t => t.name).sort(), ['cortex.find', 'cortex.read', 'darvis.status']);
  assert.ok(tools.every(t => t.annotations.readOnlyHint));

  // Saved after both threads started: the first finds it and the second reads that handle.
  const fresh = save({ project: 'Alpha', claim: 'lantern valve opens at ten. ' + 'detail '.repeat(60),
    supersedes: [old] });
  const before = await content();
  const { hits } = await one.call('cortex.find', { words: 'lantern valve' });
  assert.deepEqual(hits.map(h => h.handle), [fresh]);
  assert.ok(JSON.stringify(hits).length < 400, 'A hit is a compact reference');
  const shared = await two.call('cortex.read', { handle: fresh });
  assert.match(shared.claim, /opens at ten/);
  assert.equal(shared.replaced_by, null);
  assert.equal((await two.call('cortex.read', { handle: old })).replaced_by, fresh);

  // An unpublished record looks exactly like a missing one.
  const hidden = await two.raw('cortex.read', { handle: secret });
  const missing = await two.raw('cortex.read', { handle: '0'.repeat(64) });
  assert.ok(hidden.isError && missing.isError);
  assert.deepEqual(hidden, missing);
  const narrow = await connect(root, 'Beta');
  assert.deepEqual((await narrow.call('cortex.find', { words: 'lantern valve' })).hits, []);
  assert.deepEqual(await narrow.raw('cortex.read', { handle: fresh }), missing);
  await assert.rejects(one.raw('cortex.read', { handle: fresh, db: 'other' }));
  await assert.rejects(one.raw('cortex.save', {}));
  assert.equal(await content(), before, 'Reads, misses and refusals leave Cortex unchanged');

  // A changed checkout affects new threads only.
  const copy = await mkdtemp(join(temp, 'checkout-'));
  for (const name of ['thread_gateway.mjs', 'cortex_reader.py', 'cortex.py', 'synapse.py']) {
    await copyFile(join(root, name), join(copy, name));
  }
  const running = await connect(copy);
  const version = await running.call('darvis.status');
  assert.equal(version.snapshot, (await one.call('darvis.status')).snapshot);
  assert.equal(version.commit, null, 'A copy outside Git has no known commit');
  await appendFile(join(copy, 'cortex.py'), '\nraise RuntimeError("swapped")\n');
  assert.deepEqual((await running.call('cortex.find', { words: 'lantern valve' })).hits, hits);
  assert.deepEqual(await running.call('darvis.status'), version);
  const later = await connect(copy);
  assert.notEqual((await later.call('darvis.status')).snapshot, version.snapshot);
  assert.ok((await later.raw('cortex.find', { words: 'lantern valve' })).isError);

  const live = await one.call('darvis.status');
  assert.equal(live.commit, execFileSync('git', ['-C', root, 'rev-parse', 'HEAD']).toString().trim());
  assert.equal(live.installed_runtime, null);

  const pid = one.pid;
  await one.close();
  for (let i = 0; i < 50; i++) {
    try { process.kill(pid, 0); } catch { break; }
    await delay(100);
  }
  assert.throws(() => process.kill(pid, 0), 'The bridge exits with its thread');
  console.log('Two fresh stdio clients shared a finding. Scope, snapshot and exit checks passed.');
} finally {
  for (const thread of [...open]) await thread.close();
  await rm(temp, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
}
