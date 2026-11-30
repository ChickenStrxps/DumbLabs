/** Connect one agent thread to read-only DARVIS tools through the DumbMCP gateway.
 * node thread_gateway.mjs DUMBMCP PYTHON CORTEX_DB PROJECT[,PROJECT...]
 *
 * The thread starts this stdio server and owns its lifetime. The gateway runs in
 * this process on a random loopback port. Its credential exists only in memory.
 * Python sources are read once, so a checkout change cannot alter a running thread.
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

// Dependencies come first because each module is loaded in this order.
const modules = ['synapse', 'cortex', 'cortex_reader']
  .map(name => [name, readFileSync(join(root, name + '.py'), 'utf8')]);
const files = ['thread_gateway.mjs', ...modules.map(([name]) => name + '.py')];
const self = readFileSync(join(root, files[0]), 'utf8');
const loader = `
import json, sys, types
job = json.loads(sys.stdin.buffer.read())
for name, source in job["modules"]:
    module = sys.modules[name] = types.ModuleType(name)
    exec(compile(source, name + ".py", "exec"), module.__dict__)
print(json.dumps(sys.modules["cortex_reader"].respond(job["request"])))
`;

function git(...args) {
  return execFileSync('git', ['--no-optional-locks', '-C', root, ...args],
    { encoding: 'utf8', timeout: 5000, windowsHide: true, stdio: ['ignore', 'pipe', 'ignore'] }).trim();
}

function version() {
  const snapshot = createHash('sha256').update(JSON.stringify([self, modules])).digest('hex');
  let commit = null;
  let modified = null;
  try {
    commit = git('rev-parse', 'HEAD');
    modified = git('status', '--porcelain', '--', ...files) !== '';
  } catch { /* A copy outside Git has no known commit. */ }
  return { contract: 'darvis.thread/v1', snapshot, commit, modified, projects, installed_runtime: null };
}

function reader(action, value, signal) {
  return new Promise((done, fail) => {
    const child = execFile(python, ['-I', '-B', '-c', loader],
      { windowsHide: true, signal, timeout: 2000, maxBuffer: 32768 },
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
    { name: 'read', description: 'Read one finding by handle. If replaced_by is set, read that handle instead.',
      inputSchema: text('handle', { pattern: '^[a-f0-9]{64}$' }),
      run: ({ handle }, { signal }) => reader('read', handle, signal) },
  ] },
  { project: 'darvis', tools: [
    { name: 'status', description: 'Show which DARVIS tool snapshot this thread uses and its granted projects.',
      inputSchema: { type: 'object', properties: {}, additionalProperties: false },
      run: () => selected },
  ] },
];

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
  await client.close();
  await gateway.close();
  process.exit();
}
process.stdin.once('end', close);
process.stdin.once('close', close);
for (const event of ['SIGTERM', 'SIGINT']) process.once(event, close);
await server.connect(new StdioServerTransport());
