# Cooperative subsystem contracts

The Sisyphus trials exposed three distinct gaps. A persisted observation can outlive its producer without reaching a consumer. Correct output on a pinned file can still answer the wrong question. Two individually bounded campaigns can spend more than their combined allowance. The current evidence supports keeping each responsibility at the existing owner.

| Parent | Proposed responsibility | Observed boundary | Next independent acceptance check |
| --- | --- | --- | --- |
| Synapse | **Aisthesis** receives explicitly authorized source changes and selects an existing capability. | A committed campaign event can be retrieved, followed backwards and published to another thread. The consumer currently requests it. | Publish two authorized revisions and one ungranted source. Deliver one revision twice and crash between invocation and acknowledgment. Recover both authorized revisions once at the effect boundary and deliver none after grant revocation. |
| Axiom and Chimera | **Telos** binds the requested objective, accepted scope, protected evaluator, delegation and evidence of contribution. | The campaign preview binds actor label, objective, current head, scope and ceilings. An arbitrary local operator can compute a matching digest. Axiom verifies source claims and Chimera carries objective text in a handoff. Neither establishes semantic alignment. | Give an independent reviewer an on-scope task, an apparently correct off-scope task and a delegated proposal that expands permission. Preserve uncertainty on ambiguous intent and reject stale or broadened authority. |
| Evolution | **Homeostasis** accounts for resources at the boundary that can actually spend them. | Two isolated campaigns can each reserve a second. A local database serializes writes. Separate databases, external tools and paid inference lack a common reservation ledger. | Have two consumers compete for the last shared allowance. Verify atomic reservation, retry, cancellation, reconciliation, restart and handling of unknown prices across campaign, project and ecosystem limits. |

## Shared representation

Synapse identifies artifacts by SHA-256 of canonical JSON. A workload binds its committed tree, exact path, blob, queries, expected output digest and engine. A campaign is a distinct resource whose event history can evolve while its objective remains immutable. `synapse.event/v1` records the resource, event kind, objective, predecessor and resolvable dependencies. Its digest serves as the event identity. The host explicitly grants which resources an external reader can inspect. Stable resource identity and individual grants are separate concerns.

Kosmos organizes these IDs and checks dependency edges. Eidos presents trial results, event records and explicit feedback. Feedback attaches a Cortex finding to the observed head, so an operator can distinguish a changed preference from a changed evaluator. Evolution’s recommendation remains a recorded assessment. The trusted release qualifier owns channel advancement.

## Adoption order

1. Use the published evidence and campaign reads from actual T3 threads. Audit retries, stale measurements and operator overhead.
2. For Aisthesis, add a source-specific grant, allowed event types, a consumer cursor and an idempotent effect key. The first candidate source is committed campaign events. A discretionary environment-wide observer has no demonstrated need.
3. For Telos, make parent objective, approved scope, evaluation evidence and child output references available to the existing reviewer. Decisions that require interpreting the user’s intent remain reviewable.
4. For Homeostasis, start at a provider that can reserve and reconcile its actual cost. Unknown prices and missing token meters must remain visible. A process-wide intervention cannot enforce another provider’s accounting.

A separate service would need evidence that existing process or persistence boundaries fail a required isolation, reliability, latency or ownership constraint. The tested cases establish none of these needs.
