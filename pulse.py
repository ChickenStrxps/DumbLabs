"""Record which DARVIS regions a task uses and name its next step.

Region tools record their own runs. Only a run that works, or a skip or block
with a reason, settles a step. Nothing here can mark a region as used.

  python -B pulse.py next
  python -B pulse.py skip STEP[,STEP] --why not-needed|already-done
  python -B pulse.py block STEP[,STEP] --why unavailable|needs-approval|failed
  python -B pulse.py run Sisyphus|Homeostasis|Aisthesis ARGUMENTS
  python -B pulse.py check [HEAD ...]

Each handoff prints a head. Pass earlier heads to check to prove that their
history was not rebuilt. Set DARVIS_INSTANCE to choose an instance. Set
DARVIS_BRAIN to choose the data folder, or to off to record nothing.
"""
import argparse
import atexit
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import sys
import time

import synapse

ROOT = Path(__file__).resolve().parent
VERSION = 1
STALE_MS = 12 * 60 * 60 * 1000
# Most seconds one process may wait for the database, across all of its events.
PATIENCE = 1.6
# Fixed reasons, because free text could hold private details.
REASONS = {"skip": ("not-needed", "already-done"), "block": ("unavailable", "needs-approval", "failed")}
STATES = {"skip": "skipped", "block": "blocked"}
# A client started from another client inherits its ID, so every ID that is set counts.
SESSION = ("T3CODE_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID",
           "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_JOB")
ORIGIN = re.compile(r'\[remote "origin"\][^\[]*?\burl\s*=\s*\S*[/:\\]([\w.-]+?)(?:\.git)?[/\\]?\s*$', re.M)
SCHEMA = (
    "CREATE TABLE instances (id TEXT PRIMARY KEY, session TEXT, head TEXT, last INTEGER NOT NULL)",
    "CREATE INDEX instance_session ON instances(session)",
    "CREATE TABLE signals (seq INTEGER PRIMARY KEY AUTOINCREMENT, instance TEXT NOT NULL, event TEXT NOT NULL UNIQUE)",
    "CREATE INDEX signal_instance ON signals(instance, seq)",
    f"PRAGMA user_version={VERSION}",
)
running = []
waited = 0


def home():
    chosen = os.environ.get("DARVIS_BRAIN")
    if chosen == "off":
        return None
    return Path(chosen or Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "DumbLabs/Brain")


def circuit():
    spec = json.loads((ROOT / "brain/circuit.json").read_text(encoding="utf8"))
    if spec["contract"] != "darvis.circuit/v1":
        raise ValueError("Unknown circuit contract")
    return spec


def now():
    return time.time_ns() // 1_000_000


@contextmanager
def opened():
    """Open the activity database. Save inside synapse.transaction, and plan outside it."""
    global waited
    began = time.monotonic()
    folder = home()
    if folder is None:
        raise ValueError("Recording is off")
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(folder / "brain.sqlite", timeout=0.1)) as db:
            try:
                # With a write-ahead log, a save needs no disk flush and readers never block it.
                if db.execute("PRAGMA user_version").fetchone()[0] in (0, VERSION):
                    db.execute("PRAGMA journal_mode=WAL")
                    db.execute("PRAGMA synchronous=NORMAL")
                    if hasattr(db, "setconfig"):  # Python 3.12 and later
                        db.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
            except sqlite3.OperationalError:
                pass  # Another process has it locked. Saving still works without this.
            left = max(0, PATIENCE - waited - (time.monotonic() - began))
            db.execute(f"PRAGMA busy_timeout={int(left * 1000)}")
            if not db.execute("PRAGMA user_version").fetchone()[0]:
                with synapse.transaction(db):
                    if not db.execute("PRAGMA user_version").fetchone()[0]:
                        for statement in (*synapse.SCHEMA, *SCHEMA):
                            db.execute(statement)
            if db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
                raise ValueError("A different version made the activity database")
            yield db
    finally:
        waited += time.monotonic() - began


def session():
    """Identify this thread without storing its ID. Return None if the client does not provide one."""
    found = [[name, os.environ[name]] for name in SESSION if os.environ.get(name)]
    return synapse.digest(found) if found else None


