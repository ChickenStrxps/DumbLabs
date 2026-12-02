"""Shared storage and command-line plumbing for the newer DARVIS regions.

Each region saves content-addressed records in one SQLite file through Synapse, so every result has a 64-hex handle
that Pulse can collect and other regions can read. Nothing here uses the network.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time

import pulse
import synapse

DEFAULT_DB = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "DumbLabs/Regions/regions.sqlite"
LINKS = "CREATE TABLE IF NOT EXISTS region_links (old TEXT PRIMARY KEY, new TEXT NOT NULL)"


def now():
    return int(time.time() * 1000)


def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    synapse.initialize(db)
    with synapse.transaction(db):
        db.execute(LINKS)
    return db


def save(db, region, kind, **body):
    """Save one record and return its handle. The time makes repeated records distinct."""
    card = dict(contract="darvis.region/v1", region=region, kind=kind, saved=now(), **body)
    with synapse.transaction(db):
        return synapse.put(db, card)


def load(db, handle, region=None, kind=None):
    row = db.execute("SELECT payload FROM artifacts WHERE handle=?", (handle,)).fetchone()
    if not row:
        raise ValueError(f"Unknown handle {handle[:12]}")
    card = json.loads(row[0])
    if synapse.digest(card) != handle:
        raise ValueError("Record does not match its handle")
    if region and (card.get("region"), card.get("kind")) != (region, kind or card.get("kind")):
        raise ValueError(f"Handle {handle[:12]} is not a {region} {kind or 'record'}")
    return card


def find(db, region, kind, **equal):
    """Return matching records of one region and kind, newest first, with their handles."""
    sql = ("SELECT handle, payload FROM artifacts WHERE json_extract(payload,'$.region')=? "
           "AND json_extract(payload,'$.kind')=?")
    values = [region, kind]
    for key, value in equal.items():
        sql += f" AND json_extract(payload,'$.{key}')=?"
        values.append(value)
    rows = [(handle, json.loads(payload)) for handle, payload in db.execute(sql, values)]
    return sorted(rows, key=lambda row: -row[1]["saved"])


def link(db, old, new):
    with synapse.transaction(db):
        if db.execute("SELECT new FROM region_links WHERE old=?", (old,)).fetchone():
            raise ValueError(f"{old[:12]} was already replaced")
        db.execute("INSERT INTO region_links VALUES (?,?)", (old, new))


def replaced(db, handle):
    row = db.execute("SELECT new FROM region_links WHERE old=?", (handle,)).fetchone()
    return row and row[0]


def words(text):
    common = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with", "is", "are", "be", "it", "this",
              "that", "by", "as", "at", "from", "into", "can", "use", "uses", "using", "when", "how", "what"}
    return {w for w in "".join(c.lower() if c.isalnum() else " " for c in text).split() if w not in common and len(w) > 2}


def items(text):
    return [part.strip() for part in (text or "").split(",") if part.strip()]


def run(region, doc, commands):
    """Parse a region's command line, record it through Pulse, run it and print its result as JSON.

    `commands` maps each action to (add_arguments, handler). A handler takes (db, args) and returns a dict.
    """
    def main():
        parser = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
        parser.add_argument("--db", default=DEFAULT_DB, help=f"Default: {DEFAULT_DB}")
        sub = parser.add_subparsers(dest="command", required=True)
        for name, (arguments, _) in commands.items():
            arguments(sub.add_parser(name))
        args = parser.parse_args()
        pulse.start(region, args.command)
        with closing(connect(args.db)) as db:
            try:
                result = commands[args.command][1](db, args)
            except (ValueError, OSError) as error:
                raise SystemExit(f"{region}: {error}")
        print(synapse.canonical(result))
        return result
    pulse.call(main)
