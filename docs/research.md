# Earlier DumbLabs experiments

DumbLabs tests ideas for making coding agents do less repeated work. Its first experiment asks whether two agents searching the same file for the same thing can safely share an answer.

## Roadmap

The initial research plan described five systems that share evidence about the same task and source version. The first working pieces run locally. The next milestone is for two fresh Labs threads to use the same tool and share its answer through DumbMCP.

```mermaid
flowchart TD
    A["Axiom sets permissions and acceptance checks"] --> S["Synapse assigns one owner"]
    S --> C["Cortex runs a reusable investigation"]
    S --> H["Chimera selects a qualified model route"]
    C --> E["Evolution replays a proposed improvement"]
    H --> E
    E --> G["Independent checks decide what can ship"]
```

| System | What works today | What still needs to work |
| --- | --- | --- |
| **Cortex** | Agents on one computer can save findings with evidence, search them later and list searches that still find nothing. A separate local prototype found the same three undocumented commands as a manual investigation. | Measure whether saved findings reduce repeated work. Check saved evidence for changes, share findings across machines, package the prototype, and offer both through DumbMCP. |
| **Synapse** | Workers can claim a lookup, wait and retrieve evidence by handle. The replay rejects stale answers after the source changes. | Connect real threads. Give them compact records of findings and failed approaches that expire when the source changes. |
| **Evolution** | The replay accepts a measured gain and rejects stale or unchanged proposals. The local and broader repair modes can share evidence and assess proposals about each other. | Identify the tool or instruction behind a failure, generate a repair and have an independent evaluator test it on fresh cases. |
| **Axiom** | The replay checks exact answers against a fixed contract. | Enforce file, network and tool boundaries during live work. Bind write approval to the exact preview and protect the evaluator from changes by the candidate. |
| **Chimera** | The initial pilot left the default roster in place. | Compare routes on at least two task packets with two repeats each, identical tools and quality gates, counting retries and child work in time and cost. |

**Runtime delivery.** Release and qualification code exists. Nightly validation still needs a baseline bundle and a Labs branch. Before rollout, verify channel selection, version pinning for active threads, installed upgrade and rollback.

### Measured efficiency

![Manual investigation took 18.110 seconds and the Cortex prototype took 0.437 seconds.](../previews/cortex-time.svg)

On one held-out question, the Cortex prototype returned the same answer in 17.673 fewer seconds. The timing excludes building and validating the prototype.

![Independent lookups versus shared lookups used two versus one reads on the original case and four versus two on held-out cases.](../previews/source-reads.png)

Across the six replayed lookups, sharing cut source reads from six to three with exact answers. The replay made zero model calls. Overall task time, token use and cost savings remain unmeasured. A paired run of complete delegations with sharing off and on would supply that comparison. [Replay receipt](../previews/workflow-replay-receipt.json)

## Experiment previews

### How workers share a lookup

![Worker A reads the file, Synapse records the answer and Worker B reuses it for the same lookup.](../previews/evidence-handoff.png)

The version matters. In one saved version of a file, the search for `allow-update-install` found nothing. In a later version it matched line 23. Reusing the earlier answer would hide that change. [See the sharing code](../synapse.py).

### What the experiment measured

Held-out cases are examples set aside to check whether an idea works beyond the original failure. Sharing within the same Git snapshot preserved the answers and halved local file reads in both groups. This replay made zero model calls. [Inspect the recorded results](../previews/workflow-replay-receipt.json).

### How to read a verdict

![A recommendation requires improvement on a known failure, held-out checks and no regressions. Meta proposals also need gains on two distinct held-out cases.](../previews/decision-guide.png)

The evolution evaluator receives scores and correctness checks from an external evaluator. **Hold** means a proposal failed at least one check. For example, a better score still earns a hold if the answer is wrong. **Recommend** means the proposal passed the checks for that run. [See the decision rules](../evolve.py).

## Run locally

With Python 3 and Git on PATH, run the following in the checkout.

```sh
python -m unittest discover -s tests -v
python cortex.py --help
python synapse.py --help
python evolve.py --help
```

[Open an issue](https://github.com/ChickenStrxps/DumbLabs/issues) to report a failure or propose an experiment. Include the case, expected outcome and observed result.