def project(folder):
    """Name the Git project, so its worktrees share a name. Never return a path, owner or remote address."""
    try:
        folder = Path(folder).resolve()
        for place in (folder, *folder.parents):
            git = place / ".git"
            if git.is_file():
                git = place / git.read_text(encoding="utf8").removeprefix("gitdir:").strip()
                shared = git / "commondir"
                if shared.is_file():
                    git = (git / shared.read_text(encoding="utf8").strip()).resolve()
            if (git / "config").is_file():
                origin = ORIGIN.search((git / "config").read_text(encoding="utf8", errors="replace"))
                return (origin[1] if origin else git.parent.name)[:80] or "No project"
    except (OSError, ValueError):
        pass
    return "No project"


def read(db, handle):
    row = db.execute("SELECT payload FROM artifacts WHERE handle=?", (handle,)).fetchone()
    if not row or hashlib.sha256(row[0].encode()).hexdigest() != handle:
        raise ValueError("A saved record is missing or changed")
    return json.loads(row[0])


def locate(db):
    """Find this thread's newest instance. Return None if it needs a new one."""
    chosen, key = os.environ.get("DARVIS_INSTANCE"), session()
    if chosen:
        row = db.execute("SELECT id, last FROM instances WHERE id=?", (chosen,)).fetchone()
        if not row or row[1] <= now() - STALE_MS:
            raise ValueError("DARVIS_INSTANCE is unknown or too old. Run odyssey.py init.")
        return chosen
    row = key and db.execute("SELECT id, last FROM instances WHERE session=? ORDER BY rowid DESC LIMIT 1",
                             (key,)).fetchone()
    return row[0] if row and row[1] > now() - STALE_MS else None


def join(db, name, folder):
    """Find this thread's instance. If the tool names another project, start a linked one for it."""
    instance = locate(db)
    if instance and folder and not os.environ.get("DARVIS_INSTANCE"):
        current = read(db, instance)
        if current["project"] != name:
            return begin(db, name, current["mode"], instance)
    return instance


def located(db):
    instance = locate(db)
    if not instance:
        raise ValueError("This thread has no current instance. Run odyssey.py init.")
    return instance


def begin(db, name, mode="Stable", parent=None):
    if parent and not db.execute("SELECT 1 FROM instances WHERE id=?", (parent,)).fetchone():
        raise ValueError("Unknown parent instance")
    started = now()
    instance = synapse.put(db, {"contract": "darvis.instance/v1", "project": name, "mode": mode, "parent": parent,
                                "started": started, "nonce": os.urandom(16).hex()})
    db.execute("INSERT INTO instances VALUES (?,?,NULL,?)", (instance, session(), started))
    return instance


def signal(db, instance, region, state, action=None, step=None, why=None, handles=()):
    head, last = db.execute("SELECT head, last FROM instances WHERE id=?", (instance,)).fetchone()
    # A clock change must not move an event before the one it follows.
    at = max(now(), last)
    detail = synapse.put(db, {"contract": "darvis.signal/v1", "region": region, "state": state, "action": action,
                              "step": step, "why": why, "handles": list(handles), "at": at,
                              "nonce": os.urandom(8).hex()})
    # The instance stands in for the objective. A hash of a short objective could be guessed.
    event = synapse.event(db, instance, region + "." + state, instance, head, [detail])
    db.execute("INSERT INTO signals(instance, event) VALUES (?,?)", (instance, event))
    db.execute("UPDATE instances SET head=?, last=? WHERE id=?", (event, at, instance))


