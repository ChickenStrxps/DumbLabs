# DARVIS tools in an agent thread

`thread_gateway.mjs` connects one MCP client to three read-only tools through the real DumbMCP gateway:

| Tool | Result |
| --- | --- |
| `cortex.find` | Up to five current findings from granted projects: handle, project, status and a lead of up to 120 characters |
| `cortex.read` | One finding from a granted project, with the handle that replaced it, if any |
| `darvis.status` | The tool snapshot, its commit, whether those files have local changes, and the granted projects |

The client starts the bridge over stdio and owns its lifetime. The gateway listens on a random loopback port inside that process. Its credential exists only in memory. There is no background service, stored token or shared port.

```sh
node thread_gateway.mjs /absolute/DumbMCP /absolute/python /absolute/cortex.sqlite DumbLabs,DumbMCP
```

Use an absolute path to `thread_gateway.mjs` when registering it with a client. A client that loads MCP servers at startup adds the tools to new sessions.

- **Fixed snapshot.** The bridge reads its own source and the Python sources once, at startup. Changing the checkout affects new threads only. `darvis.status` returns the SHA-256 of that snapshot. It does not cover DumbMCP, Node.js, Python or the Cortex data.
- **Scope.** A finding outside the granted projects looks exactly like one that does not exist. The tools cannot choose a path, database or project. This limits the tools only. An agent with shell access can still open the database file.
- **No writes.** Cortex opens read-only, and a search with no results is not recorded. Save findings with `cortex.py`.

## Reproduce

From a DumbLabs checkout, with DumbMCP's packages installed:

```sh
node tests/thread_gateway.mjs /absolute/DumbMCP /absolute/python
```

Two separate bridge processes start before a finding is saved. One finds it and the other reads its handle. The test also covers corrections, narrower grants, refused arguments and tools, an unchanged database, a checkout changed during a session, and process exit.
