import { execFile } from 'node:child_process';
import { isAbsolute } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const run = promisify(execFile);
const entry = fileURLToPath(new URL('./campaign.py', import.meta.url));
const transitions = ['start', 'step', 'checkpoint', 'resume', 'stop'];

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
      const args = ['-I', '-B'];
      // The entry imports its sibling Labs modules, so use the trusted checkout
      // explicitly under Python isolated mode; caller input stays in argv.
      args.push('-c', 'import runpy,sys; from pathlib import Path; p=sys.argv.pop(1); sys.path.insert(0,str(Path(p).parent)); runpy.run_path(p,run_name="__main__")',
        entry, '--db', db);
      if (action === 'compare') args.push('compare', campaign, other);
      else if (action === 'inspect') args.push('inspect', campaign);
      else if (transitions.includes(action)) args.push('preview', campaign, action, '--actor', actor);
      else throw new Error('Unknown campaign action');
      const { stdout } = await run(python, args, { windowsHide:true, signal, timeout:2000, maxBuffer:32768 });
      return JSON.parse(stdout);
    },
  }] };
}
