/** Two fresh stdio clients share one Cortex finding through the real DumbMCP gateway.
 * node tests/thread_gateway.mjs /absolute/DumbMCP /absolute/python
 */
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { appendFile, copyFile, mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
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
  { cwd: root, env: { ...process.env, DARVIS_BRAIN: 'off' }, stdio: 'pipe',
    input: JSON.stringify({ status: 'observed', evidence: ['fixture'], ...finding }) })).handle;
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

const sources = ['thread_gateway.mjs', 'cortex_reader.py', 'cortex.py', 'synapse.py'];
const alive = pid => { try { process.kill(pid, 0); return true; } catch { return false; } };
const within = (promise, ms) => Promise.race([promise, delay(ms, 'timed out', { ref: false })]);
const bridges = new Set();
const children = new Set();

/** Start the bridge directly. The SDK client hides exit codes and kills a bridge that closes slowly. */
function launch({ home = root, host = dumbmcp, py = python, projects = 'Alpha', env = {}, flags = [] } = {}) {
  const child = spawn(process.execPath, [...flags, join(home, 'thread_gateway.mjs'), host, py, db, projects],
    { env: { ...process.env, ...env }, windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'] });
  const waiting = new Map();
  let buffer = '';
  let id = 0;
  child.stdin.on('error', () => {});
  child.stdout.on('data', data => {
    const lines = (buffer + data).split('\n');
    buffer = lines.pop();
    for (const line of lines) {
      const reply = JSON.parse(line);
      waiting.get(reply.id)?.(reply);
    }
  });
  const bridge = { child,
    exit: new Promise(done => child.once('exit', (code, signal) => { bridges.delete(bridge); done({ code, signal }); })),
    send: (method, params) => new Promise(done => {
      waiting.set(++id, done);
      child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n');
    }),
    async start() {
      const params = { protocolVersion: '2025-11-25', capabilities: {}, clientInfo: { name: 'raw', version: '1' } };
      const reply = await within(Promise.race([this.send('initialize', params), this.exit]), 10_000);
      assert.ok(reply.result, 'The bridge did not start: ' + JSON.stringify(reply));
      child.stdin.write(JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }) + '\n');
      return this;
    },
    async tool(name, args = {}) {
      const { result } = await Promise.race([this.send('tools/call', { name, arguments: args }), this.exit]);
      assert.ok(result, 'The bridge stopped during a call');
      return result;
    },
    // Shorter than the 1s backup exit, so leaving something open fails the check.
    async quit(ms = 900) {
      child.stdin.end();
      return within(this.exit, ms);
    } };
  bridges.add(bridge);
  return bridge;
}

async function status(options) {
  const bridge = await launch(options).start();
  const { structuredContent } = await bridge.tool('darvis.status');
  await bridge.quit();
  return structuredContent;
}

async function copySources(home, change = text => text) {
  await mkdir(home, { recursive: true });
  for (const name of sources) {
    const text = (await readFile(join(root, name), 'utf8')).replaceAll('\r\n', '\n');
    await writeFile(join(home, name), change(text));
  }
  return home;
}

