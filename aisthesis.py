"""Deliver committed Sisyphus state changes to a local Synapse observation feed."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import campaign
import synapse


KINDS = ("start.running", "checkpoint.paused", "resume.running", "stop.stopped",
         "step.running", "step.complete", "step.failed", "step.exhausted")

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS aisthesis_grants(
        resource TEXT, kind TEXT, consumer TEXT, PRIMARY KEY(resource, kind, consumer))""",
    """CREATE TABLE IF NOT EXISTS aisthesis_pending(
        seq INTEGER PRIMARY KEY AUTOINCREMENT, consumer TEXT, resource TEXT, kind TEXT,
        event TEXT, UNIQUE(consumer, event))""",
    """CREATE INDEX IF NOT EXISTS aisthesis_consumer_queue ON aisthesis_pending(consumer, seq)""",
    """CREATE TABLE IF NOT EXISTS aisthesis_observations(
        seq INTEGER PRIMARY KEY, consumer TEXT, resource TEXT, event TEXT, observation TEXT,
        UNIQUE(consumer, event))""",
    """CREATE INDEX IF NOT EXISTS aisthesis_feed ON aisthesis_observations(consumer, seq)""",
    """CREATE TRIGGER IF NOT EXISTS aisthesis_campaign_head AFTER UPDATE OF head ON campaigns
       WHEN NEW.head != OLD.head AND EXISTS(SELECT 1 FROM aisthesis_grants WHERE resource=NEW.id)
       BEGIN
         INSERT OR IGNORE INTO aisthesis_pending(consumer, resource, kind, event)
         SELECT g.consumer, g.resource, g.kind, NEW.head FROM aisthesis_grants g
         JOIN artifacts a ON a.handle=NEW.head
         WHERE g.resource=NEW.id AND g.kind=json_extract(a.payload, '$.kind');
       END""",
)


def grant(db, consumer, resource, kinds):
    if not kinds or not set(kinds).issubset(KINDS):
        raise ValueError("Expected one or more supported campaign state changes")
    with synapse.transaction(db):
        campaign.status(db, resource)
        for statement in SCHEMA:
            db.execute(statement)
        db.executemany("INSERT OR IGNORE INTO aisthesis_grants VALUES (?,?,?)",
                       [(resource, kind, consumer) for kind in kinds])
    return {"consumer": consumer, "resource": resource, "subscribed": sorted(set(kinds))}


def revoke(db, consumer, resource):
    with synapse.transaction(db):
        db.execute("DELETE FROM aisthesis_grants WHERE consumer=? AND resource=?", (consumer, resource))
        removed = db.execute("DELETE FROM aisthesis_pending WHERE consumer=? AND resource=?",
                             (consumer, resource)).rowcount
    return {"discarded": removed}


def consume(db, consumer, limit=32):
    """Commit the normalized observation, feed entry and acknowledgment atomically."""
    if not 1 <= limit <= 128:
        raise ValueError("Expected a batch size from 1 to 128")
    with synapse.transaction(db):
        pending = db.execute(
            """SELECT p.seq, p.resource, p.kind, p.event FROM aisthesis_pending p
               JOIN aisthesis_grants g USING(consumer,resource,kind)
               WHERE p.consumer=? ORDER BY p.seq LIMIT ?""", (consumer, limit)).fetchall()
        delivered = []
        for seq, resource, kind, event in pending:
            source = campaign.get(db, event)
            if (source.get("contract"), source.get("resource"), source.get("kind")) != (
                    "synapse.event/v1", resource, kind):
                raise ValueError("Queued event differs from the committed evidence")
            observation = synapse.put(db, dict(contract="aisthesis.observation/v1", resource=resource,
                                               event=event, kind=kind, objective=source["objective"]))
            inserted = db.execute("INSERT INTO aisthesis_observations VALUES (?,?,?,?,?) "
                                  "ON CONFLICT(consumer,event) DO NOTHING",
                                  (seq, consumer, resource, event, observation)).rowcount
            db.execute("DELETE FROM aisthesis_pending WHERE seq=?", (seq,))
            if inserted:
                delivered.append(observation)
    return {"observations": delivered}


def feed(db, consumer, after=0):
    if after < 0:
        raise ValueError("Expected a nonnegative feed cursor")
    rows = db.execute("SELECT seq, resource, event, observation FROM aisthesis_observations "
                      "WHERE consumer=? AND seq>? ORDER BY seq LIMIT 128", (consumer, after))
    return {"feed": [dict(cursor=seq, resource=resource, event=event, observation=observation)
                     for seq, resource, event, observation in rows]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="Existing local campaign database")
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("grant", "revoke", "consume", "feed"):
        p = subs.add_parser(name)
        p.add_argument("consumer")
        if name in ("grant", "revoke"):
            p.add_argument("resource")
        if name == "grant":
            p.add_argument("kind", choices=KINDS, nargs="+")
        if name == "consume":
            p.add_argument("--limit", type=int, default=32)
        if name == "feed":
            p.add_argument("--after", type=int, default=0)
    args = parser.parse_args()
    if not 1 <= len(args.consumer) <= 80 or not args.consumer.isprintable():
        parser.error("Expected a short consumer name")
    mode = "ro" if args.command == "feed" else "rw"
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=" + mode, uri=True, timeout=5)) as db:
        if args.command == "grant":
            return grant(db, args.consumer, args.resource, args.kind)
        if args.command == "revoke":
            return revoke(db, args.consumer, args.resource)
        if args.command == "consume":
            return consume(db, args.consumer, args.limit)
        return feed(db, args.consumer, args.after)


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except (ValueError, sqlite3.Error, OSError) as exc:
        raise SystemExit(str(exc))

