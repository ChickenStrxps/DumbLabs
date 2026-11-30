# DumbLabs

DumbLabs tests how coding agents can share evidence, reuse investigations and evaluate improvements.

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

See the [operating guide](DARVIS.md), [Sisyphus transfer experiments](docs/evolution/sisyphus-research.md), [subsystem architecture](docs/architecture.md) and [research findings](docs/research.md).
