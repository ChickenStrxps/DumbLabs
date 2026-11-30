"""Run the real region tools and check what they record and hand off."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import pulse
import synapse

ROOT = Path(__file__).resolve().parents[1]
FINDING = {"project": "Demo", "claim": "otter valve", "status": "observed", "evidence": ["fixture"]}
SECRET = "zebra-secret-objective"


class PulseTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.brain = self.root / "brain"
        self.cortex = str(self.root / "cortex.sqlite")
        self.repo = self.make("demo")

    def make(self, name, remote=None):
        repo = self.root / name
        repo.mkdir()
        (repo / "a.txt").write_text("otter\n", encoding="utf8")
        git = ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
        for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "one"]):
            subprocess.run(git + args, check=True, capture_output=True)
        if remote:
            subprocess.run(git + ["remote", "add", "origin", remote], check=True)
        return repo

    def tool(self, *args, thread="one", text=None, cwd=ROOT, ok=True, **env):
        """Run a command with only the given session settings. Return its output and handoff."""
        clean = {k: v for k, v in os.environ.items() if k not in (*pulse.SESSION, "DARVIS_INSTANCE", "DARVIS_BRAIN")}
        clean |= {"DARVIS_BRAIN": str(self.brain), "PYTHONIOENCODING": "utf-8", **env}
        if thread:
            clean["T3CODE_THREAD_ID"] = thread
        done = subprocess.run([sys.executable, "-B", str(ROOT / args[0]), *map(str, args[1:])], cwd=cwd, env=clean,
                              input=text, capture_output=True, text=True, encoding="utf8", timeout=60)
        if ok:
            self.assertEqual(done.returncode, 0, done.stderr)
        lines = [line[7:] for line in done.stderr.splitlines() if line.startswith("DARVIS {")]
        self.assertLessEqual(len(lines), 1)
        done.handoff = json.loads(lines[0]) if lines else None
        return done

    def init(self, *args, repo=None, **settings):
        done = self.tool("odyssey.py", "init", "--repo", repo or self.repo, "--objective", SECRET,
                         "--db", self.cortex, *args, **settings)
        return json.loads(done.stdout)

    def find(self, *words, **settings):
        return self.tool("cortex.py", "--db", self.cortex, "find", *(words or ("otter", "valve")), **settings)

    def save(self, **settings):
        return self.tool("cortex.py", "--db", self.cortex, "save", text=json.dumps(FINDING), **settings)

    def state(self, **settings):
        return json.loads(self.tool("pulse.py", "next", **settings).stdout)

    def rows(self, sql, *args):
        with closing(sqlite3.connect(self.brain / "brain.sqlite")) as db:
            return db.execute(sql, args).fetchall()

    def pack(self):
        """Merge the write-ahead log, so one file holds everything. Return its bytes."""
        with closing(sqlite3.connect(self.brain / "brain.sqlite")) as db:
            db.execute("PRAGMA journal_mode=DELETE")
        return (self.brain / "brain.sqlite").read_bytes()

    def put(self, data):
        for path in self.brain.glob("brain.sqlite*"):
            path.unlink()
        (self.brain / "brain.sqlite").write_bytes(data)

    def signals(self):
        found = []
        for instance, event in self.rows("SELECT instance, event FROM signals ORDER BY seq"):
            detail = json.loads(self.rows("SELECT payload FROM artifacts WHERE handle=?", event)[0][0])["depends"][-1]
            found.append({"instance": instance,
                          **json.loads(self.rows("SELECT payload FROM artifacts WHERE handle=?", detail)[0][0])})
        return found

    def lit(self):
        return [(s["region"], s["action"], s["state"]) for s in self.signals()]

    def instance(self, handle):
        return json.loads(self.rows("SELECT payload FROM artifacts WHERE handle=?", handle)[0][0])

    # Instances

    def test_each_task_record_starts_an_instance_and_names_the_next_step(self):
        first, second = self.init(), self.init("--mode", "Labs")
        self.assertNotEqual(first["instance"], second["instance"])
        self.assertEqual(self.instance(second["instance"])["mode"], "Labs")
        self.assertEqual(first["next"]["step"], "recall")
        self.assertTrue(first["next"]["when"] and first["next"]["region"] == "Cortex")
        self.assertIn("cortex.py find", first["next"]["command"])
        # Several steps can be skipped in one call, so next must show when each of them applies.
        state, steps = self.state(), {s["id"]: s["when"] for s in pulse.circuit()["steps"]}
        self.assertEqual(state["when"], {name: steps[name] for name in state["waiting"]})
        self.assertEqual(len(state["waiting"]), 12)
        self.assertNotIn("when", self.find().handoff, "Handoffs must stay short")

    def test_runs_in_one_thread_share_an_instance_and_other_threads_do_not(self):
        one = self.find().handoff["instance"]
        self.assertEqual(self.save().handoff["instance"], one)
        self.assertNotEqual(self.find(thread="two").handoff["instance"], one)
        # A client started from another client inherits its thread ID.
        self.assertNotEqual(self.find(CLAUDE_CODE_SESSION_ID="child").handoff["instance"], one)

    def test_runs_without_a_thread_id_are_never_joined_by_guessing(self):
        one = self.find(thread=None).handoff["instance"]
        self.assertNotEqual(self.find(thread=None).handoff["instance"], one)
        self.assertEqual(self.save(thread=None, DARVIS_INSTANCE=one).handoff["instance"], one)

    def test_an_unknown_instance_records_nothing_and_the_tool_still_works(self):
        self.find()
        before = self.rows("SELECT COUNT(*) FROM signals")
        done = self.find(DARVIS_INSTANCE="0" * 64)
        self.assertEqual(json.loads(done.stdout), {"hits": []})
        self.assertIn("did not record", done.stderr)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM signals"), before)

    def test_a_stale_instance_is_not_reused_even_if_an_older_one_is_fresh(self):
        older, newer = self.init()["instance"], self.init()["instance"]
        with closing(sqlite3.connect(self.brain / "brain.sqlite")) as db, db:
            db.execute("UPDATE instances SET last=1 WHERE id=?", (newer,))
        self.assertIn("too old", self.find(DARVIS_INSTANCE=newer).stderr)
        self.assertNotIn(self.find().handoff["instance"], (older, newer))

    def test_a_child_is_linked_to_its_parent_and_stays_separate(self):
        parent = self.init()["instance"]
        child = self.init("--parent", parent, thread="child")["instance"]
        self.assertEqual(self.instance(child)["parent"], parent)
        self.find(thread="child")
        self.assertEqual({s["instance"] for s in self.signals() if s["action"] == "find"}, {child})
        done = self.tool("odyssey.py", "init", "--repo", self.repo, "--objective", "x", "--db", self.cortex,
                         "--parent", "f" * 64)
        self.assertIsNone(json.loads(done.stdout)["instance"])
        self.assertIn("Unknown parent", done.stderr)

    def test_two_projects_in_one_thread_never_share_an_instance(self):
        first = self.init("--mode", "Labs")["instance"]
        other = self.make("other")

        def checkpoint(repo, **settings):
            return self.tool("axiom.py", "--repo", repo, "checkpoint", "stays", "a.txt", "otter", "1",
                             **settings).handoff["instance"]

        self.assertEqual(checkpoint(self.repo), first)
        second = checkpoint(other)
        record = self.instance(second)
        self.assertEqual((record["project"], record["mode"], record["parent"]), ("other", "Labs", first))
        # The thread has moved to the second project, so commands that do not name one follow it.
        self.assertEqual(self.find().handoff["instance"], second)
        third = checkpoint(self.repo)
        self.assertNotIn(third, (first, second))
        self.assertEqual((self.instance(third)["project"], self.instance(third)["parent"]), ("demo", second))
        # Choosing an instance is how one task uses evidence from another project.
        self.assertEqual(checkpoint(other, DARVIS_INSTANCE=first), first)

    def test_parallel_first_runs_share_one_instance_and_lose_nothing(self):
        with ThreadPoolExecutor(12) as pool:
            runs = list(pool.map(lambda n: self.find(), range(24)))
        self.assertEqual(len({r.handoff["instance"] for r in runs}), 1)
        self.assertEqual(len(self.signals()), 48)
        self.assertEqual(json.loads(self.tool("pulse.py", "check").stdout)["problems"], [])

    def test_projects_use_a_shared_safe_name(self):
        remote = "https://person:hunter2@example.invalid/private-owner/Shared.Name.git"
        repo = self.make("clone", remote)
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(self.root / "elsewhere")],
                       check=True, capture_output=True)
        for folder in (repo, self.root / "elsewhere"):
            self.assertEqual(pulse.project(folder), "Shared.Name")
        self.assertEqual(pulse.project(self.repo), "demo")
        self.assertEqual(pulse.project(self.make("ssh", "git@example.invalid:owner/Other")), "Other")
        self.assertEqual(pulse.project(self.make("host", "https://token@example.invalid")), "host")
        outside = self.root / "a private prompt"
        outside.mkdir()
        self.assertEqual(pulse.project(outside), "No project")

    # Handoffs

    def test_steps_follow_each_other_and_pass_on_real_handles(self):
        self.init("--mode", "Labs")
        step = self.find().handoff["next"]
        self.assertEqual((step["step"], step["region"]), ("map", "Kosmos"))
        evidence = self.brain / "evidence.sqlite"
        self.assertIn(evidence.as_posix(), step["command"])
        done = self.tool("kosmos.py", self.repo, "--db", evidence)
        catalog = json.loads(done.stdout)["handle"]
        self.assertEqual(done.handoff["handles"]["Kosmos"], [catalog])
        self.assertEqual(done.handoff["next"]["step"], "pin")
        ask = ["synapse.py", "--db", evidence]
        done = self.tool(*ask, "claim", "--worker", "me", "--repo", self.repo, "--path", "a.txt", "--literal", "otter")
        self.assertEqual(done.handoff["next"]["step"], "pin", "A claim without evidence settled its step")
        owned = json.loads(done.stdout)
        done = self.tool(*ask, "deliver", "--repo", self.repo, "--task", owned["task"], "--token", owned["token"])
        self.assertEqual(done.handoff["next"]["step"], "compare")
        self.tool("pulse.py", "skip", "compare,route,limit,climb,observe", "--why", "not-needed")
        claim = self.tool("axiom.py", "--repo", self.repo, "checkpoint", "stays", "a.txt", "otter", "1")
        self.assertEqual(claim.handoff["next"]["step"], "check")
        done = self.tool("axiom.py", "--repo", self.repo, "review", text=claim.stdout)
        self.assertEqual(done.handoff["next"]["step"], "evolve")
        self.tool("pulse.py", "block", "evolve", "--why", "unavailable")
        step = self.state()["next"]
        self.assertEqual(step["step"], "present")
        self.assertTrue(step["command"].endswith(catalog))
        done = self.tool("eidos.py", "--db", evidence, "view", "demo", "explore", catalog)
        self.assertEqual(done.handoff["next"]["step"], "save")
        done = self.save()
        self.assertIsNone(done.handoff["next"])
        self.assertEqual(done.handoff["handles"]["Cortex"], [json.loads(done.stdout)["handle"]])
        self.assertEqual(self.state()["settled"], {
            "recall": "done", "map": "done", "pin": "done", "compare": "skipped", "route": "skipped",
            "limit": "skipped", "climb": "skipped", "observe": "skipped", "check": "done", "evolve": "blocked",
            "present": "done", "save": "done"})
        working = {s["region"] for s in self.signals() if s["state"] in ("working", "done")}
        self.assertEqual(working, {"Odyssey", "Cortex", "Kosmos", "Synapse", "Axiom", "Eidos"})
        self.assertEqual(json.loads(self.tool("pulse.py", "check", done.handoff["head"]).stdout)["problems"], [])

    def test_stable_tasks_leave_out_labs_steps(self):
        self.init()
        self.assertFalse({"limit", "climb", "observe", "evolve"} & set(self.state()["waiting"]))
        self.assertEqual(len(self.state()["waiting"]), 8)

    def test_a_task_record_lights_cortex_only_if_it_searched(self):
        self.init()
        self.assertNotIn("Cortex", {s["region"] for s in self.signals()})
        self.save(thread="other")
        record = self.init()
        self.assertIn(("Cortex", "search", "done"), self.lit())
        self.assertEqual(record["next"]["step"], "recall", "An automatic search replaced the agent's own search")

    def test_failed_and_unfinished_work_never_settles_a_step(self):
        self.init()
        self.find()
        self.tool("cortex.py", "--db", self.cortex, "read", "0" * 64, ok=False)
        done = self.tool("cortex.py", "--db", self.cortex, "save", text="not JSON", ok=False)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(self.lit()[-1], ("Cortex", "save", "failed"))
        self.assertIn("save", self.state()["waiting"])
        claim = self.tool("axiom.py", "--repo", self.repo, "checkpoint", "stays", "a.txt", "otter", "2").stdout
        done = self.tool("axiom.py", "--repo", self.repo, "review", text=claim)
        self.assertIn('"needs_review": true', done.stdout)
        self.tool("axiom.py", "--repo", self.repo, "review", text="")
        self.assertIn("check", self.state()["waiting"], "A review that checked nothing or failed settled its step")

    def test_a_killed_run_never_looks_done(self):
        self.init()
        code = "import os, pulse; pulse.call(lambda: (pulse.start('Cortex', 'find'), os._exit(9)))"
        with mock.patch.dict(os.environ, {"DARVIS_BRAIN": str(self.brain), "T3CODE_THREAD_ID": "one"}):
            for name in pulse.SESSION[1:]:
                os.environ.pop(name, None)
            subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT)
        self.assertEqual(self.lit()[-1], ("Cortex", "find", "working"))
        self.assertIn("recall", self.state()["waiting"])

    def test_ctrl_c_is_recorded_as_failed(self):
        self.init()
        code = ("import signal, pulse; "
                "pulse.call(lambda: (pulse.start('Cortex', 'find'), signal.raise_signal(signal.SIGINT)))")
        env = {k: v for k, v in os.environ.items() if k not in (*pulse.SESSION, "DARVIS_INSTANCE")}
        done = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60,
                              env=env | {"DARVIS_BRAIN": str(self.brain), "T3CODE_THREAD_ID": "one"})
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("KeyboardInterrupt", done.stderr)
        self.assertEqual(self.lit()[-2:], [("Cortex", "find", "working"), ("Cortex", "find", "failed")])
        self.assertIn("recall", self.state()["waiting"])

    def test_a_nested_run_stays_in_its_own_instance_when_another_is_chosen(self):
        # Without this, a new task's Cortex search would light up the older task.
        older = self.init(thread="old")["instance"]
        self.save(thread="old")
        before = len(self.signals())
        newer = self.init(DARVIS_INSTANCE=older)["instance"]
        self.assertNotEqual(newer, older)
        added = self.signals()[before:]
        self.assertEqual({s["instance"] for s in added}, {newer})
        self.assertEqual([s["region"] for s in added], ["Odyssey", "Cortex", "Cortex", "Odyssey"])

    def record_here(self):
        """Record in this process, with only this test's settings."""
        clean = {k: v for k, v in os.environ.items() if k not in (*pulse.SESSION, "DARVIS_INSTANCE")}
        for patch in (mock.patch.dict(os.environ, clean | {"DARVIS_BRAIN": str(self.brain), "T3CODE_THREAD_ID": "one"},
                                      clear=True), mock.patch.object(pulse, "waited", 0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(pulse.atexit.unregister, pulse.hand_off)

    def test_work_inside_an_unrecorded_run_is_not_recorded_elsewhere(self):
        older = self.init()["instance"]
        before = len(self.signals())
        self.record_here()

        def outer():
            # An unknown parent stops the outer run from being recorded. Recording then works again.
            pulse.start("Odyssey", "init", parent="f" * 64)
            pulse.call(lambda: pulse.start("Cortex", "search"))

        with mock.patch.object(pulse, "report") as report:
            pulse.call(outer)
        self.assertEqual(report.call_count, 1)
        self.assertEqual(len(self.signals()), before, "Nested work was recorded in " + older)

    def test_saving_ends_before_planning_starts(self):
        # Planning gets slower as a task grows, so it must not hold up other tools that are saving.
        self.record_here()
        real, planned = pulse.plan, []

        def planning(db, instance):
            with closing(sqlite3.connect(self.brain / "brain.sqlite", timeout=0)) as other:
                other.execute("BEGIN IMMEDIATE")
                other.rollback()
            planned.append(instance)
            return real(db, instance)

        with mock.patch.object(pulse, "plan", planning), mock.patch.object(pulse, "report") as report:
            pulse.call(lambda: pulse.start("Cortex", "find") and None)
        self.assertEqual((len(planned), report.call_count), (2, 0))

    def test_a_clock_moved_back_keeps_events_in_order(self):
        self.record_here()
        later = pulse.now()
        for clock in (later, later - 60_000, later - 30_000):
            with mock.patch.object(pulse, "now", lambda clock=clock: clock):
                pulse.call(lambda: pulse.start("Cortex", "find") and None)
        self.assertEqual([s["at"] for s in self.signals()], [later] * 6)
        self.assertEqual(pulse.check()["problems"], [])

    def test_steps_can_only_be_skipped_or_blocked_with_a_fixed_reason(self):
        self.tool("pulse.py", "skip", "pin", "--why", "not-needed", ok=False)
        self.init()
        for args in (["skip", "recall", "--why", "not-needed"], ["skip", "pin,save", "--why", "not-needed"],
                     ["skip", "nonsense", "--why", "not-needed"], ["skip", "pin", "--why", SECRET],
                     ["skip", "pin", "--why", "failed"], ["skip", "pin"], ["done", "pin"]):
            self.assertNotEqual(self.tool("pulse.py", *args, ok=False).returncode, 0, args)
        self.assertEqual(self.state()["settled"], {})
        self.tool("pulse.py", "skip", "pin", "--why", "not-needed")
        self.assertNotEqual(self.tool("pulse.py", "skip", "pin", "--why", "not-needed", ok=False).returncode, 0)
        self.tool("pulse.py", "block", "save", "--why", "needs-approval")
        self.assertEqual(self.state()["settled"], {"pin": "skipped", "save": "blocked"})
        self.assertFalse({"Synapse", "Cortex"} & {s["region"] for s in self.signals() if s["state"] in ("working", "done")})

    def test_help_and_rejected_arguments_are_not_use(self):
        self.tool("odyssey.py", "roadmap", "--help")
        for name in ("cortex", "synapse", "axiom", "chimera", "evolve", "kosmos", "eidos", "metron", "odyssey", "pulse"):
            self.tool(name + ".py", "--help")
            self.tool(name + ".py", "--nonsense", ok=False)
        self.tool("pulse.py", "run", "Homeostasis", "--help")
        self.assertFalse(self.brain.exists())

    def test_every_other_tool_records_its_region(self):
        self.tool("chimera.py", "trial", "a", "b")
        self.tool("chimera.py", "score", text="{}", ok=False)
        self.tool("metron.py", "judge", self.root / "missing", self.root / "missing", ok=False)
        self.tool("eidos.py", "readme", "--check")
        self.tool("odyssey.py", "roadmap", "--region", "Cortex")
        trial = {"case": "one", "kind": "incident", "baseline": 2, "candidate": 1, "correct": True}
        packet = {"tree": "0" * 40, "mode": "regevolve", "target": "t", "change": "c", "metric": "m",
                  "evaluator": "e", "parents": [], "trials": [trial, {**trial, "case": "two", "kind": "holdout"}]}
        done = self.tool("evolve.py", "--db", self.cortex, text=json.dumps(packet))
        self.assertEqual(done.handoff["handles"]["Evolution"], [json.loads(done.stdout)["handle"]])
        self.assertEqual([x for x in self.lit() if x[2] != "working"], [
            ("Chimera", "trial", "done"), ("Chimera", "score", "failed"), ("Metron", "judge", "failed"),
            ("Eidos", "check", "done"), ("Odyssey", "roadmap", "done"), ("Evolution", "record", "done")])

    def test_pinned_tools_record_through_pulse(self):
        self.init("--mode", "Labs")
        db = ["--db", self.root / "shared.sqlite"]
        plain = self.tool("homeostasis.py", *db, "configure", "demo", "trial", "100", "100", "100")
        wrapped = self.tool("pulse.py", "run", "Homeostasis", *db, "configure", "demo", "trial", "100", "100", "100")
        self.assertEqual((wrapped.stdout, wrapped.returncode), (plain.stdout, plain.returncode))
        plain = self.tool("homeostasis.py", *db, "run", "missing", ok=False)
        wrapped = self.tool("pulse.py", "run", "Homeostasis", *db, "run", "missing", ok=False)
        self.assertEqual((wrapped.stdout, wrapped.returncode), (plain.stdout, plain.returncode))
        self.assertEqual([x for x in self.lit() if x[0] == "Homeostasis" and x[2] != "working"],
                         [("Homeostasis", "configure", "done"), ("Homeostasis", "run", "failed")])
        self.assertIn("limit", self.state()["waiting"])

    def test_every_step_matches_a_real_tool(self):
        spec = pulse.circuit()
        regions = {r["id"] for r in json.loads((ROOT / "docs/ascension/registry.json").read_text("utf8"))["regions"]}
        self.assertEqual(len({s["id"] for s in spec["steps"]}), len(spec["steps"]))
        for step in spec["steps"]:
            self.assertIn(step["region"], regions)
            for name in pulse.re.findall(r"\b(\w+\.py)\b", step["command"]):
                self.assertTrue((ROOT / name).is_file(), name)
        for region, script in spec["scripts"].items():
            self.assertIn(region, regions)
            shown = self.tool(script["file"], "--help").stdout
            for action in script["actions"]:
                self.assertIn(action, shown)

    # Recording

    def test_recording_problems_never_change_a_tool(self):
        self.save()
        expected = self.find(DARVIS_BRAIN="off")
        self.assertIsNone(expected.handoff)
        path = self.brain / "brain.sqlite"
        good = self.pack()

        def same(label):
            for run in (self.find, lambda **k: self.tool("cortex.py", "--db", self.cortex, "read", "0" * 64, ok=False, **k)):
                normal = run(DARVIS_BRAIN="off")
                began = time.monotonic()
                done = run()
                taken = time.monotonic() - began
                self.assertEqual((done.stdout, done.returncode), (normal.stdout, normal.returncode), label)
                self.assertIn("did not record", done.stderr, label)
                self.assertLess(taken, 4, label)  # About 2 seconds, plus starting Python on a busy machine.

        self.put(b"not a database" * 100)
        same("broken")
        self.put(good)
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA user_version=99")
        same("newer")
        self.assertEqual(self.rows("PRAGMA user_version"), [(99,)])
        self.put(good)
        path.chmod(0o444)
        if os.name == "nt" or os.geteuid():
            same("read-only")
        path.chmod(0o666)
        with closing(sqlite3.connect(path)) as db:
            db.execute("BEGIN EXCLUSIVE")
            same("locked")
        self.brain.rename(self.root / "moved")
        self.brain.write_text("a file, not a folder")
        same("no folder")

    def test_one_process_waits_no_longer_than_its_limit(self):
        with mock.patch.dict(os.environ, {"DARVIS_BRAIN": str(self.brain), "T3CODE_THREAD_ID": "one"}), \
                mock.patch.object(pulse, "waited", 0), mock.patch.object(pulse, "report") as report:
            pulse.call(lambda: pulse.start("Cortex", "find") and None)
            with closing(sqlite3.connect(self.brain / "brain.sqlite")) as db:
                db.execute("BEGIN EXCLUSIVE")
                began = time.monotonic()
                for _ in range(6):
                    pulse.call(lambda: pulse.start("Cortex", "find") and None)
                self.assertLess(time.monotonic() - began, 2)
            self.assertEqual(report.call_count, 6)
            pulse.atexit.unregister(pulse.hand_off)

    def test_changed_history_is_found(self):
        self.init()
        self.find()
        head = self.save().handoff["head"]
        self.init(thread="two")
        path = self.brain / "brain.sqlite"
        self.assertEqual(json.loads(self.tool("pulse.py", "check", head).stdout)["problems"], [])
        good = self.pack()
        last, before = [e for e, in self.rows("SELECT event FROM signals WHERE instance=(SELECT instance FROM signals "
                                              "WHERE event=?) ORDER BY seq DESC LIMIT 2", head)]
        seq = self.rows("SELECT seq FROM signals WHERE event=?", last)[0][0]
        rewind = f"UPDATE instances SET head='{before}' WHERE head='{last}'"
        edits = {
            "detail": "UPDATE artifacts SET payload=replace(payload, '\"Cortex\"', '\"Axiom\"')",
            "deleted event": f"DELETE FROM signals WHERE seq={seq}",
            "deleted end": f"DELETE FROM signals WHERE seq={seq}; {rewind}",
            "deleted end and event": f"DELETE FROM signals WHERE seq={seq}; DELETE FROM artifacts WHERE handle='{last}'; {rewind}",
            "reordered": "UPDATE signals SET seq=-1 WHERE seq=1; UPDATE signals SET seq=1 WHERE seq=2; "
                         "UPDATE signals SET seq=2 WHERE seq=-1",
            "moved to another instance": "UPDATE signals SET instance=(SELECT MAX(id) FROM instances)",
            "deleted instance": "DELETE FROM instances WHERE rowid=1",
            "head": "UPDATE instances SET head=NULL",
            "time": "UPDATE instances SET last=last+1",
            "extra event": "INSERT INTO artifacts SELECT 'x', payload FROM artifacts LIMIT 1",
            # These two leave every link intact, so only one check can find each of them.
            "changed value": "UPDATE artifacts SET payload=replace(payload, '\"Stable\"', '\"Audit\"')",
            "whole instance": "CREATE TEMP TABLE gone AS SELECT id FROM instances ORDER BY rowid DESC LIMIT 1; "
                              "CREATE TEMP TABLE old AS SELECT event FROM signals WHERE instance IN gone; "
                              "DELETE FROM artifacts WHERE handle IN (SELECT json_extract(payload, '$.depends[#-1]') "
                              "FROM artifacts WHERE handle IN old); DELETE FROM artifacts WHERE handle IN old; "
                              "DELETE FROM artifacts WHERE handle IN gone; DELETE FROM signals WHERE event IN old; "
                              "DELETE FROM instances WHERE id IN gone",
        }
        for label, sql in edits.items():
            self.put(good)
            with closing(sqlite3.connect(path)) as db:
                db.executescript(sql)
                self.assertGreater(db.total_changes, 0, label)
            done = self.tool("pulse.py", "check", ok=False)
            self.assertEqual(done.returncode, 1, label)
            self.assertTrue(json.loads(done.stdout)["problems"], label)

    def test_a_saved_head_exposes_a_consistent_rebuild(self):
        self.init()
        head = self.find().handoff["head"]
        for path in self.brain.glob("brain.sqlite*"):
            path.unlink()
        self.init()
        self.assertEqual(json.loads(self.tool("pulse.py", "check").stdout)["problems"], [])
        done = self.tool("pulse.py", "check", head, ok=False)
        self.assertEqual(done.returncode, 1)
        self.assertIn("rebuilt", done.stdout)

    def test_no_private_text_is_saved(self):
        self.save(thread="private-thread")
        self.init(thread="private-thread", CLAUDE_CODE_SESSION_ID="private-session")
        self.find("private-word", "private-other", thread="private-thread", CLAUDE_CODE_SESSION_ID="private-session")
        self.tool("pulse.py", "run", "Homeostasis", "--db", self.root / "x.sqlite", "run", "private-word", ok=False,
                  thread="private-thread")
        self.tool("pulse.py", "run", "Homeostasis", "private-word", ok=False, thread="private-thread")
        saved = b"".join(path.read_bytes() for path in self.brain.iterdir()).lower()
        for text in (SECRET, "private-", "otter", str(self.root), self.root.as_posix(), self.root.name, "darvis_brain",
                     synapse.digest(SECRET), pulse.hashlib.sha256(SECRET.encode()).hexdigest(), os.environ.get("USERNAME")):
            if text:
                self.assertNotIn(text.lower().encode(), saved, text)

    def test_save_help_shows_the_finding_format(self):
        shown = self.tool("cortex.py", "save", "--help").stdout
        for field in ("project", "claim", "status", "evidence", "next", "tags", "supersedes", "proven"):
            self.assertIn(field, shown)


if __name__ == "__main__":
    unittest.main()
