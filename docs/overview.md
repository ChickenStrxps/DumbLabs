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
