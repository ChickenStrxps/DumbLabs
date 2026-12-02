"""Share Git source evidence across workers. Run python synapse.py --help."""
import argparse
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import sys
import time

CONTRACT = "literal-lines/v1"
LEASE_SECONDS = 120
MAX_BLOB = 2 * 1024 * 1024


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def source(path=None):
    """Read text from a file, or from standard input. Windows PowerShell's > writes UTF-16."""
    data = Path(path).read_bytes() if path else sys.stdin.buffer.read()
    return data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")


def digest(obj):
    return hashlib.sha256(canonical(obj).encode("ascii")).hexdigest()


def git(repo, *args):
    return subprocess.run(["git", "--no-replace-objects", "-C", str(repo), *args],
                          check=True, capture_output=True, timeout=20).stdout


def request(repo, ref, path, literal):
    if ref != "HEAD" and not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", ref):
        raise ValueError("Use HEAD or a full immutable Git object ID")
    if (not path or len(path) > 512 or any(p in ("", ".", "..") for p in path.split("/"))
            or not path.isprintable() or "\\" in path or ":" in path):
        raise ValueError("Expected a relative Git path")
    if not literal or len(literal) > 256 or not literal.isprintable():
        raise ValueError("Expected a printable single-line literal")
    tree = git(repo, "rev-parse", "--verify", ref + "^{tree}").decode().strip()
    return {"contract": CONTRACT, "tree": tree, "path": path, "literal": literal}


def investigate(repo, query):
    path = query["path"]
    entry = git(repo, "--literal-pathspecs", "ls-tree", "-z", query["tree"], "--", path)
    meta, _, actual = entry.partition(b"\t")
    if actual != path.encode() + b"\0" or meta.split()[:2] not in (
            [b"100644", b"blob"], [b"100755", b"blob"]):
        raise ValueError("Expected a regular file at the pinned tree")
    oid = meta.split()[2].decode("ascii")
    if int(git(repo, "cat-file", "-s", oid)) > MAX_BLOB:
        raise ValueError("Source exceeds the packet byte budget")
    source = git(repo, "cat-file", "blob", oid)
    lines = [n for n, line in enumerate(source.decode("utf-8").split("\n"), 1)
             if query["literal"] in line]
    return {**query, "blob": oid, "lines": lines}


SCHEMA = (
    "CREATE TABLE IF NOT EXISTS packets "
    "(task TEXT PRIMARY KEY, query TEXT NOT NULL, owner TEXT NOT NULL, token TEXT NOT NULL, "
    "expires REAL NOT NULL, state TEXT NOT NULL, handle TEXT)",
    "CREATE TABLE IF NOT EXISTS artifacts (handle TEXT PRIMARY KEY, payload TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS failures (task TEXT NOT NULL, handle TEXT NOT NULL, "
    "PRIMARY KEY(task,handle))",
)


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize(db):
    with transaction(db):
        for statement in SCHEMA:
            db.execute(statement)


def put(db, obj):
    handle = digest(obj)
    db.execute("INSERT OR IGNORE INTO artifacts VALUES (?,?)", (handle, canonical(obj)))
    return handle


def event(db, resource, kind, objective, previous, evidence):
    """Append a content-addressed observation within the caller's transaction."""
    dependencies = list(dict.fromkeys([resource, objective, *([previous] if previous else []), *evidence]))
    for handle in dependencies:
        if not db.execute("SELECT 1 FROM artifacts WHERE handle=?", (handle,)).fetchone():
            raise ValueError("Unknown event dependency")
    return put(db, dict(contract="synapse.event/v1", resource=resource, kind=kind,
                        objective=objective, previous=previous, depends=dependencies))


def artifact(db, handle, tree):
    row = db.execute("SELECT payload FROM artifacts WHERE handle=?", (handle,)).fetchone()
    if not row:
        raise ValueError("Unknown artifact")
    payload = json.loads(row[0])
    if digest(payload) != handle or payload["tree"] != tree:
        raise ValueError("Artifact digest or requested tree differs")
    return payload


