"""Read current Cortex findings from granted projects without writing to the database.

Findings outside the grant are treated as if they do not exist. Filtering results is
not enough, because corrections link findings and copy tags between projects.
"""
from contextlib import closing
from graphlib import TopologicalSorter
import json
from pathlib import Path
import sqlite3

import cortex
import synapse

MAX_HITS = 5
LEAD = 120


def granted(db, projects):
    """Return {handle: (finding, saved, replaced_by)} without any trace of other findings."""
    rows = {handle: (json.loads(payload), saved, successor) for handle, payload, saved, successor in db.execute(
        "SELECT a.handle, a.payload, f.saved, f.replaced_by FROM artifacts a JOIN findings f USING (handle)")}
    newest_first = [h for h in TopologicalSorter(
        {h: [row[2]] if row[2] else [] for h, row in rows.items()}).static_order() if h in rows]
    # Showing a finding without its hidden correction would make it look current.
    shown = set()
    for handle in newest_first:
        finding, _, successor = rows[handle]
        if finding["project"] in projects and (not successor or successor in shown):
            shown.add(handle)
    # Corrections copy tags forward, so remove every tag that a hidden ancestor has.
    inherited = {}
    result = {}
    for handle in reversed(newest_first):
        finding, saved, successor = rows[handle]
        hidden = inherited.get(handle, set())
        if handle in shown:
            kept = {"tags": [t for t in finding.get("tags", []) if t not in hidden],
                    "supersedes": [h for h in finding.get("supersedes", []) if h in shown]}
            finding = {k: kept.get(k, v) for k, v in finding.items() if kept.get(k, True)}
            result[handle] = finding, saved, successor
        else:
            hidden = hidden.union(finding.get("tags", []))
        if successor:
            inherited.setdefault(successor, set()).update(hidden)
    return result


def find(db, projects, query):
    # Search a copy that never held a hidden finding, so nothing hidden can affect a match.
    with closing(sqlite3.connect(":memory:")) as view:
        cortex.initialize(view)
        rows = granted(db, projects).items()
        view.executemany("INSERT INTO artifacts VALUES (?,?)", [(h, synapse.canonical(r[0])) for h, r in rows])
        view.executemany("INSERT INTO findings VALUES (?,?,?)", [(h, r[1], r[2]) for h, r in rows])
        hits = cortex.search(view, query, limit=None)
    return {"hits": [{"handle": h["handle"], "project": h["project"], "status": h["status"],
                      "lead": h["claim"][:LEAD]} for h in hits[:MAX_HITS]],
            "more": max(0, len(hits) - MAX_HITS)}


def read(db, projects, handle):
    row = granted(db, projects).get(handle)
    if not row:
        raise ValueError("Unknown handle")
    cortex.read(db, handle)  # Check the stored record, because the copy can leave out hidden links and tags.
    return {**row[0], "replaced_by": row[2]}


def respond(request):
    path = Path(request["db"]).resolve()
    with path.open("rb") as file:
        # Even a read-only connection creates files beside a WAL database.
        if 2 in file.read(20)[18:]:
            raise ValueError("Cortex uses WAL mode, so it cannot be read without writing files")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        run = {"find": find, "read": read}[request["action"]]
        return run(db, set(request["projects"]), request["value"])
