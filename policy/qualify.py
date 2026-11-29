"""Evaluate an immutable pair of Git commits using the trusted main checkout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release


def git(repo, *args):
    return subprocess.run(["git", "--no-replace-objects", "-C", str(repo), *args],
                          check=True, stdout=subprocess.PIPE, timeout=90).stdout


def bundle_at(repo, commit):
    tree = git(repo, "ls-tree", "-z", commit, "--", "bundle.json")
    if not re.fullmatch(rb"100644 blob [0-9a-f]{40,64}\tbundle\.json\x00", tree):
        raise ValueError("Expected a regular non-executable bundle.json")
    oid = tree.split()[2]
    if int(git(repo, "cat-file", "-s", oid)) > release.MAX_BYTES:
        raise ValueError("Git bundle exceeds size limit")
    return git(repo, "cat-file", "blob", oid)


def qualify(repo, base, candidate, out):
    for commit in (base, candidate):
        if not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", commit):
            raise ValueError("Use a full immutable Git commit")
        if git(repo, "cat-file", "-t", commit).strip() != b"commit":
            raise ValueError("Expected commit")
    git(repo, "merge-base", "--is-ancestor", base, candidate)
    # Inspect the whole interval. A later revert cannot hide policy edits in history.
    if git(repo, "log", "--full-history", "-m", "--format=%H", "-1",
           base + ".." + candidate, "--", ".", ":(exclude,top)bundle.json").strip():
        raise ValueError("Candidate history touched a protected path")
    baseline = release.parse(bundle_at(repo, base))
    release.build(baseline)
    raw = bundle_at(repo, candidate)
    bundle = release.parse(raw)
    version, _ = release.build(bundle)
    if not set(baseline["capabilities"]).issubset(bundle["capabilities"]):
        raise ValueError("Candidate loses a stable capability")
    _, artifact = release.pack(raw, out)
    return {"base": base, "candidate": candidate, "version": version, "artifact": str(artifact)}


def advance_remote(repo, report):
    # Git passes its advertised old ref to pre-push and enforces the same value
    # server-side. This also rejects a competing update along the same ancestry.
    base, candidate = report["base"], report["candidate"]
    if base == candidate:
        return
    if git(repo, "ls-remote", "origin", "refs/heads/labs").split()[:1] != [candidate.encode()]:
        raise ValueError("Remote labs head changed")
    hook = """#!/bin/sh
seen_main=0
while read -r localref localoid remoteref remoteoid; do
  case "$remoteref" in
    refs/heads/main) [ "$remoteoid" = "$DARVIS_BASE" ] && [ "$localoid" = "$DARVIS_CANDIDATE" ] || exit 1
                    seen_main=1 ;;
    refs/tags/lkg-"$DARVIS_BASE") [ "$localoid" = "$DARVIS_BASE" ] || exit 1 ;;
    *) exit 1 ;;
  esac
done
[ "$seen_main" -eq 1 ]
"""
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "pre-push"
        path.write_bytes(hook.encode())
        path.chmod(0o755)
        subprocess.run(["git", "--no-replace-objects", "-C", str(repo), "-c",
                        "core.hooksPath=" + temp, "push", "--atomic", "origin",
                        candidate + ":refs/heads/main", base + ":refs/tags/lkg-" + base],
                       env={**os.environ, "DARVIS_BASE": base, "DARVIS_CANDIDATE": candidate},
                       check=True, timeout=90)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--base", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = qualify(args.repo, args.base, args.candidate, args.out)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))

