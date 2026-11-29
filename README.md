# DumbLabs

DumbLabs tests ideas for making coding agents do less repeated work. Its first experiment asks whether two agents searching the same file for the same thing can safely share an answer.

## Experiment previews

### How workers share a lookup

![Worker A reads the file, Synapse records the answer and Worker B reuses it for the same lookup.](previews/evidence-handoff.png)

The version matters. In one saved version of a file, the search for `allow-update-install` found nothing. In a later version it matched line 23. Reusing the earlier answer would hide that change. [See the sharing code](synapse.py).

### What the experiment measured

![Sharing evidence cut source reads from two to one on the original case and from four to two on held-out cases.](previews/source-reads.png)

Held-out cases are examples set aside to check whether an idea works beyond the original failure. Sharing within the same Git snapshot preserved the answers and halved local file reads in both groups. This replay made zero model calls. [Inspect the recorded results](previews/workflow-replay-receipt.json).

### How to read a verdict

![A recommendation requires improvement on a known failure, held-out checks and no regressions. Meta proposals also need gains on two distinct held-out cases.](previews/decision-guide.png)

The evolution evaluator receives scores and correctness checks from an external evaluator. **Hold** means a proposal failed at least one check. For example, a better score still earns a hold if the answer is wrong. **Recommend** means the proposal passed the checks for that run. [See the decision rules](evolve.py).

## Run locally

With Python 3 and Git on PATH, run the following in the checkout.

```sh
python -m unittest discover -s tests -v
python synapse.py --help
python evolve.py --help
```

[Open an issue](https://github.com/ChickenStrxps/DumbLabs/issues) to report a failure or propose an experiment. Include the case, expected outcome and observed result.
