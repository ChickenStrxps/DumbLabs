# DARVIS

DARVIS is the Dumb Autonomous Research, Verification & Intelligence System. It
is how agent threads operate. It is made of rules, plus the local tools listed
below. It is not an app, a model or an MCP server.

DumbLabs builds and tests improvements. DumbMCP is meant to deliver them to
agents. DARVIS uses what has been proven. DumbManager, DumbAPI and T3 Code keep
their own jobs, so reuse them instead of rebuilding them here.

## What works today

Checked on 2026-12-02. If a command disagrees with this table, trust the
command and fix the table. Do not claim or call anything marked **Not yet**.

| Part | Works today | Not yet |
| --- | --- | --- |
| **Cortex** (reuse past work) | On the desktop, saves findings with their evidence, filters recall by source digest with `--source FILE` and lists unanswered searches | Saving without being told to, sharing with other machines, or rerunning past investigations, which is still an unpackaged prototype |
| **Focus** | Extracts a complete Python definition with file digest and line range | Resolving indirect definitions, imports or callers |
| **Timed research** | Plans local task passes against a monotonic clock and archives batches of Cortex rankings with exact query replay | Interrupting an agent or an external tool call at the deadline |
| **Web references** | Compiles media links from selected search-result pages or saved HTML, with URL deduplication and source provenance | Running web searches itself, ranking visual relevance, or verifying the media behind a link |
| **Synapse** (share evidence) | Exact-text lookups in one committed file, shared through a database file | Automatic sharing between threads, or general task routing |
| **Axiom** (check claims) | Records and reviews exact-text claims about committed files in any local Git project. The laptop rechecks recent DumbLabs ones after about 30 minutes without a user message. | Laptop rechecks of other projects, automatic recording, or enforced file, network and tool limits |
| **Chimera** (choose models) | Scores small synthetic trials. On the laptop, it triages claims that fail or cannot be checked. | Choosing models for normal work, or writing to issues and PRs |
| **Metron** (compare models) | Freezes a benchmark contract before launch, then recommends a route for that workload or abstains | Launching sessions, verifying their logs, or changing the default roster |
| **Evolution** (test fixes) | Records measured trials and returns **hold** or **recommend** | Finding or writing fixes, or promoting its own changes |
| **Evolution / Sisyphus** | Opt-in bounded exact-token campaigns, historical ranking, checkpoints and measured transfer trials | General optimization, paid model routing and qualified runtime distribution |
| **Evolution / Homeostasis** | Limits the input bytes hashed across campaigns and projects in one shared database | Limits on models, CPU, network or external tools, and use by Sisyphus |
| **Synapse / Aisthesis** | Records selected Sisyphus campaign changes in a feed that recovers after a crash | Watching anything else, delivery between machines, or acting on events |
| **Odyssey** | Starts a task record and shows the roadmap state that current files and reviews support | Updates from GitHub, T3 or CI |
| **Kosmos** | Indexes committed paths and Cortex records, compares catalogs and applies explicit grouping preferences | Ecosystem-wide event subscriptions and qualified model escalation |
| **Eidos** | Compiles catalog views and README, checks manifest drift and remembers explicit presentation choices | Measured comprehension and satisfaction |
| **DumbMCP** | A host can publish individual campaigns, Eidos views, catalog pages, Cortex findings and pinned Synapse evidence to a real T3 reader via SDK | Native registration in ordinary T3 threads and remote mutation approval |
| **DumbMCP thread tools** | When added to a client, gives a thread read-only `cortex.find`, `cortex.read` and `darvis.status`. Two agent threads used an earlier version through a temporary entry. The current version has only passed local tests. | Permanent setup, more than one kind of client, restart tests or measured startup cost |
| **Whole-brain regions** (Telos, Kairos, Noesis, Oracle, Phronesis, Praxis, Hermes, Aesthesis, Capillary, Shakespeare, Psychotic, Alchemy) | Small local first versions with unit tests. Each records through Pulse and saves to `%LOCALAPPDATA%\DumbLabs\Regions\regions.sqlite`. Whole mode lists them as steps. | Use outside Whole mode, learned judgment (Psychotic and Alchemy apply fixed operators), fetching research (Oracle only cites text you saved), or more than one machine |
| **Releases** | Packaging and channel code | Installed Stable or Labs builds, a `labs` branch, a running nightly, or tested upgrade and rollback |

## Modes

Modes change how a thread works. They do not load different software yet. If
asked for a runtime version, say that none is installed.

