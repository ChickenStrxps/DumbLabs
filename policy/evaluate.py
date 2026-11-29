"""Check the distributed bytes using an evaluator independent of the packager."""
import argparse
import hashlib
import json
from pathlib import Path

# This consumer contract is deliberately independent of release.build().
SUPPORTED = {"evidence.verify", "delegate.cost", "project.resolve"}


def evaluate(raw, baseline, expected):
    if len(raw) > 4096 or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Package failed size or digest check")
    contents = json.loads(raw)
    if type(contents) is not dict or set(contents) != {"format", "capabilities"}:
        raise ValueError("Invalid package keys")
    if type(contents["format"]) is not int or contents["format"] != 1:
        raise ValueError("Unknown format")
    names = contents["capabilities"]
    if (type(names) is not list or not names or any(type(n) is not str for n in names)
            or sorted(set(names)) != names or not set(names) <= SUPPORTED):
        raise ValueError("Invalid capability list")
    if not set(baseline["capabilities"]) <= set(names):
        raise ValueError("Candidate loses a consumer capability")
    expected_raw = json.dumps(contents, sort_keys=True, separators=(",", ":")).encode()
    if raw != expected_raw:
        raise ValueError("Noncanonical distribution bytes")
    return {"verified": expected, "capabilities": names}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--expected", required=True)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.package.read_bytes(),
                              json.loads(args.baseline.read_bytes()), args.expected)))

