"""Inspect the Ascension roadmap or initialize a task against a committed repository."""
import argparse
from graphlib import TopologicalSorter
from html import escape
import json
import os
from pathlib import Path, PurePosixPath
import sqlite3
import subprocess
import sys

import cortex
import pulse
import synapse

ROOT = Path(__file__).resolve().parent
REGISTRY = ROOT / "docs/ascension/registry.json"
STATES = ("Proposed", "Blocked", "Experimental", "Implemented", "Independently verified",
          "Integrated", "Released", "Regressed", "Superseded")
MET = ("Implemented", "Independently verified", "Integrated", "Released")


def git(repo, *args):
    # Inherited settings such as GIT_DIR can point Git at another repository.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    return subprocess.check_output(["git", "--no-replace-objects", "--literal-pathspecs", "-C", str(repo), *args],
                                   timeout=20, env=env)


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def is_inside(path):
    """Accept only a plain path inside the repository, written the way Git lists it."""
    parts = PurePosixPath(path).parts
    return (len(path) < 4096  # A longer path can fail the whole Git command.
            and path == "/".join(parts) and not {"", "..", "/"} & set(parts)
            and ".git" not in [part.lower() for part in parts]  # Windows ignores case.
            and not any(c in "\\:*?\0" or "\ud800" <= c <= "\udfff" for c in path) and bool(parts))


def committed(repo, revision, paths):
    # Only declared evidence inputs are needed, even for large worktrees.
    paths = [p for p in paths if is_inside(p)]
    if not paths:
        return {}
    raw = git(repo, "ls-tree", "-rz", revision, "--", *sorted(paths))
    return {path.decode(): meta.split()[2].decode() for meta, path in
            (item.split(b"\t", 1) for item in raw.split(b"\0") if item)}


def is_exact(repo, path):
    """Accept only a file whose real location is exactly this path, with no link on the way."""
    # Windows opens one file under several names, such as BASE.py, base.py. and GIT~1/HEAD.
    try:
        real = os.path.realpath(os.path.join(repo, path), strict=True)
        return real == os.path.join(os.path.realpath(repo, strict=True), *path.split("/")) and os.path.isfile(real)
    except (OSError, ValueError):
        return False


def blobs(repo, paths):
    """Return the Git blob ID of each file as it is on disk."""
    found = [p for p in sorted(paths) if is_inside(p) and is_exact(repo, p)]
    if not found:
        return {}
    try:
        return dict(zip(found, git(repo, "hash-object", "--", *found).decode().split()))
    except subprocess.CalledProcessError:
        # One unreadable file fails the whole batch, so leave out only that file.
        return {} if len(found) == 1 else {k: v for p in found for k, v in blobs(repo, [p]).items()}


def tagged(repo, name):
    """Return the commit of the tag with exactly this name."""
    # Compare names here. Git would accept v1~1, and on Windows it would accept V1 for v1.
    # Text that is not valid UTF-8 becomes ?, which no tag name can contain.
    if not is_text(name) or ("refs/tags/" + name).encode(errors="replace") not in git(
            repo, "for-each-ref", "--format=%(refname)", "refs/tags").splitlines():
        return None
    try:
        return git(repo, "rev-parse", "--verify", "--quiet", "refs/tags/" + name + "^{commit}").decode().strip()
    except subprocess.CalledProcessError:
        return None


def assess(repo, node, disk, head):
    """Return the highest state its evidence supports, up to the claimed state, and what to recheck."""
    claim = node.get("state")
    if claim not in STATES:
        raise ValueError(f"{node['id']} needs a state: " + ", ".join(STATES))
    if claim in ("Blocked", "Regressed", "Superseded"):
        if not is_text(node.get("reason")):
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
    review = node.get("review")
    seen = review.get("blobs") if isinstance(review, dict) and is_text(review.get("by")) else None
    stale = [p for p in paths if not isinstance(seen, dict) or seen.get(p) != disk[p]]
    if stale:
        return "Implemented", stale
    if claim == "Independently verified":
        return claim, []
    local = [p for p in paths if disk[p] != head.get(p)]
    if local or not is_text(node.get("integration")):
        return "Independently verified", local
    if claim == "Integrated":
        return claim, []
    release = tagged(repo, node.get("release"))
    if not release:
        return "Integrated", []
    released = committed(repo, release, paths)
    changed = [p for p in paths if released.get(p) != disk[p]]
    return ("Integrated", changed) if changed else (claim, [])


def roadmap(repo=ROOT, registry=REGISTRY):
    spec = json.loads(registry.read_text(encoding="utf8"))
    nodes = spec["regions"] + spec["delivery"]
    graph = {r["id"]: set(r["requires"]) for r in nodes}
    if len(graph) != len(nodes) or any(deps - graph.keys() for deps in graph.values()):
        raise ValueError("Duplicate or unknown roadmap dependency")
    order = tuple(TopologicalSorter(graph).static_order())
    for node in nodes:
        for field in ("baseline_paths", "paths"):
            value = node.get(field, [])
            if not isinstance(value, list) or not all(isinstance(p, str) for p in value):
                raise ValueError(f"{node['id']} needs a list of text for {field}")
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
    states = {row["id"]: row["state"] for row in rows}
    for row in rows:
        # A requirement does not change a state, but a weak one must be visible.
        row["unmet_requirements"] = [r for r in row["requires"] if states[r] not in MET]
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
                def search():
                    pulse.start("Cortex", "search")
                    return {"hits": cortex.search(db, objective, limit=3)}
                found = [r["handle"] for r in pulse.call(search)["hits"]]
            memory = "searched"
    capabilities = json.loads((ROOT / "docs/capabilities.json").read_text(encoding="utf8"))
    regions = [item[0] for item in capabilities["systems"]]
    return {"contract": "darvis.task/v2", "project": project.name, "subject_commit": commit,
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
        if node["unmet_requirements"]:
            parts.append("<p>Unmet requirements · " + escape(", ".join(node["unmet_requirements"])) + "</p>")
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
    init.add_argument("--mode", choices=["Stable", "Labs", "Council", "Audit", "Whole"], default="Stable")
    init.add_argument("--db", type=Path, default=cortex.DEFAULT_DB)
    init.add_argument("--parent", help="The instance that delegated this task")
    plan = commands.add_parser("roadmap")
    plan.add_argument("--region")
    plan.add_argument("--html", action="store_true")
    args = parser.parse_args()
    if args.action == "init":
        known = pulse.start("Odyssey", "init", args.repo, mode=args.mode, parent=args.parent)
        result = initialize(args.repo, args.objective, args.mode, args.db)
        result.update(instance=known and known["instance"], next=known and known["next"])
    else:
        pulse.start("Odyssey", "roadmap")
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
        pulse.call(main)
    except (ValueError, sqlite3.Error, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
    except (KeyError, TypeError, AttributeError) as exc:
        sys.exit("Invalid registry: " + repr(exc))
