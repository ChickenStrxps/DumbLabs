# DARVIS

DARVIS gives coding agents a way to reuse work across sessions. Find the last investigation, check its evidence against the code, and send the next agent only the definition it needs.

![DARVIS follows six simulated tool events on the native 3D brain](docs/images/darvis.gif)

[Download the GIF](docs/images/darvis.gif) / [Open the visualizer](docs/brain.md) / [Check the measurements](measure_focus.py)

*Native Rust interface, captured with simulated activity. The camera follows each new event. The side panels are cropped for phones.*

## What changes for an agent?

Imagine picking up a bug report about how search results are ranked. A fresh agent can read the module and work out the rules again. With DARVIS it can retrieve the previous finding, inspect the exact ranking function and check whether the source changed. A second worker can reuse a verified lookup instead of opening the same file again.

For a one-off question, a direct search is often enough. Reuse pays off when someone has already done the investigation or the surrounding file is large. Running every tool on every task adds work.

## Try a focused read

From a DumbLabs checkout with Python 3.11 or newer and Git, run these commands in order. No model key or desktop app is required.

~~~sh
python -B cortex.py find --limit 1 search ranking
python -B focus.py cortex.py search
~~~

A new memory store returns no hits. On a hit, use `python -B cortex.py read HANDLE` to inspect the evidence. Focus returns the complete definition with its line range and a SHA-256 digest of the file. It fails if the definition is ambiguous or exceeds the character budget. Read callers, imports and tests separately when they matter.

## How much context does that save?

| Question | Whole module | Focused read | Fewer input tokens |
| :-- | --: | --: | --: |
| How does Cortex rank hits? | 2,375 | 217 | 90.9% |
| How does Synapse claim work? | 2,194 | 355 | 83.8% |
| How does Pulse plan steps? | 6,631 | 606 | 90.9% |
| **Total** | **11,200** | **1,178** | **89.5%** |

[Reproduce the comparison](measure_focus.py) with `python -m pip install tiktoken` and `python measure_focus.py`. The script checks each definition against fixed source lines and counts LF-normalized text with o200k_base, including the Focus header. These are three source reads. A targeted line-range command can be equally small. Total conversation cost, answer quality and speed were not measured here.

**Shared evidence.** In a separate [six-lookup replay](previews/workflow-replay-receipt.json), Synapse cut source reads from **6 to 3** with identical answers. The replay used no model calls. A [Cortex prototype](docs/research.md) answered one held-out question in **0.437 seconds** versus **18.110 seconds** for manual investigation, excluding setup.

## Follow a task through the brain

The visualizer groups tools into 24 regions. Cortex remembers findings, Synapse shares exact lookups, Axiom checks claims and Evolution compares proposed fixes. Pulse records the order so you can see where work stopped or repeated.

~~~sh
python -B odyssey.py roadmap --region Cortex
cargo run --manifest-path brain/Cargo.toml --release --locked
~~~

The optional viewer needs Rust 1.95 or newer. See the [recording and replay guide](docs/brain.md). Four regions are marked implemented and 20 experimental. Whole mode exercises the full circuit for diagnostics. The recorder can lose events under heavy concurrency, and saved findings can become stale. Verify the source before relying on a previous answer.

## Inside DumbLabs

| Language | What it does here |
| :-- | :-- |
| Python | Searches findings, extracts definitions, coordinates tasks and runs experiments. Start in [Cortex](cortex.py). |
| Rust | Draws the [native viewer](brain/src/app.rs), reads task history and moves the camera between active regions. |
| JavaScript (Node.js) | Exposes selected findings and task status to compatible clients through the [thread gateway](thread_gateway.mjs). |
| SQL (SQLite) | Stores evidence and task events locally. [Synapse](synapse.py) uses transactions to coordinate workers. |

JSON describes the roadmap and tool capabilities. YAML defines GitHub Actions checks. Markdown carries the guides and experiment notes.

## Contribute

