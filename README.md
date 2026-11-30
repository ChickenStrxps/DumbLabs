# DumbLabs

DumbLabs tests how coding agents can share evidence, reuse investigations and evaluate improvements.

| System | Status | Capability |
| --- | --- | --- |
| [Cortex](cortex.py) | Implemented | Stores findings, evidence and correction history. |
| [Synapse](synapse.py) | Implemented | Shares exact-text lookups bound to a Git tree. |
| [Axiom](axiom.py) | Implemented | Records exact-text claims for rechecking. |
| [Chimera](chimera.py) | Prototype | Scores model trials. |
| [Evolution](evolve.py) | Implemented | Evaluates measured changes on incident and holdout cases. |
| [Kosmos](docs/kosmos.md) | Prototype | Groups Git resources and Cortex findings in versioned catalogs. |
| [Eidos](docs/eidos.md) | Prototype | Selects catalog views, remembers explicit preferences and compiles this overview. |

See the [operating guide](DARVIS.md), [research findings](docs/research.md), [benchmark receipt](previews/workflow-replay-receipt.json) and [capability manifest](docs/capabilities.json).
