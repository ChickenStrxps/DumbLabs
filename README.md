# DumbLabs

DumbLabs is a set of connected tools that help AI coding agents do less repeated work. Agents save findings with their evidence, share answers when they look up the same thing, check claims against fixed tests and choose models only from measured results. Together the tools form DARVIS, a "brain" of regions that hand work to each other, and a desktop app shows each region light up as it runs.

![The brain visualizer showing one task: Cortex and Kosmos done, Synapse running and the next step marked, with each region pinned to a part of a 3D brain.](docs/images/brain.png)

| System | Status | Capability |
| --- | --- | --- |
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
| [Pulse](pulse.py) | Prototype | Records each DARVIS use as its own task and suggests the next connected region. |
| [Brain visualizer](docs/brain.md) | Prototype | Shows each task's regions live or in replay on a 3D brain or 2D map, including other machines over SSH. |

## How the regions connect

Each DARVIS task follows the same circuit. It recalls earlier findings from Cortex, maps the project with Kosmos, pins exact source text with Synapse, compares and routes models with Metron and Chimera, checks claims with Axiom, evolves tools with Evolution, presents results with Eidos and saves what it learned back to Cortex. After each tool runs, Pulse records it and hands the agent the next region to use. A step is done only when a real tool run finishes, or when it is skipped or blocked with a reason.

Labs mode adds resource limits, longer improvement campaigns and change observation. The full plan has 24 regions; the [roadmap](docs/ascension/registry.json) tracks which are built, experimental or still proposed.

## Try it

The tools need Python 3 and run from a checkout. Start a task record, search earlier findings and check the circuit:

```sh
python -B odyssey.py init --repo . --objective "Describe the task"
python -B cortex.py find WORDS
python -B pulse.py next
```

Run the tests with `python -B -m unittest discover -s tests`. To build the brain visualizer, see the [brain visualizer guide](docs/brain.md).

## Status

DumbLabs is experimental. Implemented tools have tests and independent reviews; prototypes work in tests but still need measured results on real projects. Activity recording is waiting on an independent review before everyday use. No tool claims a gain without a measured before and after.

See the [operating guide](DARVIS.md), [brain visualizer guide](docs/brain.md), [Sisyphus transfer experiments](docs/evolution/sisyphus-research.md), [subsystem architecture](docs/architecture.md) and [research findings](docs/research.md).