Run `python -B -m unittest discover -s tests` and `cargo test --manifest-path brain/Cargo.toml --locked`. For an optimization, include the original failure, a new case and a check that the answer stayed correct.

<details>
<summary>All tools and implementation status</summary>

| System | Status | Capability |
| --- | --- | --- |
| [Focus](focus.py) | Prototype | Extract a complete Python definition with line numbers and a file hash. |
| [Cortex](cortex.py) | Implemented | Stores findings, evidence and correction history. |
| [Synapse](synapse.py) | Implemented | Shares exact-text lookups bound to a Git tree. |
| [Axiom](axiom.py) | Implemented | Records exact-text claims for rechecking. |
| [Chimera](chimera.py) | Prototype | Scores model trials. |
| [Metron](docs/metron.md) | Prototype | Freezes benchmark contracts before launch and recommends a model route or abstains. |
| [Evolution](evolve.py) | Implemented | Evaluates measured changes on incident and holdout cases. |
| [Evolution / Sisyphus](docs/evolution/sisyphus.md) | Prototype | Runs bounded lookup campaigns and shares measured strategy evidence across projects. Automatic adoption is on hold. |
| [Kosmos](docs/kosmos.md) | Prototype | Groups Git resources and Cortex findings in versioned catalogs. |
| [Eidos](docs/eidos.md) | Prototype | Selects catalog views, remembers explicit preferences and compiles this overview. |
| [DumbMCP publication](labs_gateway.mjs) | Prototype | Lets explicitly authorized readers inspect campaigns, catalog records, Cortex findings and pinned Synapse evidence. |
| [DumbMCP thread tools](docs/threads.md) | Prototype | Gives one agent thread read-only Cortex search from a fixed tool snapshot. |
| [Synapse / Aisthesis](docs/aisthesis.md) | Prototype | Records selected campaign changes in a recoverable feed. |
| [Evolution / Homeostasis](docs/homeostasis.md) | Prototype | Limits the bytes hashed across campaigns and projects. |
| [Odyssey](docs/odyssey.md) | Prototype | Shows the roadmap state that current files and reviews support. |
| [Telos](telos.py) | Prototype | Ties each subtask to an objective and rejects scope drift or a replaced parent. |
| [Kairos](kairos.py) | Prototype | Delivers urgent or relevant notices, holds the rest and suppresses repeats. |
| [Noesis](noesis.py) | Prototype | Predicts which files a change touches, pinned to a commit, then scores the guess. |
| [Oracle](oracle.py) | Prototype | Cites saved research sources by hash and reuses them only while fresh. |
| [Phronesis](phronesis.py) | Prototype | Weighs options as benefit, cost and risk ranges and flags cheaper overlaps. |
| [Praxis](praxis.py) | Prototype | Runs file operations inside one folder with dry runs, postconditions and safe retries. |
| [Hermes](hermes.py) | Prototype | Writes concise or expanded handoffs that keep every claim's evidence. |
| [Aesthesis](aesthesis.py) | Prototype | Keeps per-project look preferences apart from usability notes. |
| [Capillary](capillary.py) | Prototype | Finds skills whose descriptions overlap. |
| [Shakespeare](shakespeare.py) | Prototype | Recommends a rewrite only if it passes the same check and beats the baseline by a margin. |
| [Psychotic](psychotic.py) | Prototype | Generates testable, unconventional hypotheses from fixed operators. |
| [Alchemy](alchemy.py) | Prototype | Freezes a hypothesis as an experiment and refuses results against changed constraints. |
| [Pulse](pulse.py) | Prototype | Records each DARVIS use as its own task and suggests the next connected region. |
| [Brain visualizer](docs/brain.md) | Prototype | Shows each task's regions live or in replay on a 3D brain or 2D map, including other machines over SSH. |

</details>

[Operating guide](DARVIS.md) ? [Architecture](docs/architecture.md) ? [Research notes](docs/research.md) ? [Roadmap](docs/odyssey.md)