def plan(db, instance):
    """Find the first unsettled step, using handles from earlier runs."""
    mode = read(db, instance)["mode"]
    steps = [s for s in circuit()["steps"] if mode in s.get("modes", (mode,))]
    settled, handles = {}, {}
    for event, in db.execute("SELECT event FROM signals WHERE instance=? ORDER BY seq", (instance,)).fetchall():
        past = read(db, read(db, event)["depends"][-1])
        if past["handles"]:  # Only work that is done has handles.
            handles[past["region"]] = past["handles"]
        for step in steps:
            if past["step"] == step["id"]:
                settled.setdefault(step["id"], past["state"])
            elif (past["region"] == step["region"] and past["state"] == "done" and past["action"] in step["actions"]
                  and (past["handles"] or not step.get("handle"))):
                settled[step["id"]] = "done"
    waiting = [s for s in steps if s["id"] not in settled]
    result = {"instance": instance, "settled": settled, "waiting": [s["id"] for s in waiting],
              "when": {s["id"]: s["when"] for s in waiting}, "handles": handles,
              "head": db.execute("SELECT head FROM instances WHERE id=?", (instance,)).fetchone()[0], "next": None}
    if waiting:
        step = waiting[0]
        values = {"db": (home() / "evidence.sqlite").as_posix(), **{k: v[0] for k, v in handles.items()}}
        if "{cortex}" in step["command"]:
            import cortex
            values["cortex"] = cortex.DEFAULT_DB.as_posix()
        command = re.sub(r"\{(\w+)\}", lambda m: values.get(m[1], m[1].upper() + "_HANDLE"), step["command"])
        verb = "block" if step.get("always") else "skip"
        result["next"] = {"step": step["id"], "region": step["region"], "when": step["when"], "command": command,
                          "otherwise": f'python -B pulse.py {verb} {step["id"]} --why {"|".join(REASONS[verb])}'}
    return result


def start(region, action, folder=None, **new):
    """Record that a tool is running, once its arguments are accepted. Any new settings start a new instance.

    Return the plan so far, or None if nothing was recorded.
    """
    known = None
    try:
        if home() and not (running and not running[-1][0]):
            name = project(folder or Path.cwd())
            with opened() as db:
                with synapse.transaction(db):
                    if running:  # One tool using another stays in the same instance.
                        instance = running[-1][0]
                    else:
                        instance = begin(db, name, **new) if new else join(db, name, folder) or begin(db, name)
                    signal(db, instance, region, "working", action)
                known = plan(db, instance)
    except Exception as error:  # A recording problem must never stop the tool.
        known = None
        report(error)
    running.append((known and known["instance"], region, action))
    return known


def finish(state, handles=()):
    instance, region, action = running.pop()
    if not instance:
        return
    try:
        with opened() as db:
            with synapse.transaction(db):
                signal(db, instance, region, state, action, handles=handles)
            known = plan(db, instance)
        atexit.unregister(hand_off)
        atexit.register(hand_off, known)
    except Exception as error:
        report(error)


def call(function, worked=lambda result: True):
    """Run a tool and record how it ended. Its result, output and exit code stay the same."""
    depth, state, handles = len(running), "failed", []
    try:
        result = function()
        if worked(result):
            state, handles = "done", found(result)
        return result
    except SystemExit as stop:
        state = "failed" if stop.code else "done"
        raise
    finally:
        # Help and rejected arguments exit before a tool starts, so there is nothing to finish.
        while len(running) > depth:
            finish(state, handles)


def found(result):
    """Collect the evidence handles that a tool returned."""
    if not isinstance(result, dict):
        return []
    hits = result.get("hits")
    rows = [result, *(hits if isinstance(hits, list) else [])]
    return [row["handle"] for row in rows if isinstance(row, dict) and isinstance(row.get("handle"), str)
            and re.fullmatch("[0-9a-f]{64}", row["handle"])][:3]


def hand_off(known):
    """Print the next step after the tool's own output. It goes to stderr, so stdout stays the same."""
    note("DARVIS " + synapse.canonical({key: known[key] for key in ("instance", "head", "handles", "next")}))


def report(error):
    note(f"DARVIS did not record this: {type(error).__name__}: {error}")


def note(text):
    try:
        sys.stdout.flush()
        print(text, file=sys.stderr, flush=True)
    except (OSError, ValueError, AttributeError):
        pass


def settle(names, verb, why):
    """Skip or block steps that have not settled yet."""
    steps = {step["id"]: step for step in circuit()["steps"]}
    with opened() as db, synapse.transaction(db):
        instance = located(db)
        waiting = plan(db, instance)["waiting"]
        for name in dict.fromkeys(names):
            if name not in waiting:
                raise ValueError(f"{name} is not waiting. These steps are: " + ", ".join(waiting))
            if verb == "skip" and steps[name].get("always"):
                raise ValueError(f"Every task needs {name}. Run it, or block it if something prevents that.")
            signal(db, instance, steps[name]["region"], STATES[verb], step=name, why=why)
        return plan(db, instance)


