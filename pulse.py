"""Record which DARVIS regions a task uses and name its next step.

Region tools record their own runs. Only a run that works, or a skip or block
with a reason, settles a step. Nothing here can mark a region as used.

  python -B pulse.py next
  python -B pulse.py skip STEP[,STEP] --why not-needed|already-done
  python -B pulse.py block STEP[,STEP] --why unavailable|needs-approval|failed
  python -B pulse.py block save --why given-to-lead|nothing-new|told-not-to
  python -B pulse.py run Sisyphus|Homeostasis|Aisthesis ARGUMENTS
  python -B pulse.py check [HEAD ...]

Each handoff prints a head. Pass earlier heads to check to prove that their
history was not rebuilt. Set DARVIS_INSTANCE to choose an instance. Set
DARVIS_BRAIN to choose the data folder, or to off to record nothing. Set
DARVIS_QUIET to hide handoffs, for scripts that treat any stderr as an error.
"""
import argparse
import atexit
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import random
import re
import runpy
import sqlite3
import sys
import time

import synapse

ROOT = Path(__file__).resolve().parent
VERSION = 1
STALE_MS = 12 * 60 * 60 * 1000
# Most seconds one process may wait for a locked database, across all of its events.
PATIENCE = 1.6
# Fixed reasons, because free text could hold private details.
REASONS = {"skip": ("not-needed", "already-done"), "block": ("unavailable", "needs-approval", "failed")}
# A step can allow more block reasons in circuit.json.
STATES = {"skip": "skipped", "block": "blocked"}
# A client started from another client inherits its ID, so every ID that is set counts.
SESSION = ("T3CODE_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID",
           "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_JOB")
ORIGIN = re.compile(r'\[remote "origin"\][^\[]*?\burl\s*=\s*(.+?)\s*$', re.M)
# The part of a remote after its host: scheme://host/path, //host/path or host:path. A drive letter is not a host.
HOST = re.compile(r"(?:(?:[\w+.-]+:)?[/\\]{2}[^/\\]*[/\\]|[^/\\:]{2,}:)(.*)")
SCHEMA = (
    "CREATE TABLE instances (id TEXT PRIMARY KEY, session TEXT, head TEXT, last INTEGER NOT NULL)",
    "CREATE INDEX instance_session ON instances(session)",
    "CREATE TABLE signals (seq INTEGER PRIMARY KEY AUTOINCREMENT, instance TEXT NOT NULL, event TEXT NOT NULL UNIQUE)",
    "CREATE INDEX signal_instance ON signals(instance, seq)",
    f"PRAGMA user_version={VERSION}",
)
# Not part of SCHEMA, because older databases do not have it.
PLACES = "CREATE TABLE IF NOT EXISTS places (instance TEXT PRIMARY KEY, place TEXT NOT NULL)"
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


def patient(act):
    """Do this, and retry while another process has the database locked.

    SQLite's own waits grow to 100 ms, so a busy process can keep losing its turn. Short random waits are fairer.
    """
    global waited
    while True:
        began = time.monotonic()
        try:
            return act()
        except sqlite3.OperationalError as error:
            if waited >= PATIENCE or not re.search("locked|busy|locking protocol", str(error)):
                raise
            time.sleep(random.uniform(0.001, 0.015))
        waited += time.monotonic() - began


@contextmanager
def saving(db):
    """Save everything inside this block together, or none of it."""
    patient(lambda: db.execute("BEGIN IMMEDIATE"))
    try:
        yield
        patient(db.commit)
    except BaseException:
        db.rollback()
        raise


