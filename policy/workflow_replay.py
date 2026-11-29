"""Capture a baseline or independently evaluate a data-only evidence reuse proposal."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import synapse

CASES = Path(__file__).with_name("workflow_cases.json")


def replay(repo, cases, policy):
    events = []
    prior = {}
    reads = 0
    raw_git = synapse.git

    def metered_git(repo, *args):
        nonlocal reads
        result = raw_git(repo, *args)
        if args[:2] == ("cat-file", "blob"):
            reads += 1
        return result

    with closing(sqlite3.connect(":memory:")) as db, patch.object(synapse, "git", metered_git):
        synapse.initialize(db)
        for case in cases:
            for worker in case["workers"]:
                started = time.perf_counter_ns()
                before = reads
                query = synapse.request(repo, case["tree"], case["path"], case["literal"])
                task = synapse.digest(query)
                key = (query["path"], query["literal"])
                if policy == "off":
                    result = synapse.investigate(repo, query)
                    handle = synapse.digest(result)
                elif policy == "ignore-tree" and key in prior:
                    # Deliberately broken replay control. It bypasses the real packet API.
                    result = prior[key]
                    handle = synapse.digest(result)
                else:
                    packet = synapse.claim(db, query, worker)
                    if packet["state"] == "owned":
                        handle = synapse.deliver(db, repo, task, packet["token"])
                    else:
                        handle = packet["handle"]
                    result = synapse.artifact(db, handle, query["tree"])
                    prior[key] = result
                events.append({
                    "task": task, "worker": worker, "input": query, "handle": handle,
                    "tool": "git cat-file blob" if reads > before else "reuse evidence",
                    "tree": result["tree"], "blob": result["blob"], "lines": result["lines"],
                    "blob_reads": reads - before, "elapsed_ns": time.perf_counter_ns() - started,
                })
    return {"events": events, "blob_reads": reads, "mode": "deterministic local execution",
            "model_calls": 0, "model_tokens": None, "cost_usd": None}


def expected_evidence(repo, cases):
    expected = []
    for case in cases:
        query = {key: case[key] for key in ("tree", "path", "literal")}
        query["contract"] = synapse.CONTRACT
        # Resolve the fixture's object ID independently, without reading its contents.
        blob = synapse.git(repo, "rev-parse", "--verify", case["tree"] + ":" + case["path"])
        card = {**query, "blob": blob.decode("ascii").strip(), "lines": case["lines"]}
        for worker in case["workers"]:
            expected.append({
                "task": synapse.digest(query), "worker": worker, "input": query,
                "tree": case["tree"], "blob": card["blob"], "lines": case["lines"],
                "handle": synapse.digest(card),
            })
    return expected


def check(expected, trace):
    events = trace["events"]
    return len(events) == len(expected) and all(
        all(event.get(key) == value for key, value in wanted.items())
        for event, wanted in zip(events, expected)
    )


def evaluate(repo, contract, proposal):
    if (type(proposal) is not dict or set(proposal) != {"format", "reuse"}
            or type(proposal["format"]) is not int or proposal["format"] != 1
            or proposal["reuse"] not in ("off", "same-tree", "ignore-tree")):
        raise ValueError("Unknown proposal. Only a single evidence reuse setting is accepted.")
    results = {}
    for split in ("capture", "held_out"):
        cases = contract[split]
        expected = expected_evidence(repo, cases)
        baseline = replay(repo, cases, "off")
        candidate = replay(repo, cases, proposal["reuse"])
        if not check(expected, baseline):
            raise ValueError("Baseline failed the frozen contract")
        exact = check(expected, candidate)
        improved = candidate["blob_reads"] < baseline["blob_reads"]
        results[split] = {"baseline": baseline, "candidate": candidate, "exact": exact,
                          "fewer_source_reads": improved}
    verdict = "accept" if all(r["exact"] and r["fewer_source_reads"]
                              for r in results.values()) else "reject"
    return {"contract": contract["contract"], "contract_sha256": synapse.digest(contract),
            "proposal": proposal, "decision": verdict, "splits": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("capture", "evaluate"))
    parser.add_argument("--repo", type=Path, required=True, help="Rust repository with the frozen trees")
    parser.add_argument("--proposal", type=Path, help="One JSON reuse setting (default: stdin)")
    args = parser.parse_args()
    contract = json.loads(CASES.read_bytes())
    if args.action == "capture":
        trace = replay(args.repo, contract["capture"], "off")
        if not check(expected_evidence(args.repo, contract["capture"]), trace):
            raise ValueError("Capture differs from the frozen observations")
        return trace
    raw = args.proposal.read_bytes() if args.proposal else sys.stdin.buffer.read()
    return evaluate(args.repo, contract, json.loads(raw))


if __name__ == "__main__":
    result = main()
    print(json.dumps(result, indent=2))
    if result.get("decision") == "reject":
        raise SystemExit(1)
