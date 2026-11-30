"""Inspect the Ascension roadmap or initialize a task against a committed repository."""
import argparse
from graphlib import TopologicalSorter
from html import escape
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import cortex
import synapse

ROOT = Path(__file__).resolve().parent
REGISTRY = ROOT / "docs/ascension/registry.json"
STATES = ("Proposed", "Blocked", "Experimental", "Implemented", "Independently verified",
          "Integrated", "Released", "Regressed", "Superseded")


def git(repo, *args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", str(repo), *args],
                                   timeout=20)


def committed(repo, revision, paths):
    # Only declared evidence inputs are needed, even for large worktrees.
    if not paths:
        return {}
    raw = git(repo, "ls-tree", "-rz", revision, "--", *sorted(paths))
    return {path.decode(): meta.split()[2].decode() for meta, path in
            (item.split(b"\t", 1) for item in raw.split(b"\0") if item)}


def blobs(repo, paths):
    """Return the Git blob ID of each file as it is on disk."""
    found = [p for p in sorted(paths) if (Path(repo) / p).is_file()]
    return dict(zip(found, git(repo, "hash-object", "--", *found).decode().split())) if found else {}


def assess(repo, node, disk, head):
    """Return the highest state its evidence supports, up to the claimed state, and what to recheck."""
    claim = node.get("state")
    if claim not in STATES:
        raise ValueError(f"{node['id']} needs a state: " + ", ".join(STATES))
    if claim in ("Blocked", "Regressed", "Superseded"):
        if not node.get("reason"):
            raise ValueError(f"{node['id']} needs a reason for {claim}")
        return claim, []
    if claim == "Proposed":
        return claim, []
    paths = node.get("paths")
    if not paths:
        raise ValueError(f"{node['id']} needs paths for {claim}")
    missing = [p for p in paths if p not in disk]
    if missing:
        return "Proposed", missing
    if claim in ("Experimental", "Implemented"):
        return claim, []
    # A review covers the exact bytes the reviewer saw.
    review = node.get("review", {})
    stale = [p for p in paths if not review.get("by") or review.get("blobs", {}).get(p) != disk[p]]
    if stale:
        return "Implemented", stale
    if claim == "Independently verified":
        return claim, []
    local = [p for p in paths if disk[p] != head.get(p)]
    if local or not node.get("integration"):
        return "Independently verified", local
    if claim == "Integrated":
        return claim, []
    tag = node.get("release")
    if not tag or not git(repo, "tag", "--list", tag).strip():
        return "Integrated", []
    released = committed(repo, "refs/tags/" + tag, paths)
    changed = [p for p in paths if released.get(p) != disk[p]]
    return ("Integrated", changed) if changed else (claim, [])


def roadmap(repo=ROOT, registry=REGISTRY):
    spec = json.loads(registry.read_text(encoding="utf8"))
    nodes = spec["regions"] + spec["delivery"]
    graph = {r["id"]: set(r["requires"]) for r in nodes}
    if len(graph) != len(nodes) or any(deps - graph.keys() for deps in graph.values()):
        raise ValueError("Duplicate or unknown roadmap dependency")
    order = tuple(TopologicalSorter(graph).static_order())
    paths = {p for r in nodes for p in [*r.get("baseline_paths", []), *r.get("paths", [])]}
    rev = git(repo, "rev-parse", "HEAD").decode().strip()
    original = committed(repo, spec["baseline"], paths)
    head = committed(repo, rev, paths)
    disk = blobs(repo, paths)
    descendants = {key: set() for key in graph}
    for key in reversed(order):
        for dep in graph[key]:
            descendants[dep].update({key}, descendants[key])
    rows = []
    for node in nodes:
        changed = [p for p in node.get("baseline_paths", []) if p not in original or original[p] != disk.get(p)]
        used = sorted({*node.get("baseline_paths", []), *node.get("paths", [])})
        state, recheck = assess(repo, node, disk, head)
        rows.append({**node, "claimed_state": node["state"], "state": state, "recheck": recheck,
                     "baseline_drift": changed, "uncommitted": [p for p in used if disk.get(p) != head.get(p)],
                     "downstream_milestones": len(descendants[node["id"]])})
    rows.sort(key=lambda r: (bool(r["requires"]), -r["downstream_milestones"], r["id"]))
    return {"contract": "odyssey.roadmap/v2", "source_commit": rev,
            "baseline_commit": spec["baseline"], "registry_digest": synapse.digest(spec),
            "relationships": spec["relationships"], "items": rows}


