/** Opt-in Sisyphus publication on the committed DumbMCP HTTP gateway. */
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { isAbsolute, join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { catalogReader, evidenceProviders, sisyphusProvider } from './sisyphus_provider.mjs';
import { eidosProvider } from './eidos_provider.mjs';

const [mode, configPath, ...rest] = process.argv.slice(2);
if (!['serve','call'].includes(mode) || !configPath) throw new Error('Expected serve or call, then a host or client config');
const config = JSON.parse((await readFile(configPath, 'utf8')).replace(/^\uFEFF/, ''));
if (!isAbsolute(config.dumbmcp)) throw new Error('Expected an absolute DumbMCP checkout path');
const token = process.env.SISYPHUS_READER_TOKEN;
if (!token) throw new Error('Set SISYPHUS_READER_TOKEN in this process');
if (mode === 'serve') {
  const { createGateway } = await import(pathToFileURL(join(config.dumbmcp,'src','gateway.mjs')));
  const providers = [sisyphusProvider(config), ...evidenceProviders(config)];
  if (config.views) {
    const eidos = eidosProvider(config.views);
    eidos.tools.push(catalogReader(config));
    providers.push(eidos);
  }
  const gateway = createGateway({providers, clients:[{ id:config.reader, token, projects:providers.map(p=>p.project) }]});
  const endpoint = await gateway.listen(config.port ?? 0);
  console.log(JSON.stringify({endpoint:endpoint+'/mcp'}));
  for (const event of ['SIGTERM','SIGINT']) process.once(event, () => { void gateway.close(); });
} else {
  const req = createRequire(join(config.dumbmcp, 'package.json'));
  const { Client } = req('@modelcontextprotocol/sdk/client/index.js');
  const { StreamableHTTPClientTransport } = req('@modelcontextprotocol/sdk/client/streamableHttp.js');
  const endpoint = new URL(config.endpoint);
  if (endpoint.protocol !== 'http:' || endpoint.hostname !== '127.0.0.1' || endpoint.pathname !== '/mcp'
      || endpoint.username || endpoint.password || endpoint.search || endpoint.hash) throw new Error('Expected loopback /mcp');
  const client = new Client({name:'Labs campaign reader',version:'1.0'});
  try {
    await client.connect(new StreamableHTTPClientTransport(endpoint,{requestInit:{headers:{authorization:'Bearer '+token},redirect:'error'}}));
    const tools = (await client.listTools()).tools.map(t=>t.name);
    const [action,campaign,other] = rest;
    const name = {view:'eidos.view',catalog:'eidos.catalog',finding:'cortex.finding',
      evidence:'synapse.evidence'}[action] ?? 'sisyphus.campaign';
    let args = {action,campaign,...(other && {other})};
    if (action === 'view') args = {name:campaign};
    if (action === 'catalog') args = {catalog:campaign,offset:Number(other ?? 0)};
    if (action === 'finding' || action === 'evidence') args = {handle:campaign};
    const reply = await client.callTool({name,arguments:args});
    if (reply.isError) throw new Error('Gateway rejected the requested action');
    console.log(JSON.stringify({tools,result:reply.structuredContent}));
  } finally { await client.close(); }
}
