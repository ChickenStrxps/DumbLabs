"""Propose one data-only change from a recorded workflow on stdin."""
import json
import sys


def propose(trace):
    seen = set()
    for event in trace["events"]:
        if event["blob_reads"] and event["task"] in seen:
            return {"format": 1, "reuse": "same-tree"}
        seen.add(event["task"])
    return {"format": 1, "reuse": "off"}


if __name__ == "__main__":
    print(json.dumps(propose(json.load(sys.stdin))))
