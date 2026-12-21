import { execFile } from 'node:child_process';
import { isAbsolute } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const run = promisify(execFile);
const entry = fileURLToPath(new URL('./campaign.py', import.meta.url));
const transitions = ['start', 'step', 'checkpoint', 'resume', 'stop'];

async function read(python, db, params, signal) {
  const bootstrap = 'import runpy,sys; from pathlib import Path; p=sys.argv.pop(1); sys.path.insert(0,str(Path(p).parent)); runpy.run_path(p,run_name="__main__")';
  const args = ['-I', '-B', '-c', bootstrap, entry, '--db', db, ...params];
  const { stdout } = await run(python, args, { windowsHide:true, signal, timeout:2000, maxBuffer:32768 });
  return JSON.parse(stdout);
}

export function catalogReader({python, db, views}) {
  const published = new Set(Object.values(views).map(view=>view.catalog));
  return {name:'catalog', description:'Read eight records from an explicitly published Kosmos catalog.',
    inputSchema:{type:'object',properties:{catalog:{type:'string',enum:[...published]},
      offset:{type:'integer',minimum:0,maximum:2147483647}},required:['catalog'],additionalProperties:false},
    run({catalog,offset=0}, {signal}) {
      if (!published.has(catalog)) throw new Error('Unpublished catalog');
      return read(python,db,['catalog-page',catalog,String(offset)],signal);
    }};
}

export function evidenceProviders({python, db, findings=[], evidence={}}) {
  const digest = /^[a-f0-9]{64}$/;
  if (!Array.isArray(findings) || findings.some(id=>!digest.test(id))
      || Object.entries(evidence).some(([id,tree])=>!digest.test(id) || !/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(tree))) {
    throw new Error('Expected immutable publication handles and Git trees');
  }
  const providers = [];
  function register(project, name, ids, description, args) {
    if (!ids.length) return;
    const grants = new Set(ids);
    providers.push({project,tools:[{name,description,
      inputSchema:{type:'object',properties:{handle:{type:'string',enum:ids}},required:['handle'],additionalProperties:false},
      run({handle},{signal}) {
        if (!grants.has(handle)) throw new Error('Resource is unpublished');
        return read(python,db,args(handle),signal);
      }}]});
  }
  register('cortex','finding',findings,'Read a published finding and its correction status.',id=>['finding',id]);
  register('synapse','evidence',Object.keys(evidence),'Check published line evidence at its pinned Git tree.',
    id=>['source-evidence',id,evidence[id]]);
  return providers;
}

// One provider per publication. The embedding host grants its readers the same
// set of campaign IDs. Distinct scopes require separate hosts or publications.
export function sisyphusProvider({ python, db, campaigns }) {
  if (!isAbsolute(python) || !isAbsolute(db) || !Array.isArray(campaigns)
      || !campaigns.length || campaigns.length > 64
      || campaigns.some(id => typeof id !== 'string' || !/^[0-9a-f]{64}$/.test(id))) {
    throw new Error('Expected absolute host paths and 1–64 published campaign IDs');
  }
  const published = new Set(campaigns);
  const id = { type: 'string', enum: [...published] };
  const action = { type: 'string', enum: ['inspect', 'compare', ...transitions] };
  return { project: 'sisyphus', tools: [{
    name: 'campaign',
    description: 'Inspect or compare published Labs campaigns. For a transition, return the exact host approval preview.',
    inputSchema: { type:'object', properties:{ campaign:id, action, other:id },
      required:['campaign','action'], additionalProperties:false },
    async run({ campaign, action, other }, { actor, signal }) {
      if (!published.has(campaign) || (action === 'compare') !== (other !== undefined)
          || (other !== undefined && !published.has(other))) throw new Error('Invalid publication');
      const args = [];
      if (action === 'compare') args.push('compare', campaign, other);
      else if (action === 'inspect') args.push('inspect', campaign);
      else if (transitions.includes(action)) args.push('preview', campaign, action, '--actor', actor);
      else throw new Error('Unknown campaign action');
      return read(python, db, args, signal);
    },
  }] };
}
