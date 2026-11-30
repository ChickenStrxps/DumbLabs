"""Versioned organization of Git snapshots and explicit DARVIS resource records."""
import argparse
from collections import defaultdict
import json
from pathlib import PurePosixPath
import sqlite3
import subprocess

import cortex
import synapse

KINDS = set("repository file documentation finding thread task configuration tool memory benchmark dependency research evidence test asset".split())


def classify(path):
    p = PurePosixPath(path.lower())
    if p.suffix in {".md", ".rst"}:
        return "documentation"
    if p.suffix in {".svg", ".png", ".gif"}:
        return "asset"
    if p.name.startswith(("bench_", "benchmark")) or "benchmarks" in p.parts:
        return "benchmark"
    if "tests" in p.parts or p.name.startswith("test_"):
        return "test"
    if p.suffix == ".json" and ("receipt" in p.stem or "manifest" in p.stem):
        return "evidence"
    if p.name in {"package-lock.json", "requirements.txt", "cargo.lock"}:
        return "dependency"
    if p.suffix in {".yaml", ".yml", ".toml", ".ini"} or p.name.startswith(".git"):
        return "configuration"
    if p.suffix in {".py", ".js", ".mjs", ".ts", ".tsx", ".ps1", ".sh"}:
        return "tool"
    return "file"


def snapshot(repo):
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args])
    tree = git("rev-parse", "HEAD^{tree}").decode().strip()
    rows = []
    for line in git("ls-tree", "-rz", tree).split(b"\0"):
        if line:
            meta, path = line.split(b"\t", 1)
            name = path.decode("utf8", "surrogateescape")
            rows.append(dict(id=name, digest=meta.split()[2].decode(),
                             kind=classify(name), reason="git path rule"))
    return tree, rows


def organize(rows):
    groups, copies, alerts = defaultdict(list), defaultdict(list), []
    by_id = {}
    for row in rows:
        key = row["id"]
        if not isinstance(key, str) or not key or key in by_id or row["kind"] not in KINDS:
            raise ValueError("Expected unique resource ID and supported kind")
        deps = row.get("depends", [])
        if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
            raise ValueError("Expected dependency IDs")
        by_id[key] = row
        groups[row["kind"]].append(key)
        if row.get("digest"):
            copies[row["digest"]].append(key)
    for key, row in by_id.items():
        for dep in row.get("depends", []):
            if dep not in by_id:
                alerts.append([key, "missing dependency", dep])
        if row.get("replaced_by"):
            alerts.append([key, "superseded", row["replaced_by"]])
    return dict(contract="kosmos/v1", resources=by_id,
                groups={k: sorted(v) for k, v in groups.items()},
                duplicates=sorted(sorted(v) for v in copies.values() if len(v)>1),
                attention=sorted(alerts))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo")
    p.add_argument("--records", help="Additional resource records as a JSON array")
    p.add_argument("--db", help="Also index Cortex findings and publish a Synapse snapshot handle")
    args = p.parse_args()
    tree, rows = snapshot(args.repo)
    if args.records:
        with open(args.records, encoding="utf8") as f:
            rows.extend(json.load(f))
    if args.db:
        with sqlite3.connect(args.db) as db:
            cortex.initialize(db)
            for (h,) in db.execute("SELECT handle FROM findings ORDER BY handle"):
                item = cortex.read(db, h)
                rows.append(dict(id="cortex:"+h, kind="finding", reason=item["status"],
                                 replaced_by=item["replaced_by"]))
            catalog = dict(organize(rows), tree=tree)
            print(json.dumps(dict(handle=synapse.put(db, catalog), tree=tree)))
    else:
        print(json.dumps(dict(organize(rows), tree=tree)))


if __name__ == "__main__":
    main()
