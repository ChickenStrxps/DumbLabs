# Metron benchmark contracts

Metron answers one question: for this kind of work, which model route stays correct and costs less? It abstains when the evidence cannot answer that.

A benchmark contract holds the packets, private answers, routes, tools, subject, evaluator and limits. `freeze` adds a random salt and writes the contract to a new private file. It prints prompts that contain the contract's SHA-256 commitment. Launch those exact prompts and record each prompt from the session log. A launch recorded before the freeze cannot contain the commitment.

```sh
python -B metron.py freeze draft.json /private/contract.json --workspace /bench/work
python -B metron.py judge /private/contract.json record.json
```

Name every workspace the tested sessions can use. `freeze` refuses to put the contract inside one and never overwrites a file. `tests/test_metron.py` contains a complete draft and record.

Each attempt records its route, packet, exact prompt, tools, subject, outcome, answer, verified execution, cost and time. An attempt's cost includes its retries and child agents. `acquisition` holds each route's extra setup cost and is required even when it is zero. Null means unknown.

`judge` abstains when:

- a prompt, tool set or subject differs from the contract
- an attempt is missing, extra, unplanned or unfinished, or its execution was not verified
- a cost or time is unknown
- no route got every answer right
- the correct routes' costs overlap on any packet, or the totals disagree

A wrong answer removes its route, however fast or cheap it was. A recommendation applies only to the contract's workload. It does not change Chimera's default roster.

## Limits

The commitment proves that the contract came first only if the recorded prompt is genuine. Metron does not launch sessions, read their logs or verify execution. Someone independent must check those fields. A file path is not a security boundary, so run tested sessions where they cannot read the private contract. Two repeats can rule out overlapping costs but cannot measure rare failures.
