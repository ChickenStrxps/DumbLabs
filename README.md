# DARVIS

DARVIS helps coding agents reuse evidence across sessions. Save a finding once, check it against the current source in one lookup, and see which tools actually ran.

![DARVIS follows six simulated tool events on the native 3D brain](docs/images/darvis.gif)

[Download the GIF](docs/images/darvis.gif) / [Open the visualizer](docs/brain.md) / [Check the measurements](measure_focus.py)

*Native Rust interface, captured with simulated activity. The camera follows each new event. The side panels are cropped for phones.*

## When does DARVIS help?

Your coding harness already searches files, runs tests, plans work and delegates tasks. Use those tools directly. The useful question for a returning agent is **which earlier result can I still rely on?**

| Situation | Shortest useful path |
| :-- | :-- |
| A function is visible in the current session | Read it directly. Skip the circuit. |
| A new session needs an earlier investigation | Ask Cortex for a finding tied to the current file contents. |
| Two independent workers need the same committed lookup | Give one worker ownership through Synapse and share its evidence handle. Skip this if the harness already shares that result. |
| A proposed optimization needs proof | Compare the original failure and a fresh case with Evolution. Keep the existing tests. |

## Try a source check

From a DumbLabs checkout with Python 3.11 or newer and Git, use this example finding. No API key or desktop app is needed.

~~~sh
python -B cortex.py save docs/example-finding.json --source praxis.py
python -B cortex.py find praxis writes --source praxis.py --limit 1
~~~

The second command works in a separate session on the same machine. It hashes the supplied file locally and filters out findings tied to other bytes or lacking a digest. An edit invalidates the match even before a commit. The digest covers one file. It cannot establish that a claim was correct, that dependencies stayed the same or that tests still pass. Use `python -B cortex.py read HANDLE` for the supporting evidence. Ordinary searches without `--source` still return historical findings.

## What we measured

**Returning to a bug investigation.** A [local replay](measure_recall.py) saved a finding about temporary files in Praxis. A regular lookup returned 68 tokens plus a 221-token next-step prompt. Source-checked recall returned the same hit in **72 tokens** with no prompt. With the older file it returned **zero hits**. This comparison measures DARVIS overhead in one isolated run. Hashes and session IDs change token counts slightly.

**Sharing work.** In a [six-lookup replay](previews/workflow-replay-receipt.json), Synapse cut source reads from **6 to 3** with identical answers. A [Cortex prototype](docs/research.md) answered one held-out question in **0.437 seconds** versus **18.110 seconds** for manual investigation, excluding setup.

**Reading code.** A harness that knows the line range wins on tokens. Focus adds the source location and a file hash when a caller needs provenance.

| Definition | Whole file | Direct lines | Focus |
| :-- | --: | --: | --: |
| Cortex search | 2,657 | 170 | 219 |
| Synapse claim | 2,194 | 307 | 355 |
| Pulse plan | 6,639 | 561 | 609 |
| **Total** | **11,490** | **1,038** | **1,183** |

Run `python -m pip install tiktoken`, then `python measure_focus.py` and `python measure_recall.py` from a full clone. The [source check](measure_focus.py) compares exact LF-normalized lines using o200k_base. These measurements cover tool output. Overall task cost and quality against a plain agent remain unmeasured.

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

[Operating guide](DARVIS.md) / [Architecture](docs/architecture.md) / [Research notes](docs/research.md) / [Roadmap](docs/odyssey.md)
