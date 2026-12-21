/** Connect one agent thread to read-only DARVIS tools through the DumbMCP gateway.
 * node thread_gateway.mjs DUMBMCP PYTHON CORTEX_DB PROJECT[,PROJECT...]
 *
 * The thread starts this stdio server and owns its lifetime. The gateway runs in
 * this process on a random loopback port. Its credential exists only in memory.
 * Sources are read once, so a checkout change cannot alter a running thread.
 */
import { execFile, execFileSync } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { isAbsolute, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = fileURLToPath(new URL('./', import.meta.url));
const [dumbmcp, python, db, grant] = process.argv.slice(2);
const projects = (grant ?? '').split(',').filter(Boolean);
if (![dumbmcp, python, db].every(p => p && isAbsolute(p)) || !projects.length) {
  throw new Error('Expected absolute DumbMCP, Python and Cortex paths, then granted projects');
}
if (projects.some(p => p.length > 100)) throw new Error('A project name can have up to 100 characters');
// Node can send loopback requests, and the credential in them, through a proxy.
process.env.NO_PROXY = process.env.no_proxy = '127.0.0.1';

// Python modules are in dependency order. One line ending gives the same code the same snapshot everywhere.
const sources = ['thread_gateway.mjs', 'synapse.py', 'cortex.py', 'cortex_reader.py']
  .map(name => [name, readFileSync(join(root, name), 'utf8').replaceAll('\r\n', '\n')]);
const modules = sources.slice(1).map(([name, source]) => [name.slice(0, -3), source]);
const loader = `
import json, sys, types
job = json.loads(sys.stdin.buffer.read())
for name, source in job["modules"]:
    module = sys.modules[name] = types.ModuleType(name)
    exec(compile(source, name + ".py", "exec"), module.__dict__)
print(json.dumps(sys.modules["cortex_reader"].respond(job["request"])))
`;

function git(...args) {
  // Inherited settings such as GIT_DIR can point Git at another repository.
  const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => !/^GIT_/i.test(key)));
  return execFileSync('git', ['--no-optional-locks', '--no-replace-objects', '--literal-pathspecs', '-C', root, ...args],
    { env, encoding: 'utf8', timeout: 5000, windowsHide: true, stdio: ['ignore', 'pipe', 'ignore'] });
}

/** Compare the loaded code with the commit. Git's own status can ignore edits and whole folders. */
function origin() {
  const unknown = { commit: null, modified: null };
  try {
    if (git('rev-parse', '--show-prefix').trim()) return unknown;
    const commit = git('rev-parse', '--verify', 'HEAD').trim();
    const committed = new Map(git('ls-tree', '-z', commit, '--', ...sources.map(([name]) => name))
      .split('\0').filter(Boolean).map(entry => {
        const [details, name] = entry.split('\t');
        return [name, details.split(' ')[2]];
      }));
    if (!sources.every(([name]) => committed.has(name))) return unknown;
    return { commit, modified: sources.some(([name, source]) => {
      const id = committed.get(name);
      return id !== createHash(id.length === 64 ? 'sha256' : 'sha1')
        .update(`blob ${Buffer.byteLength(source)}\0${source}`).digest('hex');
    }) };
  } catch {
    return unknown; // Git is missing, or this copy is not in a repository with a commit.
  }
}

function version() {
  const snapshot = createHash('sha256').update(JSON.stringify(sources)).digest('hex');
  return { contract: 'darvis.thread/v1', snapshot, ...origin(), projects, installed_runtime: null };
}

function reader(action, value, signal) {
  return new Promise((done, fail) => {
    const child = execFile(python, ['-I', '-B', '-c', loader],
      // The gateway aborts this signal when a call is too slow or the bridge closes.
      { windowsHide: true, signal, maxBuffer: 32768 },
      (error, stdout) => {
        if (error) return fail(error);
        try { done(JSON.parse(stdout)); } catch (invalid) { fail(invalid); }
      });
    child.stdin.on('error', () => {}); // The exit callback reports a child that stopped early.
    child.stdin.end(JSON.stringify({ modules, request: { db, projects, action, value } }));
  });
}

const selected = version();
const text = (field, rule) => ({ type: 'object', properties: { [field]: { type: 'string', ...rule } },
  required: [field], additionalProperties: false });
const providers = [
  { project: 'cortex', tools: [
    { name: 'find', description: 'Search saved findings from the granted projects. Returns handles and short leads.',
      inputSchema: text('words', { minLength: 1, maxLength: 200 }),
      run: ({ words }, { signal }) => reader('find', words, signal) },
    { name: 'read', description: 'Read one full finding by handle. If replaced_by is set, read that handle instead.',
      inputSchema: text('handle', { pattern: '^[a-f0-9]{64}$' }),
      run: ({ handle }, { signal }) => reader('read', handle, signal) },
  ] },
  { project: 'darvis', tools: [
    { name: 'status', description: 'Show which DARVIS tool snapshot this thread uses and its granted projects.',
      inputSchema: { type: 'object', properties: {}, additionalProperties: false },
      run: () => selected },
  ] },
];

// Nothing notices that the client quit until startup finishes, so a stuck startup must stop itself.
const deadline = setTimeout(() => {
  console.error('The bridge did not start within 5 seconds');
  process.exit(1);
}, 5000);
const req = createRequire(join(dumbmcp, 'package.json'));
const { Client } = req('@modelcontextprotocol/sdk/client/index.js');
const { StreamableHTTPClientTransport } = req('@modelcontextprotocol/sdk/client/streamableHttp.js');
const { Server } = req('@modelcontextprotocol/sdk/server/index.js');
const { StdioServerTransport } = req('@modelcontextprotocol/sdk/server/stdio.js');
const { CallToolRequestSchema, ListToolsRequestSchema } = req('@modelcontextprotocol/sdk/types.js');
const { createGateway } = await import(pathToFileURL(join(dumbmcp, 'src', 'gateway.mjs')));

const token = randomBytes(32).toString('base64url');
const gateway = createGateway({ providers,
  clients: [{ id: 'thread', token, projects: providers.map(p => p.project) }] });
const endpoint = new URL(await gateway.listen(0) + '/mcp');
const client = new Client({ name: 'darvis-thread', version: '1' });
await client.connect(new StreamableHTTPClientTransport(endpoint,
  { requestInit: { headers: { authorization: 'Bearer ' + token }, redirect: 'error' } }));

const server = new Server({ name: 'darvis', version: '1' }, { capabilities: { tools: {} } });
server.setRequestHandler(ListToolsRequestSchema, () => client.listTools());
server.setRequestHandler(CallToolRequestSchema, ({ params }, { signal }) =>
  client.callTool({ name: params.name, arguments: params.arguments }, undefined, { signal }));

let closing = false;
async function close() {
  if (closing) return;
  closing = true;
  // Node can crash on Windows if process.exit() runs while handles are closing. Use it only as a backup.
  setTimeout(() => process.exit(), 1000).unref();
  await Promise.allSettled([server.close(), client.close(), gateway.close()]);
}
process.stdin.once('end', close);
process.stdin.once('close', close);
process.stdout.on('error', close); // The client can stop reading without closing its end of stdin.
for (const event of ['SIGTERM', 'SIGINT']) process.once(event, close);
await server.connect(new StdioServerTransport());
clearTimeout(deadline);
