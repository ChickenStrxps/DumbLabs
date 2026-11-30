// Register with DumbMCP createGateway({ providers: [eidosProvider(views)], clients }).
// The host chooses published views. Callers have no database or path access.
export function eidosProvider(views) {
  const registry = new Map();
  for (const [name, view] of Object.entries(views)) {
    if (!/^[a-z][a-z0-9_-]{0,63}$/.test(name) || view.contract !== 'eidos/v1'
        || !/^[a-f0-9]{64}$/.test(view.catalog)
        || !['table', 'text', 'disclosure'].includes(view.component)) {
      throw new TypeError('Invalid Eidos publication');
    }
    registry.set(name, { contract: view.contract, catalog: view.catalog, component: view.component });
  }
  if (!registry.size) throw new TypeError('Publish at least one view');
  return { project: 'eidos', tools: [{
    name: 'view',
    description: 'Read a published Eidos interface specification by name.',
    inputSchema: { type: 'object', properties: { name: { type: 'string', enum: [...registry.keys()] } },
      required: ['name'], additionalProperties: false },
    run({ name }) {
      if (!registry.has(name)) throw new Error('Unknown view');
      return { ...registry.get(name) };
    },
  }] };
}