def initialize(repo, objective, mode, database):
    if not objective.strip():
        raise ValueError("An objective is required")
    project = Path(git(repo, "rev-parse", "--show-toplevel").decode().strip())
    commit = git(project, "rev-parse", "HEAD").decode().strip()
    # Detect local work without transmitting filenames or remote URLs.
    dirty = bool(git(project, "--no-optional-locks", "status", "--porcelain=v1", "-uno"))
    found = []
    memory = "unavailable"
    if database.is_file():
        with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
            if cortex.words(objective) - cortex.FILLER:
                found = [r["handle"] for r in cortex.search(db, objective, limit=3)]
            memory = "searched"
    capabilities = json.loads((ROOT / "docs/capabilities.json").read_text(encoding="utf8"))
    regions = [item[0] for item in capabilities["systems"]]
    return {"contract": "darvis.task/v1", "project": project.name, "subject_commit": commit,
            "tracked_changes": dirty, "objective": objective, "mode": mode,
            "tool_checkout": git(ROOT, "rev-parse", "HEAD").decode().strip(),
            "distribution": "source checkout", "capability_index": regions,
            "cortex": {"state": memory, "handles": found},
            "limits": {"external_calls": 0, "automatic_mutations": 0},
            "constraints": "Use applicable project instructions and the original authorization.",
            "coordination": "A shared Synapse database must be selected for shared work.",
            "routing": "Unqualified routes abstain. Honor explicit model choices."}


def render(result):
    title = "Project Ascension roadmap"
    parts = ['<!doctype html><html lang="en"><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             '<title>' + title + '</title><style>body{font:1rem/1.55 system-ui;max-width:65rem;'
             'margin:auto;padding:2rem}details{border-top:1px solid #aaa;padding:.65rem 0}'
             'summary{cursor:pointer;font-weight:600}code{overflow-wrap:anywhere}</style><main>',
             '<h1>' + title + '</h1><p>States and next acceptance checks at <code>' +
             escape(result["source_commit"][:12]) + '</code>. Expand a milestone to inspect its scope.</p>']
    for node in result["items"]:
        deps = ", ".join(node["requires"]) or "None"
        parts.extend(["<details><summary>", escape(node["id"]), " · ",
                      escape(node.get("branch", "Delivery")), " · ", escape(node["state"]), "</summary><p>",
                      escape(node["acceptance"]), "</p><p>Prerequisite milestones · ",
                      escape(deps), "</p>"])
        if node.get("existing"):
            parts.extend(["<p>Baseline scope · ", escape(node["existing"]), "</p>"])
        if node.get("reason"):
            parts.append("<p>Reason · " + escape(node["reason"]) + "</p>")
        if node["recheck"]:
            parts.append("<p>" + escape(node["claimed_state"]) + " needs a recheck · " +
                         escape(", ".join(node["recheck"])) + "</p>")
        if node["uncommitted"]:
            parts.append("<p>Not committed · " + escape(", ".join(node["uncommitted"])) + "</p>")
        if node["baseline_drift"]:
            parts.append("<p>Recheck changed evidence · " + escape(", ".join(node["baseline_drift"])) + "</p>")
        if node.get("scope"):
            parts.append("<ul>" + "".join("<li>" + escape(item) + "</li>" for item in node["scope"]) + "</ul>")
        parts.append("</details>")
    return "".join(parts) + "</main></html>"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init")
    init.add_argument("--repo", required=True, type=Path)
    init.add_argument("--objective", required=True)
    init.add_argument("--mode", choices=["Stable", "Labs", "Council", "Audit"], default="Stable")
    init.add_argument("--db", type=Path, default=cortex.DEFAULT_DB)
    plan = commands.add_parser("roadmap")
    plan.add_argument("--region")
    plan.add_argument("--html", action="store_true")
    args = parser.parse_args()
    if args.action == "init":
        result = initialize(args.repo, args.objective, args.mode, args.db)
    else:
        result = roadmap()
        if args.region:
            result["items"] = [r for r in result["items"] if r["id"].casefold() == args.region.casefold()]
            if not result["items"]:
                parser.error("Unknown region or delivery milestone")
        if args.html:
            print(render(result))
            return
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, sqlite3.Error, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