def create(path):
    """Build a new database in a private file, then publish it in one step.

    If many processes set one up together, some cannot turn on the write-ahead log. Saves stay slow and block readers.
    """
    draft = path.with_name(f"{path.name}.{os.getpid()}-{random.getrandbits(64):x}")
    try:
        with closing(sqlite3.connect(draft, timeout=0)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            with saving(db):
                for statement in (*synapse.SCHEMA, *SCHEMA):
                    db.execute(statement)
        try:
            os.link(draft, path)
        except FileExistsError:
            pass  # Another process published one first.
    finally:
        for end in ("", "-wal", "-shm"):
            draft.with_name(draft.name + end).unlink(missing_ok=True)


@contextmanager
def opened():
    """Open the activity database. Save inside saving(), and plan outside it."""
    folder = home()
    if folder is None:
        raise ValueError("Recording is off")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "brain.sqlite"
    if not path.exists():
        try:
            create(path)
        except OSError:
            pass  # This drive may not have hard links. Set it up in place instead.
    with closing(sqlite3.connect(path, timeout=0)) as db:
        def version():
            return patient(lambda: db.execute("PRAGMA user_version").fetchone()[0])

        if version() in (0, VERSION):
            # With a write-ahead log, a save needs no disk flush and readers never block it.
            try:
                if db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                    db.execute("PRAGMA journal_mode=WAL")
            except sqlite3.OperationalError:
                pass  # Another process has it locked. Saving still works without this.
            db.execute("PRAGMA synchronous=NORMAL")
            if hasattr(db, "setconfig"):  # Python 3.12 and later
                db.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
        if not version():
            with saving(db):
                if not version():
                    for statement in (*synapse.SCHEMA, *SCHEMA):
                        db.execute(statement)
        if version() != VERSION:
            raise ValueError("A different version made the activity database")
        yield db


def session():
    """Identify this thread without storing its ID. Return None if the client does not provide one."""
    found = [[name, os.environ[name]] for name in SESSION if os.environ.get(name)]
    return synapse.digest(found) if found else None


def repository(folder):
    """Find the Git folder that a project's worktrees share, and its remote address. Return None for each if missing."""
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
                return git.resolve(), origin and origin[1]
    except (OSError, ValueError):
        pass
    return None, None


def project(folder):
    """Name the Git project, so its worktrees share a name. Never return a path, owner or remote address."""
    git, origin = repository(folder)
    if not git:
        return "No project"
    # A name needs an owner or folder before it. Right after the host, it could be a token.
    remote = HOST.fullmatch(origin or "")
    parts = [part for part in re.split(r"[/\\]", remote[1] if remote else origin or "") if part]
    if len(parts) > 1 and re.fullmatch(r"[\w.-]+", parts[-1]):
        return parts[-1].removesuffix(".git")[:80] or "No project"
    # A home folder's name is often the person's name.
    private = git.parent in (Path.home().resolve(), Path.home().resolve().parent)
    return "No project" if private else git.parent.name[:80] or "No project"


def identity(folder):
    """Tell apart projects that share a name, but not their worktrees. This can hold a path, so only save its hash."""
    git, origin = repository(folder)
    if origin:  # Ignore the sign-in details and how the address is written.
        origin = re.sub(r"^\w+://", "", origin.rstrip("/\\").removesuffix(".git")).rpartition("@")[2]
        return origin.replace(":", "/").casefold()
    return os.path.normcase(git or Path(folder).resolve())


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


def join(db, name, where=None):
    """Find this thread's instance. If the tool names another project, start a linked one for it."""
    instance = locate(db)
    if instance and where and not os.environ.get("DARVIS_INSTANCE"):
        current = read(db, instance)
        db.execute(PLACES)
        known = db.execute("SELECT place FROM places WHERE instance=?", (instance,)).fetchone()
        if current["project"] != name or known and known[0] != synapse.digest([instance, where]):
            return begin(db, name, where, session(), current["mode"], instance)
    return instance


def shares(db, parent, key):
    """Say whether this client ID already belongs to the parent's thread."""
    while parent and key:
        row = db.execute("SELECT session FROM instances WHERE id=?", (parent,)).fetchone()
        if not row or row[0]:
            return bool(row) and row[0] == key
        parent = read(db, parent)["parent"]
    return False


def located(db):
    instance = locate(db)
    if not instance:
        raise ValueError("This thread has no current instance. Run odyssey.py init.")
    return instance


def begin(db, name, where, key, mode="Stable", parent=None):
    if parent and not db.execute("SELECT 1 FROM instances WHERE id=?", (parent,)).fetchone():
        raise ValueError("Unknown parent instance")
    started = now()
    instance = synapse.put(db, {"contract": "darvis.instance/v1", "project": name, "mode": mode, "parent": parent,
                                "started": started, "nonce": os.urandom(16).hex()})
    db.execute("INSERT INTO instances VALUES (?,?,NULL,?)", (instance, key, started))
    db.execute(PLACES)
    db.execute("INSERT INTO places VALUES (?,?)", (instance, synapse.digest([instance, where])))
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
        if "{regions}" in step["command"]:
            import regions
            values["regions"] = regions.DEFAULT_DB.as_posix()
        command = re.sub(r"\{(\w+)\}", lambda m: values.get(m[1], m[1].upper() + "_HANDLE"), step["command"])
        verb = "block" if step.get("always") else "skip"
        reasons = "|".join((*REASONS[verb], *(step.get("block", ()) if verb == "block" else ())))
        result["next"] = {"step": step["id"], "region": step["region"], "when": step["when"], "command": command,
                          "otherwise": f'python -B pulse.py {verb} {step["id"]} --why {reasons}'}
    return result


def start(region, action, folder=None, **new):
    """Record that a tool is running, once its arguments are accepted. Any new settings start a new instance.

    Return the plan so far, or None if nothing was recorded.
    """
    known = None
    try:
        if home() and not (running and not running[-1][0]):
            # Read files before taking the lock, so a slow drive cannot hold up other processes.
            name, where, key = project(folder or Path.cwd()), identity(folder or Path.cwd()), session()
            with opened() as db:
                with saving(db):
                    if running:  # One tool using another stays in the same instance.
                        instance = running[-1][0]
                    elif new:
                        # A child agent can share its parent's client ID. Claiming it would take over the parent's
                        # thread, so that child must use DARVIS_INSTANCE.
                        instance = begin(db, name, where, None if shares(db, new.get("parent"), key) else key, **new)
                    else:
                        instance = join(db, name, folder and where) or begin(db, name, where, key)
                    signal(db, instance, region, "working", action)
                known = patient(lambda: plan(db, instance))
    except Exception as error:  # A recording problem must never stop the tool.
        known = None
        report(error)
    running.append((known and known["instance"], region, action))
    return known


show_next = True


def finish(state, handles=()):
    instance, region, action = running.pop()
    if not instance:
        return
    try:
        # A failed init must not take over the task that was already running.
        failed = state == "failed" and (region, action) == ("Odyssey", "init")
        with opened() as db:
            with saving(db):
                signal(db, instance, region, state, action, handles=handles)
                if failed:
                    db.execute("UPDATE instances SET session=NULL WHERE id=?", (instance,))
            atexit.unregister(hand_off)
            if not failed and show_next:
                atexit.register(hand_off, patient(lambda: plan(db, instance)))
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
    # If stderr is closed, print would use stdout instead.
    if sys.stderr is None or os.environ.get("DARVIS_QUIET"):
        return
    try:
        sys.stdout.flush()
        print(text, file=sys.stderr, flush=True)
    except (OSError, ValueError, AttributeError):
        pass


def settle(names, verb, why):
    """Skip or block steps that have not settled yet."""
    steps = {step["id"]: step for step in circuit()["steps"]}
    with opened() as db, saving(db):
        instance = located(db)
        waiting = plan(db, instance)["waiting"]
        for name in dict.fromkeys(names):
            if name not in waiting:
                raise ValueError(f"{name} is not waiting. These steps are: " + ", ".join(waiting))
            if verb == "skip" and steps[name].get("always"):
                raise ValueError(f"Every task needs {name}. Run it, or block it if something prevents that.")
            if why not in (*REASONS[verb], *(steps[name].get("block", ()) if verb == "block" else ())):
                raise ValueError(f"{name} cannot use the reason {why}")
            signal(db, instance, steps[name]["region"], STATES[verb], step=name, why=why)
        return plan(db, instance)


def check(heads=()):
    """Verify every chain and any heads saved outside the database.

    Without an outside head, someone who can write to the database could rebuild it consistently. This does not cover
    which thread or place an instance belongs to. Those are local settings, not history.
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
        intact = isinstance(payload, str) and hashlib.sha256(payload.encode()).hexdigest() == handle
        record = json.loads(payload) if intact else None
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
    if set(records) - instances - events - details:
        problems.append("There are records that are not part of any history")
    problems += ["This head's history was removed or rebuilt: " + head for head in heads if head not in events]
    return {"instances": len(rows), "events": len(signals), "heads": len(heads), "problems": problems}


def run(region, arguments):
    """Run a tool that cannot record itself, because a frozen benchmark pins its file."""
    tool = circuit()["scripts"][region]
    parse, output = argparse.ArgumentParser.parse_args, sys.stdout
    copy, given, ready = Copy(output), None, False

    def parsed(*args, **options):
        # Recording starts only after the tool accepts its arguments, so no form of help counts.
        nonlocal given, ready
        given = parse(*args, **options)
        argparse.ArgumentParser.parse_args = parse
        action = getattr(given, "command", None) or getattr(given, "op", None)
        ready = unused(region, action, given)
        start(region, action if action in tool["actions"] else None)
        return given

    def script():
        try:
            runpy.run_path(str(ROOT / tool["file"]), run_name="__main__")
        except SystemExit as stop:
            if stop.code:
                raise
        # Exit 0 does not prove that the tool did this step's work. Without proof, the run cannot settle its step.
        proof = proven(region, given, copy.text)
        if running and not (ready and proof):
            running[-1] = (*running[-1][:2], None)
        # A Sisyphus step that fails still exits 0.
        return proof or region != "Sisyphus" or getattr(given, "action", None) != "step"

    sys.argv = [tool["file"], *arguments]
    argparse.ArgumentParser.parse_args = parsed
    if output is not None:
        sys.stdout = copy
    try:
        call(script, worked=bool)
    finally:
        argparse.ArgumentParser.parse_args, sys.stdout = parse, output


class Copy:
    """Pass output through unchanged and keep a copy."""

    def __init__(self, stream):
        self.stream, self.text = stream, ""

    def write(self, text):
        count = self.stream.write(text)
        self.text += text
        return count

    def __getattr__(self, name):
        return getattr(self.stream, name)


def unused(region, action, given):
    """Say whether this request is new. Repeating a finished one only shows the old result."""
    if (region, action) == ("Homeostasis", "run"):
        sql, key = "SELECT state='reserved' FROM home_work WHERE id=?", given.id
    elif (region, action) == ("Sisyphus", "apply"):
        sql, key = "SELECT NOT EXISTS (SELECT 1 FROM artifacts WHERE handle=?)", given.approval
    else:
        return True
    try:
        with closing(sqlite3.connect(Path(given.db).resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            row = db.execute(sql, (key,)).fetchone()
        return bool(row and row[0])
    except (OSError, ValueError, sqlite3.Error):
        return False


def proven(region, given, output):
    """Say whether a tool's own result shows the work that its step asks for. Other actions settle nothing."""
    action = getattr(given, "command", None) or getattr(given, "op", None)
    step = next(s for s in circuit()["steps"] if s["region"] == region)
    if action not in step["actions"]:
        return True
    try:
        result = json.loads(output)
        if region == "Homeostasis":
            return result["state"] == "finished"
        if region == "Sisyphus":
            return given.action == "step" and result["state"] != "failed" and "receipt" in result["results"][-1]
        return bool(result["observations"])
    except (ValueError, KeyError, IndexError, TypeError):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("next", help="Show this thread's steps, handles and next step")
    for verb, reasons in REASONS.items():
        command = commands.add_parser(verb, help=verb.title() + " steps and give a reason")
        command.add_argument("steps", help="Step names, separated by commas")
        extra = {why for step in circuit()["steps"] for why in step.get("block", ())} if verb == "block" else ()
        command.add_argument("--why", required=True, choices=(*reasons, *sorted(extra)))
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
                result = patient(lambda: plan(db, located(db)))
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