def claim(db, query, worker):
    if not worker or not worker.isprintable() or len(worker) > 128:
        raise ValueError("Expected a worker or thread identifier")
    task = digest(query)
    with transaction(db):
        now = time.time()
        row = db.execute("SELECT owner,token,expires,state,handle FROM packets WHERE task=?",
                         (task,)).fetchone()
        failed = [r[0] for r in db.execute("SELECT handle FROM failures WHERE task=? "
                                            "ORDER BY handle", (task,))]
        packet = {"task": task, **query, "budget_bytes": MAX_BLOB, "failed": failed}
        if row and row[3] == "ready":
            artifact(db, row[4], query["tree"])
            return {**packet, "state": "ready", "owner": row[0], "handle": row[4]}
        if row and row[3] in ("owned", "working") and row[2] > now:
            return {**packet, "state": "waiting", "owner": row[0], "expires": row[2]}
        token = secrets.token_hex(24)
        db.execute("INSERT OR REPLACE INTO packets VALUES (?,?,?,?,?,'owned',NULL)",
                   (task, canonical(query), worker, token, now + LEASE_SECONDS))
        return {**packet, "state": "owned", "owner": worker, "token": token}


def owner_row(db, task, token):
    row = db.execute("SELECT query,token,expires,state,handle FROM packets WHERE task=?",
                     (task,)).fetchone()
    if not row or not secrets.compare_digest(row[1], token):
        raise ValueError("Claim has been superseded")
    if row[3] != "ready" and (row[3] not in ("owned", "working") or row[2] <= time.time()):
        raise ValueError("Claim is inactive")
    return row


def deliver(db, repo, task, token):
    with transaction(db):
        row = owner_row(db, task, token)
        query = json.loads(row[0])
        if row[3] == "ready":
            artifact(db, row[4], query["tree"])
            return row[4]
        if row[3] == "working":
            raise ValueError("Investigation already running")
        db.execute("UPDATE packets SET state='working', expires=? WHERE task=?",
                   (time.time() + LEASE_SECONDS, task))
    try:
        evidence = investigate(repo, query)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        with transaction(db):
            current = owner_row(db, task, token)
            if current[3] != "ready":
                failure = put(db, {**query, "approach": CONTRACT, "error": type(exc).__name__,
                                   "reason": str(exc)[:200] if isinstance(exc, ValueError)
                                   and not isinstance(exc, UnicodeError) else "Source read failed"})
                db.execute("INSERT OR IGNORE INTO failures VALUES (?,?)", (task, failure))
                db.execute("UPDATE packets SET state='failed' WHERE task=?", (task,))
        raise
    with transaction(db):
        owner_row(db, task, token)
        handle = put(db, evidence)
        db.execute("UPDATE packets SET state='ready',handle=? WHERE task=?", (handle, task))
        return handle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="Shared local SQLite file")
    sub = parser.add_subparsers(dest="action", required=True)
    ask = sub.add_parser("claim", help="Claim a question or obtain its existing evidence handle")
    ask.add_argument("--worker", required=True)
    ask.add_argument("--tree", default="HEAD")
    ask.add_argument("--repo", required=True, type=Path)
    ask.add_argument("--path", required=True)
    ask.add_argument("--literal", required=True)
    run = sub.add_parser("deliver", help="Run the owned investigation at its pinned tree")
    run.add_argument("--repo", required=True, type=Path)
    run.add_argument("--task", required=True)
    run.add_argument("--token", required=True)
    read = sub.add_parser("read", help="Expand a handle for a specific immutable tree")
    read.add_argument("--handle", required=True)
    read.add_argument("--tree", required=True)
    args = parser.parse_args()
    import pulse  # pulse imports this file.
    pulse.start("Synapse", args.action, getattr(args, "repo", None))
    with closing(sqlite3.connect(args.db, timeout=15)) as db:
        initialize(db)
        if args.action == "claim":
            query = request(args.repo, args.tree, args.path, args.literal)
            return claim(db, query, args.worker)
        if args.action == "deliver":
            return {"handle": deliver(db, args.repo, args.task, args.token)}
        return artifact(db, args.handle, args.tree)


if __name__ == "__main__":
    import pulse
    try:
        print(canonical(pulse.call(main)))
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