| Mode | Use it for | How to work |
| --- | --- | --- |
| **Stable** | Everything else. This is the default. | Use proven tools and the normal project workflow. |
| **Labs** | Threads the user calls optimization, hill-climb or experimental | Measure a baseline, change one thing, then compare on cases that were not used to build it. Keep only measured gains. Report rejected experiments too. |
| **Council** | When the user asks for a council | Use the council skill they named, with its own roster. Do not start one unasked unless a Chimera trial supports it. |
| **Audit** | Independent checks of correctness, security or evidence | Do not edit. Report findings with evidence. |
| **Whole** | When the user asks to see every region in one task | Start with `odyssey.py init --mode Whole` and follow `pulse.py next`. Skip a step that does not fit, with its reason, instead of faking a run. |

The user switches with "DARVIS, enter Labs mode", or the same phrase with
another mode name. A mode never expands the task or grants permission.

In Labs mode, an explicit optimization request with a supported exact-token lookup objective can use [Sisyphus](docs/evolution/sisyphus.md). The operator binds the scope and evaluation budget before starting. Consult the [transfer experiments](docs/evolution/sisyphus-research.md) before spending resources on training. Other objectives still use existing measured DARVIS workflows.

## Tools

Run these from the DumbLabs checkout with Python 3 and Git. On Windows, use
`py -3` if `python` is missing. Each script also has `--help`.

**Web references.** Use the agent's web search to find relevant pages. Put one
JSON object with `url` and `query` on each line of a UTF-8 seed file.

```sh
python -B reference_compile.py seeds.jsonl references.json --match 'gallery/.*\.jpg'
```

Use a URL pattern specific to the asset set. To compile saved pages, add a
`snapshot` filename to each row and pass `--snapshots DIRECTORY`. The catalog
keeps each matching URL once and records the pages and queries that found it.
The command reports failed pages and exits nonzero for partial or empty
results. Inspect the media separately before citing it as visual evidence.

**Cortex.** Search it before research, experiments, benchmarks or repeated
troubleshooting. Before finishing any task, save reusable findings, rejected
ideas, failures and open questions. `--help` shows the format. All threads on
the desktop share `%LOCALAPPDATA%\DumbLabs\Cortex\cortex.sqlite`.

```sh
python -B cortex.py find --limit 1 WORDS
python -B cortex.py read HANDLE
python -B cortex.py save
python -B cortex.py misses
```

- `save` reads one JSON finding from standard input. Every status except `open`
  needs evidence. Cortex does not check that evidence, so check it before you
  rely on a finding. Never save secrets or personal details.
- Findings do not expire when a source changes. To correct one, save a new
  finding and list the old handle in `supersedes`. The new finding keeps the old
  one's tags, so searches for those tags still find it.
- Say findings are saved only after `read` returns them. Child agents report
  findings to their lead, who saves them.
- `misses` lists searches that still find nothing. Either save the missing
  finding or fix how Cortex searches. Test a search fix on questions that were
  not used to build it, including some that should find nothing.

Use the harness for navigation, planning, delegation and tests. Skip redundant
circuit steps. For a finding about one file, append `--source FILE` to save
and find. This excludes unpinned or changed sources from that lookup. It does
not validate dependencies or the claim. For a repeat investigation, start with one hit. Widen the search if it misses
the question. Read the record and verify its evidence before relying on it.
For a known Python symbol, use `python -B focus.py FILE SYMBOL` to get the
definition and file hash. Inspect callers separately if behavior depends on
them. Neither lookup requires running the full circuit.

**Timed tasks.** When asked to spend a minimum and a maximum time on a task,
convert the window to seconds and start the clock before investigation. Estimate
a conservative duration and relative benefit for each available pass. Include
counterexamples, independent checks and follow-up experiments where relevant.
Reserve time for final verification and reporting.

```sh
python -B task_timer.py 600 900 --reserve 60 --pass reproduce 75 10 --pass counterexample 45 7
```

Keep the returned start value. Repeat the command with the same bounds and
`--start VALUE` after each pass, updating estimates from measured times and
removing completed work. The highest expected benefit per second among passes
that fit goes first. Continue useful work after the minimum. On `replan`,
split the next experiment or choose a shorter verification. On `verify`, use
the reserve. On `stop`, report the evidence and remaining work. If blocked,
report the blocker. Use bounded calls with timeouts inside the available work
budget. This clock advises the agent and depends on it checking between calls.

**Batch Cortex searches.** Supply UTF-8 JSONL containing one query string on
each line. Use a fresh archive path on a filesystem supporting hard links.

```sh
python -B cortex_compile.py queries.jsonl run.zip
python -B cortex_compile.py run.zip later.zip
```

The compiler searches one read-only Cortex snapshot. Each result row indexes
the archive's catalog in Cortex rank order. The ZIP stores every original input
byte, including repeated queries and whitespace. Replaying an archive searches
the current snapshot. Batch misses stay in the archive. Prior individual
Cortex searches only have the history that Cortex recorded. Size a batch from
measured throughput and remaining time. Each batch publishes on completion.
Count independent questions answered and findings verified alongside raw volume.

