# DARVIS

DARVIS is the Dumb Autonomous Research, Verification & Intelligence System. It
is how agent threads operate. It is made of rules, plus the local tools listed
below. It is not an app, a model or an MCP server.

DumbLabs builds and tests improvements. DumbMCP is meant to deliver them to
agents. DARVIS uses what has been proven. DumbManager, DumbAPI and T3 Code keep
their own jobs, so reuse them instead of rebuilding them here.

## What works today

Checked on 2026-11-29. If a command disagrees with this table, trust the
command and fix the table. Do not claim or call anything marked **Not yet**.

| Part | Works today | Not yet |
| --- | --- | --- |
| **Cortex** (reuse past work) | One unpackaged prototype | An installed tool. Solve the task normally. |
| **Synapse** (share evidence) | Exact-text lookups in one committed file, shared through a database file | Automatic sharing between threads, or general task routing |
| **Axiom** (check claims) | Records exact-text claims about DumbLabs. The laptop rechecks recent ones after about 30 minutes without a user message. | Claims about other repositories, automatic recording, or enforced file, network and tool limits |
| **Chimera** (choose models) | Scores small synthetic trials. On the laptop, it triages claims that fail or cannot be checked. | Choosing models for normal work, or writing to issues and PRs |
| **Evolution** (test fixes) | Records measured trials and returns **hold** or **recommend** | Finding or writing fixes, or promoting its own changes |
| **DumbMCP** (deliver tools) | A separate gateway that does not offer DumbLabs tools | Any DARVIS tool for agents |
| **Releases** | Packaging and channel code | Installed Stable or Labs builds, a `labs` branch, a running nightly, or tested upgrade and rollback |

## Modes

Modes change how a thread works. They do not load different software yet. If
asked for a runtime version, say that none is installed.

| Mode | Use it for | How to work |
| --- | --- | --- |
| **Stable** | Everything else. This is the default. | Use proven tools and the normal project workflow. |
| **Labs** | Threads the user calls optimization, hill-climb or experimental | Measure a baseline, change one thing, then compare on cases that were not used to build it. Keep only measured gains. Report rejected experiments too. |
| **Council** | When the user asks for a council | Use the council skill they named, with its own roster. Do not start one unasked unless a Chimera trial supports it. |
| **Audit** | Independent checks of correctness, security or evidence | Do not edit. Report findings with evidence. |

The user switches with "DARVIS, enter Labs mode", or the same phrase with
another mode name. A mode never expands the task or grants permission.

## Tools

Run these from the DumbLabs checkout with Python 3 and Git. On Windows, use
`py -3` if `python` is missing. Each script also has `--help`.

**Synapse.** Use it when several workers need the same exact-text lookup. The
lead chooses one database path outside the repository and gives it to all of
them. For a single quick lookup, search directly.

```sh
python -B synapse.py --db DB claim --worker NAME --repo REPO --path FILE --literal TEXT
python -B synapse.py --db DB deliver --repo REPO --task TASK --token TOKEN
python -B synapse.py --db DB read --handle HANDLE --tree TREE
```

- `owned`: run `deliver` with the returned task and token.
- `waiting`: another worker owns this lookup. Do other work, then claim again.
- `ready`: run `read` with the returned handle and tree.

It reads committed files only. A new Git tree needs a new claim.

**Axiom.** Use it after committing a DumbLabs change that an exact-text check
can cover. On the Windows desktop, run this in PowerShell:

```powershell
& "$env:LOCALAPPDATA\DumbLabs\Axiom\Sync-Axiom.ps1" -Objective "What must stay true" -SourcePath "file.py" -Literal "exact text" -Expected 1
```

`Expected` is the number of matching lines. This also syncs local `main` to the
laptop. Finding the text does not prove the code works, so still run the tests.
Results come back to `%LOCALAPPDATA%\DumbLabs\Axiom\handoff.md`.

**Chimera.** `python -B chimera.py trial MODEL_A MODEL_B` prints trial packets.
It does not call any models. `score` grades one answer from standard input.

**Evolution.** `python -B evolve.py --db DB` reads one experiment like this from
standard input. Lower numbers are better. Someone other than the author of the
change must supply the measurements.

```json
{
  "tree": "FULL_GIT_TREE_ID",
  "mode": "regevolve",
  "target": "Tool or instruction at fault",
  "change": "The one change being tested",
  "metric": "What the numbers measure",
  "evaluator": "Who or what measured it",
  "parents": [],
  "trials": [
    {"case": "original failure", "kind": "incident", "baseline": 2, "candidate": 1, "correct": true},
    {"case": "unseen case", "kind": "holdout", "baseline": 1, "candidate": 1, "correct": true}
  ]
}
```

- `regevolve` fixes the tool or instruction behind a current failure. It must
  improve that failure and include at least one unseen case, with no regressions.
- `metaevolve` proposes a much larger change, such as a rewrite. It must also
  improve at least two unseen cases.
- Either mode can build on the other by listing its result handles in `parents`.
  Those results must come from the same Git tree.

## Rules for DARVIS work

- **Models:** keep the default roster until a trial supports a change. It needs
  at least two task packets with two repeats each. Every model gets the same
  kind of task and tools, and must pass the quality checks. Count retries and
  child agents in time and cost. Otherwise, the result is **abstain**, which is
  a valid outcome. A model the user names always wins. New kinds of work and
  final independent reviews stay on the default roster.
- **Fixes:** test one change at a time against a fixed baseline. A change cannot
  grade itself, edit its evaluator or promote itself. Evaluator, security,
  credential, updater and release-policy changes need the user's approval.
- **DumbMCP:** return references, not long text, file trees or transcripts.
  Write tools stay off until the user approves the exact preview being applied.
- **DumbManager:** do not touch the Python install, its data or its credentials,
  and do not import its tokens.
- **Active work:** never swap the tools or runtime of a thread that is running.
- **Rollback:** do not say it works until an installed upgrade and rollback have
  both been tested.

## Keeping this page true

Update the table in the same change that makes a part work or breaks it. Move
something out of **Not yet** only after running it the way an agent would.
