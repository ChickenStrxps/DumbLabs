"""Print this machine's new DARVIS activity as JSON lines until the reader leaves.

The app sends this file over SSH, so it uses only Python's standard library and runs on its own.
It never writes to the database. It sends only the records that show activity, and never session or place hashes.
"""

import json
import os
import sqlite3
import sys
import time
from pathlib import Path

VERSION = 1
EVERY = 0.3
# Only the newest events are sent. This must match LIMIT in machines.rs.
LIMIT = 20_000
# Larger records are never real. This must match MAX_PAYLOAD in store.rs.
MAX_PAYLOAD = 64 * 1024
CONTRACTS = ("darvis.instance/v1", "synapse.event/v1", "darvis.signal/v1")


def home():
    """Find the activity folder. This must match home() in pulse.py."""
    chosen = os.environ.get("DARVIS_BRAIN")
    if chosen == "off":
        return None
    return Path(chosen or Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "DumbLabs/Brain")


def say(**line):
    print(json.dumps(line, separators=(",", ":")), flush=True)


def payload(db, handle, contract):
    """Read one record, but only if it is the expected kind, so nothing else in the database is sent."""
    row = db.execute(
        "SELECT payload FROM artifacts WHERE handle=? AND length(CAST(payload AS BLOB))<=?", (handle, MAX_PAYLOAD)
    ).fetchone()
    try:
        found = json.loads(row[0])
        return (row[0], found) if found["contract"] == contract else (None, {})
    except (ValueError, KeyError, TypeError, RecursionError):
        return None, {}


def signal(event):
    """Find the signal record that an event points to."""
    depends = event.get("depends")
    return depends[-1] if isinstance(depends, list) and depends and isinstance(depends[-1], str) else None


def send(db, seq, event):
    """Send everything after one event, then say where it ends. Return that place."""
    last = db.execute("SELECT COALESCE(MAX(seq), 0) FROM signals").fetchone()[0]
    if seq == last == 0:
        return seq, event
    known = db.execute("SELECT event FROM signals WHERE seq=?", (seq,)).fetchone()
    reset = known != (event,) or last - seq > LIMIT
    if reset:
        seq, event = max(last - LIMIT, 0), None
    elif seq == last:
        return seq, event
    say(begin=VERSION, reset=reset)
    sent, owners = set(), set()

    def record(handle, contract):
        text, found = payload(db, handle, contract)
        if text and handle not in sent:
            sent.add(handle)
            say(artifact=[handle, text])
        return found

    rows = db.execute("SELECT seq, instance, event FROM signals WHERE seq>? ORDER BY seq", (seq,))
    for seq, instance, event in rows:
        if not isinstance(instance, str) or not isinstance(event, str):
            continue
        if instance not in owners:
            owners.add(instance)
            record(instance, CONTRACTS[0])
        record(signal(record(event, CONTRACTS[1])), CONTRACTS[2])
        say(signal=[seq, instance, event])
    for owner in sorted(owners):
        row = db.execute("SELECT id, head, last FROM instances WHERE id=?", (owner,)).fetchone()
        if row:
            say(instance=row)
    say(end=seq)
    return seq, event


def main():
    folder = home()
    seq, event = (int(sys.argv[1]), sys.argv[2]) if len(sys.argv) > 2 else (0, None)
    tick = 0
    while True:
        state = "ready"
        if folder is None:
            state = "off"
        elif not (folder / "brain.sqlite").is_file():
            state = "missing"
        else:
            try:
                # Open it again each time, in case the file was replaced.
                db = sqlite3.connect(f"{(folder / 'brain.sqlite').resolve().as_uri()}?mode=ro", uri=True, timeout=1)
                try:
                    db.execute("PRAGMA trusted_schema=OFF")
                    db.execute("BEGIN")  # Read one moment, so each event is sent whole.
                    found = db.execute("PRAGMA user_version").fetchone()[0]
                    if found == VERSION:
                        seq, event = send(db, seq, event)
                    else:
                        state = "empty" if found == 0 else "version"
                finally:
                    db.close()
            except sqlite3.Error:
                # The app drops any part of a batch that has no end, so this can safely be sent again.
                state = "busy"
        if time.monotonic() - tick >= 1 or tick == 0:
            # This also ends the program after the reader leaves, because it can no longer write.
            say(now=time.time_ns() // 1_000_000, state=state)
            tick = time.monotonic()
        time.sleep(EVERY)


if __name__ == "__main__":
    try:
        main()
    except (BrokenPipeError, ConnectionError, KeyboardInterrupt):
        # Python would otherwise report the closed pipe again as it exits.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