def check(heads=()):
    """Verify every chain and any heads saved outside the database.

    Without an outside head, someone who can write to the database could rebuild it consistently.
    """
    folder = home()
    if folder is None:
        raise ValueError("Recording is off")
    with closing(sqlite3.connect((folder / "brain.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        # Load everything first. A long read would hold up the tools that are recording.
        db.execute("BEGIN")
        if db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
            raise ValueError("A different version made the activity database")
        saved = db.execute("SELECT handle, payload FROM artifacts").fetchall()
        rows = db.execute("SELECT id, head, last FROM instances").fetchall()
        signals = db.execute("SELECT seq, instance, event FROM signals ORDER BY seq").fetchall()
        used = db.execute("SELECT seq FROM sqlite_sequence WHERE name='signals'").fetchone()
    return verify(saved, rows, signals, used[0] if used else 0, heads)


def verify(saved, rows, signals, used, heads=()):
    problems, records = [], {}
    for handle, payload in saved:
        record = json.loads(payload) if hashlib.sha256(payload.encode()).hexdigest() == handle else None
        if isinstance(record, dict):
            records[handle] = record
        else:
            problems.append("Changed record " + handle)
    instances, events, details = ({h for h, r in records.items() if r.get("contract") == kind} for kind in (
        "darvis.instance/v1", "synapse.event/v1", "darvis.signal/v1"))
    if [seq for seq, _, _ in signals] != list(range(1, len(signals) + 1)) or used != len(signals):
        problems.append("The event numbers have a gap")
    if {event for _, _, event in signals} != events:
        problems.append("The event list does not match the saved events")
    if {row[0] for row in rows} != instances or {owner for _, owner, _ in signals} - instances:
        problems.append("The instance list does not match the saved instances")
    chains = {instance: [] for instance, _, _ in rows}
    for _, owner, event in signals:
        chains.setdefault(owner, []).append(event)
    seen = set()
    for instance, head, last in rows:
        try:
            previous, at = None, records[instance]["started"]
            for event in chains[instance]:
                record = records[event]
                handle = record["depends"][-1]
                detail = records[handle]
                if (record["resource"], record["previous"], record["kind"]) != (
                        instance, previous, detail["region"] + "." + detail["state"]) or detail["at"] < at:
                    raise ValueError
                seen.add(handle)
                previous, at = event, detail["at"]
            if (previous, at) != (head, last):
                raise ValueError
        except (KeyError, TypeError, ValueError, IndexError):
            problems.append("Broken history in " + instance)
    if seen != details:
        problems.append("The event details do not match the saved events")
    problems += ["This head's history was removed or rebuilt: " + head for head in heads if head not in events]
    return {"instances": len(rows), "events": len(signals), "heads": len(heads), "problems": problems}


def run(region, arguments):
    """Run a tool that cannot record itself, because a frozen benchmark pins its file."""
    tool = circuit()["scripts"][region]

    def script():
        if not {"-h", "--help"} & set(arguments):
            # These tools accept only --db before the action.
            action = arguments[2:3] if arguments[:1] == ["--db"] else arguments[1:2]
            start(region, action[0] if action and action[0] in tool["actions"] else None)
        runpy.run_path(str(ROOT / tool["file"]), run_name="__main__")

    sys.argv = [tool["file"], *arguments]
    call(script)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("next", help="Show this thread's steps, handles and next step")
    for verb, reasons in REASONS.items():
        command = commands.add_parser(verb, help=verb.title() + " steps and give a reason")
        command.add_argument("steps", help="Step names, separated by commas")
        command.add_argument("--why", required=True, choices=reasons)
    tool = commands.add_parser("run", help="Run and record a tool that cannot record itself")
    tool.add_argument("region", choices=sorted(circuit()["scripts"]))
    tool.add_argument("arguments", nargs=argparse.REMAINDER)
    commands.add_parser("check", help="Verify the recorded history").add_argument(
        "heads", nargs="*", help="Heads printed by earlier handoffs")
    args = parser.parse_args()
    if args.command == "run":
        return run(args.region, args.arguments)
    try:
        if args.command == "next":
            with opened() as db:
                result = plan(db, located(db))
        elif args.command == "check":
            result = check(args.heads)
        else:
            result = settle(args.steps.split(","), args.command, args.why)
    except (ValueError, OSError, sqlite3.Error) as error:
        sys.exit(str(error))
    print(synapse.canonical(result))
    if result.get("problems"):
        sys.exit(1)


if __name__ == "__main__":
    main()
