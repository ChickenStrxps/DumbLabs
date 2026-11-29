# DumbLabs

DumbLabs tests changes to agent workflows against recorded failures and held-out cases. Synapse shares source evidence between workers. The evolution evaluator records measured changes and returns a recommendation or a hold.

## Experiment previews

| Experiment | Observed result |
| --- | --- |
| [Source evidence reuse](previews/workflow-replay-receipt.json) | Reusing evidence on the same Git tree reduced source reads from 2 to 1 on the captured case and from 4 to 2 on held-out cases. Reusing evidence across trees returned stale lines and failed. |
| [Evolution evaluator](evolve.py) | A regular proposal needs an incident improvement and a held-out control. A meta proposal also needs gains on two distinct held-out cases. Either mode holds a candidate that regresses. |

The source replay counts local Git reads. The evolution evaluator takes correctness and loss measurements from an external evaluator.

## Run locally

With Python 3 and Git on PATH, run the following in the checkout.

```sh
python -m unittest discover -s tests -v
python synapse.py --help
python evolve.py --help
```

[Open an issue](https://github.com/ChickenStrxps/DumbLabs/issues) to report a failure or propose an experiment. Include the case, expected outcome and observed result.
