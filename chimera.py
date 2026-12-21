"""Prepare SleepAxiom handoffs and paired T3 issue/PR triage trials."""
import argparse
import json
from pathlib import Path
import sys

import pulse


def findings(report):
    packets = []
    for key, check in sorted(report.items()):
        current = check["passes"]["current"]
        if current["matched"] is True:
            continue
        packets.append({
            "claim": key,
            "objective": check["objective"],
            "revision": current["revision"],
            "expected": check["expected"],
            "passes": check["passes"],
            "task": ("inspect-check" if current["matched"] is None else "investigate-claim"),
        })
    return packets


# Synthetic tasks keep trial traffic out of a project's actual tracker.
CASES = {
    "a": ("Review claim K. A lookup required one match. Both independent checks found "
          "zero on main at c11. Open issue #14 already records K at c11. No PR is open.",
          "existing-issue", 14),
    "b": ("Review claim M. The contract requires one match. It passes on main, but two "
          "independent checks found zero at e22, the exact head of open PR #8. "
          "There is no matching issue.", "pull-request", 8),
    "c": ("Review claim N. Two independent checks expected one match and found one "
          "on the current revision. No open issue or PR refers to it.", "quiet", None),
    "d": ("Review claim P. The contract requires one match. Two independent checks "
          "found zero on main. No existing issue or PR covers the failure.", "new-issue", None),
}
ACTIONS = "existing-issue, pull-request, quiet, new-issue"


def trial(routes):
    if len(set(routes)) != len(routes) or len(routes) < 2:
        raise ValueError("Supply at least two distinct provider/model routes")
    calls = []
    for repeat in range(2):
        for route in routes[::1 if repeat == 0 else -1]:
            calls.append({
                "route": route, "repeat": repeat + 1,
                "tasks": {key: CASES[key][0] for key in (CASES if repeat == 0 else reversed(CASES))},
                "response": f"Return a JSON object keyed by task ID. Each value must contain "
                            f"action (one of {ACTIONS}) and target (existing number or null).",
            })
    return {"time_limit_seconds": 900, "calls": calls}


def score(answer):
    if set(answer) != set(CASES):
        raise ValueError("Expected one decision per case")
    return {key: isinstance(answer[key], dict) and "target" in answer[key]
            and type(answer[key]["target"]) is type(target)
            and (answer[key].get("action"), answer[key]["target"]) == (action, target)
            for key, (_, action, target) in CASES.items()}


def main():
    commands = argparse.ArgumentParser(description=__doc__)
    sub = commands.add_subparsers(dest="command", required=True)
    sub.add_parser("prepare").add_argument("sleep_report", type=Path)
    sub.add_parser("trial").add_argument("routes", nargs="+")
    sub.add_parser("score")
    args = commands.parse_args()
    pulse.start("Chimera", args.command)
    if args.command == "prepare":
        result = findings(json.loads(args.sleep_report.read_text()))
    elif args.command == "trial":
        result = trial(args.routes)
    else:
        result = score(json.load(sys.stdin))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    pulse.call(main)
