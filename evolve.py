"""Record and assess tool-change experiments in Cortex through Synapse.

Run python evolve.py --db cortex.sqlite < packet.json
Read a returned handle with python synapse.py --db cortex.sqlite read --tree ... --handle ...
A trial records externally measured loss (lower is better) against a frozen
correctness check. The evaluator supplying the measurements owns that check.
"""
import argparse
from contextlib import closing
import json
import math
import re
import sqlite3
import sys

import pulse
import synapse


def record(db, packet):
    tree = packet["tree"]
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", tree):
        raise ValueError("Expected a Git tree ID")
    mode = packet["mode"]
    if mode not in ("regevolve", "metaevolve"):
        raise ValueError("Unknown evolution mode")
    for field in ("target", "change", "metric", "evaluator"):
        if not isinstance(packet[field], str) or not packet[field].strip():
            raise ValueError("Missing " + field)
    parents = packet["parents"]
    if not isinstance(parents, list):
        raise ValueError("Expected a list of parent handles")
    with synapse.transaction(db):
        for parent in parents:
            synapse.artifact(db, parent, tree)
        trials = packet["trials"]
        cases = set()
        failure_reproduced = False
        reasons = set()
        for trial in trials:
            case = trial["case"]
            if not isinstance(case, str) or not case.strip() or case in cases:
                raise ValueError("Each trial needs a distinct case")
            cases.add(case)
            baseline, changed = trial["baseline"], trial["candidate"]
            if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0
                   for x in (baseline, changed)):
                raise ValueError("Expected nonnegative finite losses")
            if type(trial["correct"]) is not bool:
                raise ValueError("Expected a boolean correctness verdict")
            if trial["kind"] not in ("incident", "holdout"):
                raise ValueError("Unknown trial kind")
            if not trial["correct"] or changed > baseline:
                reasons.add("candidate regressed")
            if trial["kind"] == "incident" and changed < baseline and trial["correct"]:
                failure_reproduced = True
        if not failure_reproduced:
            reasons.add("no measured incident improvement")
        holdouts = [t for t in trials if t["kind"] == "holdout"]
        if mode == "metaevolve" and sum(t["candidate"] < t["baseline"] for t in holdouts) < 2:
            reasons.add("needs gains on two distinct holdouts")
        if not holdouts:
            reasons.add("needs a held-out control")
        card = {**packet, "contract": "evolution/v1", "reasons": sorted(reasons),
                "decision": "hold" if reasons else "recommend"}
        handle = synapse.put(db, card)
    return {"handle": handle, "decision": card["decision"], "reasons": card["reasons"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True)
    parser.add_argument("file", nargs="?", help="The experiment as JSON. Default: standard input")
    args = parser.parse_args()
    pulse.start("Evolution", "record")
    with closing(sqlite3.connect(args.db, timeout=15)) as db:
        synapse.initialize(db)
        result = record(db, json.loads(synapse.source(args.file)))
    print(synapse.canonical(result))
    return result


if __name__ == "__main__":
    pulse.call(main)
