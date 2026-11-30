# DARVIS tools in an agent thread

`thread_gateway.mjs` connects one MCP client to three read-only tools through the real DumbMCP gateway:

| Tool | Result |
| --- | --- |
| `cortex.find` | Up to five current findings from granted projects: handle, project, status and a lead of up to 120 characters |
| `cortex.read` | One full finding from a granted project, with the handle that replaced it, if any |
| `darvis.status` | The tool snapshot, its commit, whether the loaded code differs from that commit, and the granted projects |

The client starts the bridge over stdio and owns its lifetime. The gateway listens on a random loopback port inside that process. Its credential exists only in memory, and loopback requests never use a proxy. There is no background service, stored token or shared port. At startup, the bridge makes up to three Git calls, each limited to 5 seconds. It then has 5 seconds to connect, or it stops with exit code 1. The gateway stops a read after 2.5 seconds. When the client quits, the bridge also stops any read still running.

```sh
node thread_gateway.mjs /absolute/DumbMCP /absolute/python /absolute/cortex.sqlite DumbLabs,DumbMCP
```

Project names are case-sensitive and can have up to 100 characters. Use an absolute path to `thread_gateway.mjs` when registering it with a client. A client that loads MCP servers at startup adds the tools to new sessions.

- **Fixed snapshot.** The bridge reads its own source and the Python sources once, at startup. Changing the checkout affects new threads only. `darvis.status` returns the SHA-256 of that snapshot, which is the same with Windows or Unix line endings. It does not cover DumbMCP, Node.js, Python or the Cortex data.
- **Version.** The bridge compares the code it loaded with the files in the commit, so ignored or hidden edits count as changes. Inherited `GIT_*` variables have no effect. `commit` and `modified` are null unless the bridge is at the root of a repository whose commit contains all four files.
- **Scope.** The tools never return a finding from outside the granted projects. Reading one gives the same error as an unknown handle. Corrections can link findings and copy tags between projects, so the reader also removes hidden handles from `supersedes` and every tag a hidden earlier version has. That includes a tag the visible finding's author also chose. If a hidden correction replaces a finding, that finding is hidden too, because it would otherwise look current. The text of `claim`, `next` and `evidence` is not filtered, so it can still name another finding. **A grant does not keep hidden details secret.** A handle is a hash of the whole stored record. If something was removed, a client that correctly guesses it can confirm the guess by hashing the full record. The tools cannot choose a path, database or project. This limits the tools only. An agent with shell access can still open the database file.
- **No writes.** Cortex opens read-only, and a search with no results is not recorded. Even a read-only connection can create files beside a database in WAL mode, so the reader refuses one. Save findings with `cortex.py`.
- **Integrity.** `cortex.read` checks the stored record against its handle before it removes hidden links and tags. If anything was removed, the returned copy does not hash to that handle. The same happens if the stored record has an empty `tags` or `supersedes` list, because the copy leaves it out. A mismatch alone does not prove that something was hidden.
- **Size.** A finding saved with `cortex.py` is at most 8 KiB. A larger record written to the database another way can still be returned, up to the reader's 32 KiB output limit.

## Reproduce

From a DumbLabs checkout, with DumbMCP's packages installed:

```sh
node tests/thread_gateway.mjs /absolute/DumbMCP /absolute/python
```

Two separate bridge processes start before a finding is saved. One finds it and the other reads its handle. The test also covers:

- corrections, narrower grants, and links and tags from hidden findings
- refused arguments and tools, and an unchanged database
- both ways to turn on Node.js proxy support
- a checkout changed during a session, hidden edits, ignored copies, inherited Git settings, line endings and SHA-256 repositories
- a hung read, quitting during a read, a stuck startup, a thread that outlasts the startup limit, and ten exits after a failed read

DumbMCP is private, so CI does not run this test. Run it locally before committing a change to the bridge, the reader, Cortex or Synapse. `tests/test_cortex_reader.py` runs in CI.

## What has been tested

Two new T3 threads, both using the same kind of client, used an earlier version of this bridge through a temporary local entry. One found a finding and the other read it. That entry has been removed, and the current version has only passed the local test. Other clients, permanent registration, restarts, memory use and startup cost across sessions are untested. The process tests have only run on Windows.