**Synapse.** Use it when several workers need the same exact-text lookup. The
lead chooses one database path outside the repository and gives it to all of
them. For a single quick lookup, search directly.

```sh
python -B synapse.py --db DB claim --worker NAME --repo REPO --path FILE --literal TEXT
python -B synapse.py --db DB deliver --repo REPO --task TASK --token TOKEN
python -B synapse.py --db DB read --handle HANDLE --tree TREE
```

- `owned`: run `deliver` with the returned task and token.
- `waiting`: another worker owns this lookup. Do other work, then claim again.
- `ready`: run `read` with the returned handle and tree.

It reads committed files only. A new Git tree needs a new claim.

**Axiom.** Use it after committing a DumbLabs change that an exact-text check
can cover. On the Windows desktop, run this in PowerShell:

```powershell
& "$env:LOCALAPPDATA\DumbLabs\Axiom\Sync-Axiom.ps1" -Objective "What must stay true" -SourcePath "file.py" -Literal "exact text" -Expected 1
```

`Expected` is the number of matching lines. This also syncs local `main` to the
laptop. Finding the text does not prove the code works, so still run the tests.
Results come back to `%LOCALAPPDATA%\DumbLabs\Axiom\handoff.md`.

**Chimera.** `python -B chimera.py trial MODEL_A MODEL_B` prints trial packets.
It does not call any models. `score` grades one answer from standard input.

**Metron.** Use it before a model comparison. See [benchmark contracts](docs/metron.md).

**Odyssey.** Use it to start a task record or check the roadmap. See [roadmap states](docs/odyssey.md).

**Evolution.** `python -B evolve.py --db DB` reads one experiment like this from
standard input. Lower numbers are better. Someone other than the author of the
change must supply the measurements. Use the Cortex database as `DB` so that
`cortex.py find` returns experiments too. If nobody else measured the change,
save it as a Cortex finding instead and say so.

```json
{
  "tree": "FULL_GIT_TREE_ID",
  "mode": "regevolve",
  "target": "Tool or instruction at fault",
  "change": "The one change being tested",
  "metric": "What the numbers measure",
  "evaluator": "Who or what measured it",
  "parents": [],
  "trials": [
    {"case": "original failure", "kind": "incident", "baseline": 2, "candidate": 1, "correct": true},
    {"case": "unseen case", "kind": "holdout", "baseline": 1, "candidate": 1, "correct": true}
  ]
}
```

- `regevolve` fixes the tool or instruction behind a current failure. It must
  improve that failure and include at least one unseen case, with no regressions.
- `metaevolve` proposes a much larger change, such as a rewrite. It must also
  improve at least two unseen cases.
- Either mode can build on the other by listing its result handles in `parents`.
  Those results must come from the same Git tree.

## Rules for DARVIS work

- **Models:** keep the default roster until a trial supports a change. It needs
  at least two task packets with two repeats each. Every model gets the same
  kind of task and tools, and must pass the quality checks. Count retries and
  child agents in time and cost. Otherwise, the result is **abstain**, which is
  a valid outcome. A model the user names always wins. New kinds of work and
  final independent reviews stay on the default roster.
- **Fixes:** test one change at a time against a fixed baseline. A change cannot
  grade itself, edit its evaluator or promote itself. The user has approved
  fixes to all DumbLabs tools, including Axiom. Reproduce the fault first, and
  never make a check easier to pass. Any other evaluator change needs the
  user's approval, and so does every security, credential, updater or
  release-policy change.
- **Evolving:** every task and benchmark can improve the tools, within the rule
  above. Change tools between scored benchmark rounds, never during one. Improved
  tools need a new baseline, so do not mix their results with earlier rounds.
- **DumbMCP:** return references, not long text, file trees or transcripts.
  Write tools stay off until the user approves the exact preview being applied.
- **DumbManager:** do not touch the Python install, its data or its credentials,
  and do not import its tokens.
- **Active work:** never swap the tools or runtime of a thread that is running.
- **Rollback:** do not say it works until an installed upgrade and rollback have
  both been tested.

## Keeping this page true

Update the table in the same change that makes a part work or breaks it. Move
something out of **Not yet** only after running it the way an agent would.

**Aisthesis research prototype.** See [campaign observations](docs/aisthesis.md).

**Homeostasis research prototype.** See [shared limits](docs/homeostasis.md).

**DumbMCP thread tools.** See [setup, scope and limits](docs/threads.md).

**Kosmos research prototype.** See [catalog usage](docs/kosmos.md).

**Eidos research prototype.** See [view compilation and README ownership](docs/eidos.md).
