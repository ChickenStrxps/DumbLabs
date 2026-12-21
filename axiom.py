"""Portable AliveAxiom checkpoints and deterministic SleepAxiom review.

Record one source claim per JSON line. Transfer that journal to a second
checkout of the same repository and feed it to review on standard input.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import subprocess
import sys

import pulse
import synapse


def checkpoint(repo, objective, path, literal, expected, now):
    revision = synapse.git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    query = synapse.request(repo, revision, path, literal)
    if not objective.strip() or expected < 0:
        raise ValueError("Supply an objective and a nonnegative expected line count")
    return dict(version=1, recorded=now.isoformat(), objective=objective,
                revision=revision, query=query, expected=expected)


def review(repo, records, now, hours):
    results = {}
    current = synapse.git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    for line in records:
        if not line.strip():
            continue
        record = json.loads(line)
        recorded = datetime.fromisoformat(record["recorded"])
        if not now - timedelta(hours=hours) <= recorded <= now:
            continue
        if record["version"] != 1 or type(record["expected"]) is not int or record["expected"] < 0:
            raise ValueError("Unsupported checkpoint contract")
        source = record["query"]
        original = synapse.request(repo, record["revision"], source["path"], source["literal"])
        if original != source:
            raise ValueError("Checkpoint differs from pinned source")
        key = synapse.digest([record["revision"], source, record["expected"], record["objective"]])
        if key in results:
            continue
        passes = {}
        for phase, revision in (("awake", record["revision"]), ("current", current)):
            query = synapse.request(repo, revision, source["path"], source["literal"])
            try:
                evidence = synapse.investigate(repo, query)
            except (ValueError, subprocess.SubprocessError) as error:
                passes[phase] = dict(revision=revision, matched=None, error=str(error))
                continue
            passes[phase] = dict(revision=revision, evidence=evidence,
                                 matched=len(evidence["lines"]) == record["expected"])
        results[key] = dict(objective=record["objective"], expected=record["expected"],
                            passes=passes, needs_review=not passes["current"]["matched"])
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    commands = parser.add_subparsers(dest="command", required=True)
    awake = commands.add_parser("checkpoint", help="Emit a revision-pinned source claim")
    for name in ("objective", "path", "literal"):
        awake.add_argument(name)
    awake.add_argument("expected", type=int, help="Expected number of matching lines")
    commands.add_parser("claim", help="Like checkpoint, but reads JSON from stdin: objective, path, literal and "
                        "expected. Any quotes or backslashes survive.")
    sleep = commands.add_parser("review", help="Review checkpoint JSON lines from a file or stdin")
    sleep.add_argument("file", nargs="?")
    sleep.add_argument("--hours", type=int, choices=range(5, 9), default=8)
    args = parser.parse_args()
    pulse.start("Axiom", args.command, args.repo)
    now = datetime.now(timezone.utc)
    if args.command == "checkpoint":
        result = checkpoint(args.repo, args.objective, args.path, args.literal, args.expected, now)
    elif args.command == "claim":
        claim = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        if type(claim["expected"]) is not int:
            raise ValueError("Supply expected as a whole number")
        result = checkpoint(args.repo, claim["objective"], claim["path"], claim["literal"], claim["expected"], now)
    else:
        result = review(args.repo, synapse.source(args.file).splitlines() if args.file else sys.stdin, now, args.hours)
    print(json.dumps(result, sort_keys=True))
    # A review passes only if it checked something and nothing needs attention.
    return args.command != "review" or bool(result) and not any(r["needs_review"] for r in result.values())


if __name__ == "__main__":
    pulse.call(main, worked=bool)