function git(home, ...args) {
  const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => !/^GIT_/i.test(key)));
  return execFileSync('git', ['-C', home, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
    '-c', 'core.autocrlf=false', '-c', 'commit.gpgsign=false', ...args],
  { env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
}

async function repository(name, ...options) {
  const home = await copySources(join(temp, name));
  git(home, 'init', '-q', ...options);
  git(home, 'add', '-A');
  git(home, 'commit', '-qm', 'Fixture');
  return home;
}

const failures = [];
async function check(name, run) {
  try {
    await run();
    console.log('ok    ' + name);
  } catch (error) {
    failures.push(name);
    console.log('FAIL  ' + name + '\n      ' + String(error.message).split('\n').slice(0, 12).join('\n      '));
  }
}

async function sharing() {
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
  for (let i = 0; i < 50 && alive(pid); i++) await delay(100);
  assert.ok(!alive(pid), 'The bridge exits with its thread');
}

async function hiddenLinks() {
  const secret = save({ project: 'Gamma', claim: 'private', tags: ['zebracode'] });
  const shown = save({ project: 'Alpha', claim: 'walrus gauge', supersedes: [secret] });
  const outdated = save({ project: 'Alpha', claim: 'heron gauge' });
  const correction = save({ project: 'Gamma', claim: 'heron gauge private', supersedes: [outdated] });
  const bridge = await launch().start();
  const read = JSON.stringify(await bridge.tool('cortex.read', { handle: shown }));
  assert.match(read, /walrus gauge/);
  assert.ok(![secret, 'zebracode'].some(hidden => read.includes(hidden)), 'A result named a hidden finding');
  assert.deepEqual((await bridge.tool('cortex.find', { words: 'zebracode' })).structuredContent, { hits: [], more: 0 });
  assert.deepEqual((await bridge.tool('cortex.find', { words: 'heron gauge' })).structuredContent, { hits: [], more: 0 });
  const missing = await bridge.tool('cortex.read', { handle: '0'.repeat(64) });
  for (const handle of [secret, outdated, correction]) {
    assert.deepEqual(await bridge.tool('cortex.read', { handle }), missing);
  }
  await bridge.quit();
}

/** The proxy records only whether it was used and whether it saw a credential. */
async function proxied(options) {
  const seen = { connections: 0, credential: false };
  const sockets = new Set();
  const watch = data => { seen.credential ||= /authorization: *bearer/i.test(String(data)); };
  const proxy = createServer((request, response) => {
    watch('authorization: ' + (request.headers.authorization ?? ''));
    response.writeHead(502).end();
  });
  proxy.on('connection', socket => {
    seen.connections++;
    sockets.add(socket);
    socket.on('error', () => {});
  });
  proxy.on('connect', (_, socket) => {
    socket.write('HTTP/1.1 200 OK\r\n\r\n');
    socket.once('data', data => { watch(data); socket.destroy(); });
  });
  await new Promise(done => proxy.listen(0, '127.0.0.1', done));
  const url = 'http://127.0.0.1:' + proxy.address().port;
  const env = { HTTP_PROXY: url, http_proxy: url, HTTPS_PROXY: url, https_proxy: url, NO_PROXY: '', no_proxy: '',
    NODE_USE_ENV_PROXY: '', ...options.env };
  let error;
  try {
    const bridge = await launch({ ...options, env }).start();
    assert.ok(!(await bridge.tool('darvis.status')).isError);
    await bridge.quit();
  } catch (problem) {
    error = problem.message;
  } finally {
    for (const socket of sockets) socket.destroy();
    await new Promise(done => proxy.close(done));
  }
  assert.deepEqual({ ...seen, error }, { connections: 0, credential: false, error: undefined });
}

async function identity() {
  const home = await repository('identity');
  const other = await repository('other', '--initial-branch=other');
  git(other, 'commit', '-q', '--allow-empty', '-m', 'Other');
  const head = git(home, 'rev-parse', 'HEAD');
  const clean = await status({ home });
  assert.deepEqual([clean.commit, clean.modified], [head, false]);

  const inherited = await status({ home, env: { GIT_DIR: join(other, '.git'), GIT_WORK_TREE: other } });
  assert.deepEqual(inherited, clean, 'Inherited Git settings changed the reported version');

  await copySources(home, text => text.replaceAll('\n', '\r\n'));
  assert.deepEqual(await status({ home }), clean, 'Line endings changed the reported version');

  git(home, 'update-index', '--assume-unchanged', 'cortex.py');
  await appendFile(join(home, 'cortex.py'), '\n# Edited\n');
  const edited = await status({ home });
  assert.deepEqual([edited.commit, edited.modified], [head, true]);
  assert.notEqual(edited.snapshot, clean.snapshot);

  for (const name of sources) {
    await copySources(home);
    await appendFile(join(home, name), name.endsWith('.py') ? '\n# Edited\n' : '\n// Edited\n');
    assert.equal((await status({ home })).modified, true, 'An edit went unnoticed: ' + name);
  }
}

async function unknownIdentity() {
  const outer = await repository('outer');
  await writeFile(join(outer, '.gitignore'), 'vendor/\n');
  const tracked = await copySources(join(outer, 'nested'));
  git(outer, 'add', '-A');
  git(outer, 'commit', '-qm', 'Nested');
  const untracked = join(temp, 'untracked');
  await mkdir(untracked);
  git(untracked, 'init', '-q');
  git(untracked, 'commit', '-q', '--allow-empty', '-m', 'Empty');
  await copySources(untracked);
  const partial = await repository('partial');
  git(partial, 'rm', '-q', '--cached', 'synapse.py');
  git(partial, 'commit', '-qm', 'Partial');
  // Without the check for every file, this edit is found before the missing file is.
  await appendFile(join(partial, 'thread_gateway.mjs'), '\n// Edited\n');
  for (const home of [await copySources(join(outer, 'vendor')), tracked, untracked, partial]) {
    const { commit, modified } = await status({ home });
    assert.deepEqual([commit, modified], [null, null], home);
  }
}

async function sha256Identity() {
  const home = await repository('sha256', '--object-format=sha256');
  const { commit, modified } = await status({ home });
  assert.deepEqual([commit, modified], [git(home, 'rev-parse', 'HEAD'), false]);
  assert.equal(commit.length, 64);
}

async function projectNames() {
  assert.deepEqual((await status({ projects: 'p'.repeat(100) })).projects, ['p'.repeat(100)]);
  const { code } = await within(launch({ projects: 'Alpha,' + 'p'.repeat(101) }).exit, 5000);
  assert.ok(code > 0, 'A name over 100 characters was accepted');
}

async function hungPython() {
  const marker = join(temp, 'python.pid');
  const home = await copySources(join(temp, 'hung'));
  await appendFile(join(home, 'cortex_reader.py'), `
def respond(request):
    import os, time
    with open(${JSON.stringify(marker)}, "w") as file:
        file.write(str(os.getpid()))
    time.sleep(30)
`);
  const started = async () => {
    for (let i = 0; i < 100 && !(existsSync(marker) && readFileSync(marker, 'utf8')); i++) await delay(20);
    const pid = Number(readFileSync(marker, 'utf8'));
    children.add(pid);
    await rm(marker);
    return pid;
  };
  const stopped = async pid => {
    for (let i = 0; i < 20 && alive(pid); i++) await delay(50);
    return !alive(pid);
  };
  const bridge = await launch({ home }).start();
  const reply = await within(bridge.tool('cortex.find', { words: 'lantern' }), 5000);
  assert.ok(reply.isError, 'A hung read must return an error');
  assert.match(JSON.stringify(reply), /provider_timeout/, 'The gateway limit must be the one that stops a hung read');
  assert.ok(await stopped(await started()), 'Python outlived its call');

  bridge.tool('cortex.find', { words: 'lantern' }).catch(() => {}); // Quitting ends this call.
  const pid = await started();
  assert.deepEqual(await bridge.quit(), { code: 0, signal: null }, 'Quitting during a call');
  assert.ok(await stopped(pid), 'Python outlived the bridge');
}

/** A fake DumbMCP that never replies. It loads the real SDK without linking to the real folder. */
async function stuckStartup() {
  const host = join(temp, 'stuck');
  for (const name of ['client/index.js', 'client/streamableHttp.js', 'server/index.js', 'server/stdio.js', 'types.js']) {
    const file = join(host, 'node_modules', '@modelcontextprotocol', 'sdk', name);
    await mkdir(dirname(file), { recursive: true });
    await writeFile(file, `module.exports = require(${JSON.stringify(req.resolve('@modelcontextprotocol/sdk/' + name))});`);
  }
  await writeFile(join(host, 'package.json'), '{}');
  await mkdir(join(host, 'src'));
  await writeFile(join(host, 'src', 'gateway.mjs'), `import { createServer } from 'node:http';
export function createGateway() {
  const server = createServer(() => {});
  return {
    listen: () => new Promise(done => server.listen(0, '127.0.0.1',
      () => done('http://127.0.0.1:' + server.address().port))),
    close: async () => {},
  };
}
`);
  for (const quit of [false, true]) {
    const bridge = launch({ host });
    if (quit) bridge.child.stdin.end();
    const { code } = await within(bridge.exit, 8000);
    assert.ok(code > 0, quit ? 'A stuck bridge outlived its client' : 'A stuck bridge kept running');
  }
}

async function longThread() {
  const bridge = await launch().start();
  await delay(5500); // Longer than the startup limit.
  assert.ok(!(await bridge.tool('cortex.find', { words: 'lantern' })).isError);
  assert.deepEqual(await bridge.quit(), { code: 0, signal: null });
}

async function exitsAfterFailure() {
  const codes = [];
  for (let i = 0; i < 10; i++) {
    const bridge = await launch({ py: join(temp, 'missing-python.exe') }).start();
    assert.ok((await bridge.tool('cortex.find', { words: 'lantern' })).isError);
    codes.push((await bridge.quit()).code);
  }
  assert.deepEqual(codes, Array(10).fill(0));
}

async function closedOutput() {
  const codes = [];
  for (let i = 0; i < 5; i++) {
    const bridge = await launch().start();
    bridge.child.stdout.destroy();
    bridge.send('tools/list', {});
    codes.push((await within(bridge.exit, 5000)).code);
  }
  assert.deepEqual(codes, Array(5).fill(0));
}

try {
  await check('two fresh clients share a finding', sharing);
  await check('hidden findings leave no links or tags', hiddenLinks);
  await check('NODE_USE_ENV_PROXY cannot reach the bridge credential', () => proxied({ env: { NODE_USE_ENV_PROXY: '1' } }));
  await check('--use-env-proxy cannot reach the bridge credential', () => proxied({ flags: ['--use-env-proxy'] }));
  await check('the version identifies the loaded code', identity);
  await check('code outside a commit has no known version', unknownIdentity);
  await check('SHA-256 repositories are identified', sha256Identity);
  await check('project names are limited', projectNames);
  await check('a hung Python process stops', hungPython);
  await check('a stuck startup stops', stuckStartup);
  await check('a thread outlasts the startup limit and exits cleanly', longThread);
  await check('ten exits after a failed read are clean', exitsAfterFailure);
  await check('the bridge exits cleanly when its output closes', closedOutput);
  if (failures.length) process.exitCode = 1;
  console.log(failures.length ? failures.length + ' checks failed' : 'All checks passed');
} finally {
  for (const thread of [...open]) await thread.close();
  for (const bridge of [...bridges]) {
    bridge.child.kill();
    await within(bridge.exit, 2000);
  }
  for (const pid of children) if (alive(pid)) process.kill(pid);
  await rm(temp, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
}
