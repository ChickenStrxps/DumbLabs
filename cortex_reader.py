"""Read current Cortex findings from granted projects without writing to the database."""
from contextlib import closing
from pathlib import Path
import sqlite3

import cortex

MAX_HITS = 5
LEAD = 120


def find(db, projects, query):
    hits = [h for h in cortex.search(db, query, limit=None) if h.get("project") in projects]
    return {"hits": [{"handle": h["handle"], "project": h["project"], "status": h["status"],
                      "lead": h["claim"][:LEAD]} for h in hits[:MAX_HITS]],
            "more": max(0, len(hits) - MAX_HITS)}


def read(db, projects, handle):
    finding = cortex.read(db, handle)
    if finding["contract"] != cortex.CONTRACT or finding["project"] not in projects:
        raise ValueError("Unknown handle")
    return finding


def respond(request):
    path = Path(request["db"]).resolve()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        run = {"find": find, "read": read}[request["action"]]
        return run(db, set(request["projects"]), request["value"])
