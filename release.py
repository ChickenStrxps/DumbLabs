"""Build verified DARVIS data bundles and atomically synchronize local channels."""
import argparse
import contextlib
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

CAPABILITIES = frozenset({"evidence.verify", "delegate.cost", "project.resolve"})
CHANNELS = ("stable", "labs")
MAX_BYTES = 4096


def build(bundle):
    if type(bundle) is not dict or set(bundle) != {"capabilities", "format"}:
        raise ValueError("Unexpected release fields")
    if type(bundle["format"]) is not int or bundle["format"] != 1:
        raise ValueError("Unsupported release format")
    names = bundle["capabilities"]
    if (type(names) is not list or not names or len(names) > len(CAPABILITIES)
            or any(type(name) is not str or name not in CAPABILITIES for name in names)
            or len(set(names)) != len(names)):
        raise ValueError("Unsupported or repeated capability")
    canonical = {"format": 1, "capabilities": sorted(names)}
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest(), raw


def parse(raw):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate release field")
        return result

    if len(raw) > MAX_BYTES:
        raise ValueError("Release exceeds size limit")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def read_bundle(path):
    with Path(path).open("rb") as stream:
        return stream.read(MAX_BYTES + 1)


def pack(raw, directory):
    version, canonical = build(parse(raw))
    directory.mkdir(parents=True, exist_ok=True)
    artifact = directory / (version + ".json")
    try:
        with artifact.open("xb") as stream:
            stream.write(canonical)
    except FileExistsError:
        if read_bundle(artifact) != canonical:
            raise ValueError("Existing artifact differs from its digest")
    return version, artifact


@contextlib.contextmanager
def database(state, *, write=False):
    location = Path(state) / "releases.sqlite3"
    if write:
        location.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(location, timeout=10)
    else:
        db = sqlite3.connect(location.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    with contextlib.closing(db), db:
        if write:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS versions "
                       "(id TEXT PRIMARY KEY, bundle BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS channels "
                       "(name TEXT PRIMARY KEY, current TEXT NOT NULL, previous TEXT)")
        yield db


def stored(db, version):
    if type(version) is not str or not re.fullmatch(r"[0-9a-f]{64}", version):
        raise ValueError("Invalid release identifier")
    row = db.execute("SELECT bundle FROM versions WHERE id=?", (version,)).fetchone()
    if row is None:
        raise ValueError("Unknown release")
    raw = row[0]
    bundle = parse(raw)
    digest, canonical = build(bundle)
    if version != digest or canonical != raw:
        raise ValueError("Corrupt release object")
    return bundle


def pointer(db, channel):
    if channel not in CHANNELS:
        raise ValueError("Unknown release channel")
    row = db.execute("SELECT current, previous FROM channels WHERE name=?", (channel,)).fetchone()
    return tuple(row) if row else (None, None)


def load(state, version):
    with database(state) as db:
        return stored(db, version)


def resolve(state, channel):
    with database(state) as db:
        current, _ = pointer(db, channel)
        if current is None:
            raise ValueError("Channel has no verified release")
        return current, stored(db, current)


def advance(db, channel, target, previous, *, rollback=False):
    current, _ = pointer(db, channel)
    new = stored(db, target)
    if current == target:
        return target
    if previous != current:
        raise ValueError("Channel advanced since observation")
    if current is not None:
        old = stored(db, current)
        if not rollback and not set(old["capabilities"]).issubset(new["capabilities"]):
            raise ValueError("Update would remove a capability")
    db.execute("INSERT OR REPLACE INTO channels VALUES (?, ?, ?)", (channel, target, current))
    return target


def install(state, channel, raw_bytes, expected_version, previous=None):
    digest, raw = build(parse(raw_bytes))
    if digest != expected_version:
        raise ValueError("Artifact does not match the trusted digest")
    with database(state, write=True) as db:
        db.execute("INSERT OR IGNORE INTO versions VALUES (?, ?)", (digest, raw))
        return advance(db, channel, digest, previous)


def promote(state, candidate, previous):
    with database(state, write=True) as db:
        if pointer(db, "labs")[0] != candidate:
            raise ValueError("Candidate is no longer the labs head")
        return advance(db, "stable", candidate, previous)


def rollback(state, channel, previous):
    with database(state, write=True) as db:
        current, target = pointer(db, channel)
        if current != previous or target is None:
            raise ValueError("No matching last-known-good release")
        return advance(db, channel, target, previous, rollback=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    package = commands.add_parser("build")
    package.add_argument("--bundle", required=True, type=Path)
    package.add_argument("--out", required=True, type=Path)
    for name in ("sync", "promote", "rollback", "status"):
        sub = commands.add_parser(name)
        sub.add_argument("--state", required=True, type=Path)
        if name != "promote":
            sub.add_argument("--channel", required=True, choices=CHANNELS)
        if name in ("sync", "promote"):
            sub.add_argument("--expect", required=True, help="Independently trusted SHA-256")
        if name != "status":
            sub.add_argument("--previous", required=name == "rollback",
                             help="Observed channel SHA-256; omit for first install")
        if name == "sync":
            sub.add_argument("--artifact", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == "build":
        version, artifact = pack(read_bundle(args.bundle), args.out)
        return {"version": version, "artifact": str(artifact)}
    if args.command == "sync":
        version = install(args.state, args.channel, read_bundle(args.artifact),
                          args.expect, args.previous)
    elif args.command == "promote":
        version = promote(args.state, args.expect, args.previous)
    elif args.command == "rollback":
        version = rollback(args.state, args.channel, args.previous)
    else:
        version, bundle = resolve(args.state, args.channel)
        return {"version": version, "channel": args.channel, **bundle}
    return {"version": version}


if __name__ == "__main__":
    try:
        print(json.dumps(main(), sort_keys=True))
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))

