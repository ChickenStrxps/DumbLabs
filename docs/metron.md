# Metron benchmark contracts

Metron answers one question: for this kind of work, which model route stays correct and costs less? It abstains when the evidence cannot answer that.

A benchmark contract holds the packets, private answers, routes, tools, subject, evaluator and limits. `freeze` adds a random salt and writes the contract to a new private file. It prints prompts that contain the contract's SHA-256 commitment. Launch those exact prompts and record each prompt from the session log. A launch recorded before the freeze cannot contain the commitment.

```sh
python -B metron.py freeze draft.json /private/contract.json --workspace /bench/work
python -B metron.py judge /private/contract.json record.json
```

Name every workspace the tested sessions can use. Each one must be an existing folder. `freeze` refuses to put the contract inside one, even if its path is spelled differently or goes through a junction, and it never overwrites a file. It also refuses a contract file name with a colon, because on Windows that can store the contract inside a workspace folder as a hidden data stream. It cannot detect a link inside a workspace that leads to the contract. `tests/test_metron.py` contains a complete draft and record.

Each attempt records its session ID, route, packet, exact prompt, tools, subject, outcome, answer, verified execution, cost and time. An attempt's cost includes its retries and child agents. `acquisition` holds each route's extra setup cost and is required even when it is zero. Null means unknown.

`judge` refuses a contract that `freeze` would not accept. Both commands refuse JSON that repeats a key or contains `NaN`, `Infinity` or a number too large to store, such as `1e400`. Before `freeze` creates the contract file, it reads the contract back the way `judge` will. A record with a missing field, such as `session`, is also refused.

`judge` abstains when:

- an attempt's session ID is null, blank or already used, even for another route or packet
- a prompt, tool set or subject differs from the contract
- an attempt is missing, extra, unplanned or unfinished, or its execution was not verified
- a cost or time is unknown, or a total is too large to compare
- no route got every answer right
- the correct routes' costs overlap on any packet, or the totals disagree

A wrong answer removes its route, however fast or cheap it was. A recommendation applies only to the contract's workload. It does not change Chimera's default roster.

## Limits

The commitment proves that the contract came first only if the recorded prompt is genuine. Metron does not launch sessions, read their logs or verify execution. Different session IDs do not prove that the sessions were different. Someone independent must check the IDs and other recorded fields against the session logs. A file path is not a security boundary, so run tested sessions where they cannot read the private contract. Two repeats can rule out overlapping costs but cannot measure rare failures.
