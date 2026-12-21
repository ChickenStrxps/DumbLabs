"""Save findings and find them again. Run python cortex.py --help.

save reads one finding as JSON from standard input:
  {"project": "...", "claim": "...", "status": "proven", "evidence": ["..."],
   "next": "...", "tags": ["..."], "supersedes": ["HANDLE"]}
status is proven, observed, candidate, rejected or open.
next, tags and supersedes are optional. Every status except open needs evidence.
find also returns experiments that evolve.py saved in the same database.
misses lists searches that still find nothing, as failures for Evolution to fix.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

import synapse

CONTRACT = "cortex/v1"
STATUSES = ("proven", "observed", "candidate", "rejected", "open")
FIELDS = {"project", "claim", "status", "evidence", "next", "tags", "supersedes", "source_sha256"}
MAX_BYTES = 8 * 1024
DEFAULT_DB = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "DumbLabs/Cortex/cortex.sqlite"
# Without this, "how do I..." matches every finding and no search is ever recorded as a miss.
FILLER = set("a about an and any are as at be been best but by can could did do does for from get had has have how i if in "
             "into is it its me my no not of on or our should so some than that the their them then there these this to up "
             "was way we were what when where which who why will with would you your".split())
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS findings (handle TEXT PRIMARY KEY, saved REAL NOT NULL, replaced_by TEXT)",
    "CREATE TABLE IF NOT EXISTS searches (query TEXT PRIMARY KEY, count INTEGER NOT NULL, last REAL NOT NULL)",
)


def initialize(db):
    synapse.initialize(db)
    with synapse.transaction(db):
        for statement in SCHEMA:
            db.execute(statement)


def words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def check(finding):
    if not isinstance(finding, dict) or set(finding) - FIELDS:
        raise ValueError("Expected one finding with only these fields: " + ", ".join(sorted(FIELDS)))
    for field in ("project", "claim"):
        if not isinstance(finding.get(field), str) or not finding[field].strip():
            raise ValueError("Missing " + field)
    if finding.get("status") not in STATUSES:
        raise ValueError("Expected a status: " + ", ".join(STATUSES))
    if not isinstance(finding.get("next", ""), str):
        raise ValueError("Expected text for next")
    for field in ("evidence", "tags", "supersedes"):
        value = finding.get(field, [])
        if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
            raise ValueError("Expected a list of text for " + field)
    if finding["status"] != "open" and not finding.get("evidence"):
        raise ValueError("Every status except open needs evidence")
    if len(synapse.canonical(finding)) > MAX_BYTES:
        raise ValueError("Finding is too long. Save a summary and cite the full record as evidence.")


def save(db, finding):
    check(finding)
    with synapse.transaction(db):
        original = synapse.digest({**finding, "contract": CONTRACT})
        if db.execute("SELECT 1 FROM findings WHERE handle=?", (original,)).fetchone():
            return {"handle": original, "saved": False}
        tags = list(finding.get("tags", []))
        replaced = []
        for old in finding.get("supersedes", []):
            row = db.execute("SELECT payload, replaced_by FROM artifacts JOIN findings USING (handle) WHERE handle=?", (old,)).fetchone()
            if not row:
                raise ValueError("Unknown finding in supersedes")
            if row[1]:
                replaced.append(row[1])
            # Keep the old tags so searches that found the old finding still work.
            tags += [tag for tag in json.loads(row[0]).get("tags", []) if tag not in tags]
        if tags:
            finding = {**finding, "tags": tags}
            check(finding)
        handle = synapse.put(db, {**finding, "contract": CONTRACT})
        new = db.execute("INSERT OR IGNORE INTO findings VALUES (?,?,NULL)", (handle, time.time())).rowcount
        if not new:
            return {"handle": handle, "saved": False}
        if replaced:
            raise ValueError("Predecessor already replaced by " + ", ".join(replaced))
        for old in finding.get("supersedes", []):
            db.execute("UPDATE findings SET replaced_by=? WHERE handle=?", (handle, old))
    return {"handle": handle, "saved": bool(new)}


def read(db, handle):
    # A unique prefix (as find and save results are often quoted, e.g. "c69e08b1...") also works.
    handle = handle.rstrip(".…").lower()
    rows = db.execute("SELECT handle FROM artifacts WHERE handle LIKE ? LIMIT 2", (handle + "%",)).fetchall() if len(handle) >= 6 else []
    if len(rows) > 1:
        raise ValueError("Handle prefix matches more than one record; give more characters")
    if not rows:
        raise ValueError("Unknown handle")
    handle = rows[0][0]
    row = db.execute("SELECT payload FROM artifacts WHERE handle=?", (handle,)).fetchone()
    payload = json.loads(row[0])
    if synapse.digest(payload) != handle:
        raise ValueError("Saved record does not match its handle")
    replaced = db.execute("SELECT replaced_by FROM findings WHERE handle=?", (handle,)).fetchone()
    return {**payload, "replaced_by": replaced[0] if replaced else None}


def documents(db):
    rows = db.execute("SELECT a.handle, a.payload, f.saved, f.replaced_by FROM artifacts a "
                      "LEFT JOIN findings f ON f.handle=a.handle").fetchall()
    # Older corrections did not copy tags. Index their ancestors without rewriting content-addressed payloads.
    inherited = {}
    successors = {h: successor for h, _, _, successor in rows if successor}
    for ancestor, payload, _, successor in rows:
        if successor:
            path = [ancestor]
            while successor in successors:
                path.append(successor)
                successor = successors[successor]
            for visited in path:
                successors[visited] = successor
            inherited.setdefault(successor, set()).update(json.loads(payload).get("tags", []))
    for handle, payload, saved, replaced in rows:
        if replaced:
            continue
        card = json.loads(payload)
        if card.get("contract") not in (CONTRACT, "evolution/v1"):
            continue
        if card["contract"] == CONTRACT:
            text = " ".join([card["project"], card["claim"], card.get("next", ""), *card.get("tags", []), *inherited.get(handle, ())])
            brief = {"project": card["project"], "claim": card["claim"], "status": card["status"]}
            if card.get("next"):
                brief["next"] = card["next"]
        else:
            text = " ".join([card["target"], card["change"], card["metric"]])
            brief = {"experiment": card["change"], "target": card["target"], "status": card["decision"]}
        yield handle, brief, saved or 0, words(text)


def search(db, query, limit=10):
    """Rank current records by matching words. Require both terms for two-word queries and two matches for longer queries."""
    wanted = words(query) - FILLER
    if not wanted:
        raise ValueError("Expected at least one search word besides filler such as how, the or best")
    needed = min(2, len(wanted))
    hits = []
    for handle, brief, saved, tokens in documents(db):
        score = len(wanted & tokens)
        if score >= needed:
            hits.append((score, saved or 0, handle, brief))
    hits.sort(key=lambda h: (-h[0], -h[1], h[2]))
    return [{"handle": h[2], **h[3]} for h in hits[:limit]]


def find(db, query, limit=10):
    hits = search(db, query, limit)
    if not hits:
        with synapse.transaction(db):
            db.execute("INSERT INTO searches VALUES (?,1,?) ON CONFLICT(query) DO UPDATE SET "
                       "count=count+1, last=excluded.last", (" ".join(sorted(words(query) - FILLER)), time.time()))
    return {"hits": hits}


def misses(db):
    rows = db.execute("SELECT query, count FROM searches ORDER BY count DESC, last DESC").fetchall()
    return {"misses": [{"query": q, "count": n} for q, n in rows if not search(db, q, 1)][:20]}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="Default: %(default)s")
    sub = parser.add_subparsers(dest="action", required=True)
    saving = sub.add_parser("save", help="Save one finding from a file or standard input", description=__doc__,
                   formatter_class=argparse.RawDescriptionHelpFormatter)
    saving.add_argument("file", nargs="?")
    lookup = sub.add_parser("find", help="Search current findings and experiments")
    for command in (saving, lookup):
        command.add_argument("--source", type=Path, help="Bind or restrict findings to this file's current bytes")
    lookup.add_argument("words", nargs="+")
    lookup.add_argument("--limit", type=int, choices=range(1, 11), default=10)
    sub.add_parser("read", help="Show one full record").add_argument("handle", help="Full handle or a unique prefix of 6+ characters")
    sub.add_parser("misses", help="List searches that still find nothing")
    args = parser.parse_args()
    import pulse  # Agent threads load this file without pulse, so import it only for the command line.
    pulse.start("Cortex", args.action)
    source = None
    if getattr(args, "source", None) is not None:
        import hashlib
        with args.source.open("rb") as stream:
            source = hashlib.file_digest(stream, "sha256").hexdigest()
        # A bounded lookup is complete on its own. Keep recording, omit circuit prompts.
        if not os.environ.get("DARVIS_INSTANCE"):
            pulse.show_next = False
    args.db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(args.db, timeout=15)) as db:
        initialize(db)
        if args.action == "save":
            finding = json.loads(synapse.source(args.file))
            if isinstance(finding, dict):
                if "source_sha256" in finding:
                    raise ValueError("Supply --source instead of a digest")
                if source:
                    finding["source_sha256"] = source
            return save(db, finding)
        if args.action == "find":
            query = " ".join(args.words)
            if source:
                # Filter before applying the limit. Never open a path from a saved record.
                hits = []
                excluded = 0
                for hit in search(db, query, limit=None):
                    if read(db, hit["handle"]).get("source_sha256") != source:
                        excluded += 1
                        continue
                    hits.append(hit)
                    if len(hits) == args.limit:
                        break
                return {"hits": hits, "excluded": excluded}
            return find(db, query, args.limit)
        if args.action == "read":
            return read(db, args.handle)
        return misses(db)


if __name__ == "__main__":
    import pulse
    try:
        print(synapse.canonical(pulse.call(main)))
    except (ValueError, OSError, sqlite3.Error) as error:
        raise SystemExit(str(error))
