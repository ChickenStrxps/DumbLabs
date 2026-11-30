"""Budget SHA-256 input bytes across campaigns sharing one local SQLite ledger."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys

from synapse import transaction


def initialize(db):
    db.row_factory = sqlite3.Row
    with transaction(db):
        db.execute("""CREATE TABLE IF NOT EXISTS home_limits(
            project TEXT NOT NULL, campaign TEXT NOT NULL, ceiling INTEGER NOT NULL,
            PRIMARY KEY(project, campaign))""")
        db.execute("""CREATE TABLE IF NOT EXISTS home_work(
            id TEXT PRIMARY KEY, project TEXT NOT NULL, campaign TEXT NOT NULL,
            source TEXT NOT NULL, maximum INTEGER NOT NULL, state TEXT NOT NULL,
            charged INTEGER NOT NULL, measured INTEGER, digest TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS home_scope ON home_work(project, campaign)")


def count(value):
    if type(value) is not int or not 0 <= value <= 2**63 - 1:
        raise ValueError("Byte count must be a nonnegative SQLite integer")
    return value


def hierarchy(project, campaign):
    if not all(isinstance(v, str) and v.strip() for v in (project, campaign)):
        raise ValueError("Project and campaign names are required")
    return (("", ""), (project, ""), (project, campaign))


def configure(db, project, campaign, ecosystem_bytes, project_bytes, campaign_bytes):
    with transaction(db):
        for scope, ceiling in zip(hierarchy(project, campaign),
                                  map(count, (ecosystem_bytes, project_bytes, campaign_bytes))):
            row = db.execute("SELECT ceiling FROM home_limits WHERE project=? AND campaign=?", scope).fetchone()
            if row is None:
                db.execute("INSERT INTO home_limits VALUES(?,?,?)", (*scope, ceiling))
            elif row[0] != ceiling:
                raise ValueError("Existing ceiling differs; configure with its original value")
    return balances(db, project, campaign)


def balances(db, project, campaign):
    result = []
    for scope in hierarchy(project, campaign):
        limit = db.execute("SELECT ceiling FROM home_limits WHERE project=? AND campaign=?", scope).fetchone()
        if limit is None:
            raise ValueError("Configure all three ceilings before reserving")
        used = db.execute("""SELECT COALESCE(SUM(charged), 0) FROM home_work
                             WHERE (project=? OR ?='') AND (campaign=? OR ?='')""",
                          (scope[0], scope[0], scope[1], scope[1])).fetchone()[0]
        result.append(dict(project=scope[0], campaign=scope[1], ceiling=limit[0], available=limit[0]-used))
    return result


def receipt(db, key):
    row = db.execute("SELECT * FROM home_work WHERE id=?", (key,)).fetchone()
    if row is None:
        raise ValueError("Unknown reservation")
    return {**dict(row), "unit": "sha256-input-bytes", "currency_cost": None}


def reserve(db, key, project, campaign, source, maximum):
    maximum = count(maximum)
    if not key.strip():
        raise ValueError("A request id is required")
    source = str(Path(source).resolve())
    with transaction(db):
        existing = db.execute("SELECT project,campaign,source,maximum FROM home_work WHERE id=?", (key,)).fetchone()
        args = (project, campaign, source, maximum)
        if existing is not None:
            if tuple(existing) != args:
                raise ValueError("Request id already binds different work")
        else:
            for scope in balances(db, project, campaign):
                if maximum > scope["available"]:
                    raise ValueError("Insufficient byte allowance")
            db.execute("INSERT INTO home_work VALUES(?,?,?,?,?,'reserved',?,NULL,NULL)", (key, *args, maximum))
        return receipt(db, key)


def cancel(db, key):
    with transaction(db):
        item = receipt(db, key)
        if item["state"] == "reserved":
            db.execute("UPDATE home_work SET state='cancelled', charged=0, measured=0 WHERE id=?", (key,))
        elif item["state"] != "cancelled":
            raise ValueError("Only unstarted work can be cancelled")
        return receipt(db, key)


def run(db, key):
    with transaction(db):
        item = receipt(db, key)
        if item["state"] != "reserved":
            return item
        db.execute("UPDATE home_work SET state='running' WHERE id=?", (key,))
    # A crash after this commit leaves the full reservation charged. Retrying
    # cannot repeat potentially completed work or release unmeasured spend.
    digest = hashlib.sha256()
    measured = 0
    try:
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(item["source"], flags), "rb", buffering=0) as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise ValueError("Expected a regular file")
            while measured < item["maximum"]:
                chunk = source.read(min(65536, item["maximum"]-measured))
                if not chunk:
                    break
                digest.update(chunk)
                measured += len(chunk)
    except (OSError, ValueError):
        with transaction(db):
            db.execute("""UPDATE home_work SET state='failed', charged=?, measured=? WHERE id=?""",
                       (measured, measured, key))
        raise
    with transaction(db):
        db.execute("""UPDATE home_work SET state='finished', charged=?, measured=?, digest=? WHERE id=?""",
                   (measured, measured, digest.hexdigest(), key))
        return receipt(db, key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True)
    subs = parser.add_subparsers(dest="op", required=True)
    config = subs.add_parser("configure")
    balance = subs.add_parser("balance")
    request = subs.add_parser("reserve")
    for command in (config, balance, request):
        command.add_argument("project")
        command.add_argument("campaign")
    for name in ("ecosystem_bytes", "project_bytes", "campaign_bytes"):
        config.add_argument(name, type=int)
    request.add_argument("id")
    request.add_argument("file")
    request.add_argument("maximum", type=int)
    for name in ("run", "cancel", "status"):
        subs.add_parser(name).add_argument("id")
    args = parser.parse_args()
    try:
        with closing(sqlite3.connect(args.db, timeout=15)) as db:
            initialize(db)
            if args.op == "configure":
                result = configure(db, args.project, args.campaign, args.ecosystem_bytes,
                                   args.project_bytes, args.campaign_bytes)
            elif args.op == "reserve":
                result = reserve(db, args.id, args.project, args.campaign, args.file, args.maximum)
            elif args.op == "balance":
                with transaction(db):
                    result = balances(db, args.project, args.campaign)
            else:
                result = {"run": run, "cancel": cancel, "status": receipt}[args.op](db, args.id)
            print(json.dumps(result))
            return 0 if not isinstance(result, dict) or result["state"] != "failed" else 1
    except (ValueError, OSError, sqlite3.Error) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
