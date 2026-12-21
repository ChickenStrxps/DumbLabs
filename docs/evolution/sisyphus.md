# Sisyphus

Sisyphus is Evolution’s research subsystem for running bounded optimization campaigns. This branch supports one executable workload. It compares scan, lazy caching and indexing for exact ASCII identifier queries in a regular file at an immutable Git tree. An independently implemented boundary matcher fixes the expected line sets before any trial. Repositories can use different languages. Running arbitrary repository code is outside this adapter.

## Running a campaign

From a checkout of this branch, choose a local SQLite file shared by the participating operators. A separate file isolates a study. The following example prepares six queries and prints a campaign ID.

```sh
python -B campaign.py --db study.sqlite prepare . DumbLabs Python synapse.py def return def class if return --limit 3 --seconds 10
python -B campaign.py --db study.sqlite inspect CAMPAIGN
python -B campaign.py --db study.sqlite preview CAMPAIGN start --actor operator
```

Read the preview. A local operator applies that exact transition using the returned digest.

```sh
python -B campaign.py --db study.sqlite apply CAMPAIGN start --actor operator --approval DIGEST
```

Use the same preview/apply pair for each `step`. One step evaluates at most one candidate. `checkpoint` pauses a running campaign, `resume` continues a paused campaign, and `stop` terminates a prepared, paused or running campaign. Inspection returns the current head, remaining work, trial receipts and timing origin. `compare CAMPAIGN OTHER` requires a common objective and pinned input. Repeating an applied packet is idempotent. A change to the head invalidates outstanding packets. The digest detects changes to the preview. Local operator access supplies authority. It cannot authenticate a person or certify their intent.

Set `--level conventional|project|domain|ecosystem` at preparation. Every campaign runs the fixed scan control first. With room for a second trial, prior measurements can affect which alternative runs next. One campaign can evaluate at most three candidates, 64 identifier queries and 128 KiB of committed source. Candidate subprocesses use the remaining evaluation budget. Git acquisition, queue waits, operator pauses and publication have separate costs. A local SQLite write transaction serializes evaluation on a database, suppressing duplicate publication and work after successful commit. Different databases can execute simultaneously. An interrupted uncommitted step can be retried and incur compute twice.

## How the pieces cooperate

| Responsibility | Implementation and boundary |
| --- | --- |
| Heuristics | Retrieves up to 600 recent matching portfolio entries by task type, query repetition, batch size and byte-size class. Project and domain scopes restrict retrieval before ranking. The ecosystem arm can retrieve a matching workload from another language. |
| Hypothesis | Ranks a fixed portfolio by median relative runtime against its paired workload control. Missing evidence retains the fixed order. A ranking is an experimental proposal. |
| Horizon | Synapse content handles identify workloads, observations and event predecessors. Exact receipt reuse deduplicates committed work on the shared database. Parallel general-purpose code investigation is outside the adapter. |
| Ascent | Runs the control, bounds trials and stops on failure, exhaustion, explicit stop or completion. A matched timeout can exclude a candidate at an equal or tighter time allowance. |
| Catharsis | Records project outcomes in Cortex and machine-readable observations separately in the portfolio. Failed correctness and execution evidence stay addressable. Shared strategy findings from independent tests retain their own Evolution verdicts. |

A completed campaign can feed another using the same database. Timing reuse requires successful correctness, identical workload and engine, a matching host/interpreter fingerprint and a measurement at most one hour old. The hour is an experimental freshness limit. Host load and thermal state can still differ. A reused timing is identified as historical. An acquisition failure and an incorrect answer have distinct records. Axiom checks exact source claims. Chimera’s existing synthetic model trials do not qualify a model for campaign execution. The compiled lookup portfolio uses local Python and Git. Coordinator and reviewer inference costs are unmetered.

## Catalogs, feedback and publication

```sh
python -B campaign.py --db study.sqlite view CAMPAIGN > campaign.html
python -B campaign.py --db study.sqlite feedback CAMPAIGN method "Charge source acquisition to both arms."
python -B campaign.py --db study.sqlite publish-view CAMPAIGN
```

The local Eidos view shows trial costs and opens the Kosmos evidence records. Explicit feedback binds the project’s Cortex finding to the observed campaign head and objective. It can concern scope, resources, methodology, organization or presentation. A new publication captures subsequent feedback.

The opt-in host uses Node.js 22 or newer and an installed checkout of DumbMCP with its locked dependencies. Host and client configurations are local files. In this example, replace every uppercase placeholder. Omit optional publications when unused.

```json
{
  "dumbmcp": "ABSOLUTE_DUMBMCP_CHECKOUT",
  "python": "ABSOLUTE_PYTHON_EXECUTABLE",
  "db": "ABSOLUTE_STUDY_DB",
  "campaigns": ["CAMPAIGN_ID"],
  "reader": "labs-reader",
  "views": {"campaign": {"contract":"eidos/v1","catalog":"PUBLISHED_CATALOG_ID","component":"disclosure"}},
  "findings": ["PUBLISHED_CORTEX_FINDING"],
  "evidence": {"PUBLISHED_SYNAPSE_HANDLE":"PINNED_GIT_TREE"}
}
```

Set `SISYPHUS_READER_TOKEN` in the host and authorized reader environments to the same disposable, randomly generated 32-byte base64url credential. Start `node labs_gateway.mjs serve host.json`. It prints its loopback endpoint. A client configuration needs only `dumbmcp` and `endpoint`. One reader identity receives exactly this publication. Use a distinct host for a different grant. End the host to revoke the temporary endpoint.

```sh
node labs_gateway.mjs call client.json inspect CAMPAIGN
node labs_gateway.mjs call client.json compare CAMPAIGN OTHER
node labs_gateway.mjs call client.json checkpoint CAMPAIGN
node labs_gateway.mjs call client.json view campaign
node labs_gateway.mjs call client.json catalog CATALOG 0
node labs_gateway.mjs call client.json finding FINDING
node labs_gateway.mjs call client.json evidence HANDLE
```

The SDK negotiates with DumbMCP over authenticated HTTP. A fresh T3 reader can run the same client against a lead’s published resources. Catalog pages return up to eight records and the next offset. Each row exposes up to 16 dependencies and their total count. Lifecycle mutations return exact previews through MCP. Applying them requires the separate local operator command. The stock gateway, ordinary Stable tool list and installed release channels do not discover this opt-in publication automatically.

See the [experiments](sisyphus-research.md) and [cooperative architecture investigation](../architecture.md).

The [campaign view](images/after.png) and [generic catalog view](images/before.png) show the same published evidence. To replay five transition previews against the actual DumbMCP SDK in a disposable database, run `node tests/campaign_gateway.mjs ABSOLUTE_DUMBMCP_CHECKOUT ABSOLUTE_PYTHON`.
