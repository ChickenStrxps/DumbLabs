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

    # Findings from the independent review

    def settled(self, **settings):
        return self.state(**settings)["settled"]

    def wrapped(self, region, *args, **settings):
        return self.tool("pulse.py", "run", region, "--db", self.root / "shared.sqlite", *args, **settings)

    def test_no_form_of_help_is_recorded_through_pulse(self):
        for region, action in (("Homeostasis", "run"), ("Sisyphus", "apply"), ("Aisthesis", "consume")):
            for flag in ("-h", "--help", "--hel", "--h", "-hh"):
                self.assertIn("usage:", self.wrapped(region, action, flag).stdout)
            self.wrapped(region, action, ok=False)
        self.assertFalse(self.brain.exists())

    def test_homeostasis_settles_only_when_it_hashes_a_file(self):
        self.init("--mode", "Labs")
        self.wrapped("Homeostasis", "configure", "demo", "trial", "100", "100", "100")
        for job in ("cancelled", "stuck", "real"):
            self.wrapped("Homeostasis", "reserve", "demo", "trial", job, self.repo / "a.txt", "20")
        self.wrapped("Homeostasis", "cancel", "cancelled")
        with closing(sqlite3.connect(self.root / "shared.sqlite")) as db, db:
            db.execute("UPDATE home_work SET state='running' WHERE id='stuck'")
        for job in ("cancelled", "stuck"):
            self.wrapped("Homeostasis", "run", job)
            self.assertNotIn("limit", self.settled())
        done = self.wrapped("Homeostasis", "run", "real")
        self.assertEqual(json.loads(done.stdout)["state"], "finished")
        self.assertEqual(self.settled()["limit"], "done")
        # Another task cannot use that finished work as its own.
        self.init("--mode", "Labs", thread="two")
        self.assertEqual(self.wrapped("Homeostasis", "run", "real", thread="two").stdout, done.stdout)
        self.assertNotIn("limit", self.settled(thread="two"))

    def test_sisyphus_and_aisthesis_settle_only_on_real_results(self):
        def apply(campaign, action, **settings):
            args = (campaign, action, "--actor", "local")
            approval = json.loads(self.wrapped("Sisyphus", "preview", *args, **settings).stdout)["approval"]
            again = lambda **other: self.wrapped("Sisyphus", "apply", *args, "--approval", approval, **other)
            return again(**settings), again

        self.init("--mode", "Labs")
        prepare = ("prepare", self.repo, "demo", "python", "a.txt", "otter")
        campaign = json.loads(self.wrapped("Sisyphus", *prepare).stdout)["campaign"]
        self.wrapped("Aisthesis", "grant", "watcher", campaign, "step.complete", "step.running")
        apply(campaign, "start")
        self.wrapped("Aisthesis", "consume", "watcher")
        self.assertEqual(self.settled(), {})
        done, again = apply(campaign, "step")
        self.assertIn("receipt", json.loads(done.stdout)["results"][-1])
        self.assertEqual(self.settled(), {"climb": "done"})
        self.assertTrue(json.loads(self.wrapped("Aisthesis", "consume", "watcher").stdout)["observations"])
        self.assertEqual(self.settled(), {"climb": "done", "observe": "done"})
        # Another task cannot repeat the request and count its result.
        self.init("--mode", "Labs", thread="two")
        again(thread="two")
        self.assertEqual(self.settled(thread="two"), {})

        # Pausing a campaign does no step, even though its result still shows an earlier receipt.
        self.init("--mode", "Labs", thread="pause")
        pausing = json.loads(self.wrapped("Sisyphus", "prepare", self.repo, "demo", "python", "a.txt", "otter", "heron",
                                          thread="two").stdout)["campaign"]
        apply(pausing, "start", thread="two")
        apply(pausing, "step", thread="two")
        paused, _ = apply(pausing, "checkpoint", thread="pause")
        self.assertIn("receipt", json.loads(paused.stdout)["results"][-1])
        self.assertEqual(self.settled(thread="pause"), {})

        self.init("--mode", "Labs", thread="three")
        other = self.make("moved")
        failing = json.loads(self.wrapped("Sisyphus", "prepare", other, "demo", "python", "a.txt", "badger",
                                          thread="three").stdout)["campaign"]
        apply(failing, "start", thread="three")
        other.rename(self.root / "gone")
        done, _ = apply(failing, "step", thread="three")
        self.assertIn("failure", json.loads(done.stdout)["results"][-1])
        self.assertEqual(self.lit()[-1], ("Sisyphus", None, "failed"))
        self.assertEqual(self.settled(thread="three"), {})

    def test_a_child_with_its_parents_thread_id_never_takes_the_thread(self):
        parent = self.init()["instance"]
        child = self.init("--parent", parent)["instance"]
        grandchild = self.init("--parent", child, DARVIS_INSTANCE=child)["instance"]
        self.assertEqual(self.find().handoff["instance"], parent)
        for one in (child, grandchild):
            self.assertEqual(self.find(DARVIS_INSTANCE=one).handoff["instance"], one)
        own = self.init("--parent", parent, thread="own")["instance"]
        self.assertEqual(self.find(thread="own").handoff["instance"], own)

    def test_a_failed_init_leaves_the_running_task_in_place(self):
        task = self.init()["instance"]
        failed = self.tool("odyssey.py", "init", "--repo", self.root / "missing", "--objective", "x",
                           "--db", self.cortex, ok=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIsNone(failed.handoff)
        self.assertIn(("Odyssey", "init", "failed"), self.lit())
        self.assertEqual(self.find().handoff["instance"], task)

    def test_projects_with_one_name_are_told_apart_by_place(self):
        def checkpoint(repo):
            return self.tool("axiom.py", "--repo", repo, "checkpoint", "stays", "a.txt", "otter", "1").handoff["instance"]

        one = self.make("one", "https://person:hunter2@example.invalid/owner-one/app.git")
        same = self.make("same", "git@example.invalid:owner-one/app")
        other = self.make("other", "https://example.invalid/owner-two/app")
        subprocess.run(["git", "-C", str(one), "worktree", "add", "-q", str(self.root / "tree")],
                       check=True, capture_output=True)
        first = checkpoint(one)
        self.assertEqual([checkpoint(same), checkpoint(self.root / "tree")], [first, first])
        second = checkpoint(other)
        self.assertNotEqual(second, first)
        self.assertEqual([self.instance(i)["project"] for i in (first, second)], ["app", "app"])
        self.assertNotEqual(pulse.identity(self.root), pulse.identity(self.brain))
        # The address is hashed with the instance, and the hash is in no record.
        for instance, place in self.rows("SELECT instance, place FROM places"):
            self.assertRegex(place, "^[0-9a-f]{64}$")
            self.assertEqual(self.rows("SELECT COUNT(*) FROM artifacts WHERE instr(payload, ?)", place), [(0,)])
        self.assertNotIn(b"owner-one", self.pack())
        # An instance saved before places existed still joins by name.
        with closing(sqlite3.connect(self.brain / "brain.sqlite")) as db, db:
            db.execute("DROP TABLE places")
        self.assertEqual(checkpoint(one), second)

    def test_a_project_name_never_comes_from_a_host_or_home_folder(self):
        for n, remote in enumerate(("https://host.invalid/TOKENMARK", "host.invalid:TOKENMARK",
                                    "ssh://git@host.invalid:22/TOKENMARK", "https://TOKENMARK@host.invalid/",
                                    "git@host.invalid:/TOKENMARK.git", "//host.invalid/TOKENMARK", "/TOKENMARK",
                                    "git+ssh://host.invalid/TOKENMARK", "TOKENMARK",
                                    "https://host.invalid/owner/app?key=TOKENMARK")):
            self.assertEqual(pulse.project(self.make(f"plain{n}", remote)), f"plain{n}", remote)
        for n, remote in enumerate(("https://host.invalid/owner/App.git/", "host.invalid:owner/App", "C:/work/App",
                                    "ssh://git@host.invalid:22/group/owner/App.git")):
            self.assertEqual(pulse.project(self.make(f"named{n}", remote)), "App", remote)
        home = self.make("person")
        with mock.patch.object(Path, "home", return_value=home):
            self.assertEqual(pulse.project(home), "No project")

    def test_a_closed_stderr_never_moves_text_to_stdout(self):
        expected = self.find(DARVIS_BRAIN="off").stdout
        run = ("import runpy, sys; sys.stderr = None; sys.argv = sys.argv[1:]; "
               "sys.path.insert(0, sys.argv.pop(0)); runpy.run_path(sys.argv[0], run_name='__main__')")
        (self.root / "file").write_text("x", encoding="utf8")
        for brain in (self.brain, self.root / "file"):
            env = {k: v for k, v in os.environ.items() if k not in (*pulse.SESSION, "DARVIS_INSTANCE")}
            done = subprocess.run([sys.executable, "-B", "-c", run, str(ROOT), str(ROOT / "cortex.py"), "--db",
                                   self.cortex, "find", "otter", "valve"], capture_output=True, text=True, timeout=60,
                                  env={**env, "DARVIS_BRAIN": str(brain), "T3CODE_THREAD_ID": "closed"})
            self.assertEqual((done.stdout, done.returncode), (expected, 0))
        self.assertEqual(len(self.signals()), 2)

    def test_quiet_hides_handoffs_and_problems_but_still_records(self):
        self.assertEqual(self.find(DARVIS_QUIET="1").stderr, "")
        self.assertEqual(len(self.signals()), 2)
        (self.root / "file").write_text("x", encoding="utf8")
        self.assertEqual(self.find(DARVIS_QUIET="1", DARVIS_BRAIN=str(self.root / "file")).stderr, "")

    def test_a_new_database_appears_only_when_it_is_ready(self):
        # Each process must find either no database or one that is already in write-ahead mode.
        seen, link = [], os.link

        def check(draft, path):
            with closing(sqlite3.connect(draft)) as db:
                seen.append((db.execute("PRAGMA journal_mode").fetchone()[0],
                             db.execute("PRAGMA user_version").fetchone()[0], Path(path).exists()))
            link(draft, path)

        with mock.patch.dict(os.environ, {"DARVIS_BRAIN": str(self.brain)}), mock.patch.object(os, "link", check):
            with pulse.opened():
                pass
        self.assertEqual(seen, [("wal", pulse.VERSION, False)])
        self.assertEqual([p.name for p in self.brain.iterdir() if "-" in p.name and "brain.sqlite-" not in p.name], [])
        # A drive without hard links still gets a database.
        other = self.root / "other"
        with mock.patch.dict(os.environ, {"DARVIS_BRAIN": str(other)}), mock.patch.object(os, "link", side_effect=OSError):
            with pulse.opened() as db:
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_files_are_read_before_the_database_is_locked(self):
        events, saving, repository = [], pulse.saving, pulse.repository

        @pulse.contextmanager
        def locked(db):
            with saving(db):
                events.append("lock")
                yield
            events.append("unlock")

        def reading(folder):
            events.append("read")
            return repository(folder)

        env = {"DARVIS_BRAIN": str(self.brain), "T3CODE_THREAD_ID": "files"}
        with mock.patch.dict(os.environ, env), mock.patch.object(pulse, "saving", locked), \
                mock.patch.object(pulse, "repository", reading), mock.patch.object(pulse, "running", []):
            pulse.start("Axiom", "checkpoint", self.repo)
            pulse.running.clear()
            first = len(events)
            pulse.start("Axiom", "checkpoint", self.make("second"))
        for part in (events[:first], events[first:]):
            last = len(part) - 1 - part[::-1].index("read")
            self.assertLess(last, max(n for n, e in enumerate(part) if e == "lock"))
            self.assertNotIn("read", part[max(n for n, e in enumerate(part) if e == "lock"):])

    def test_save_has_its_own_reasons_and_other_steps_cannot_use_them(self):
        self.init()
        for why in ("given-to-lead", "nothing-new", "told-not-to"):
            self.assertIn("cannot use", self.tool("pulse.py", "block", "recall", "--why", why, ok=False).stderr)
            self.assertNotEqual(self.tool("pulse.py", "skip", "save", "--why", why, ok=False).returncode, 0)
        self.assertNotEqual(self.tool("pulse.py", "skip", "save", "--why", "not-needed", ok=False).returncode, 0)
        self.tool("pulse.py", "block", "save", "--why", "given-to-lead")
        self.assertEqual(self.settled()["save"], "blocked")

    def test_tools_read_files_that_either_shell_wrote(self):
        claim = self.tool("axiom.py", "--repo", self.repo, "checkpoint", "caf\u00e9", "a.txt", "otter", "1").stdout
        finding = json.dumps({**FINDING, "claim": "otter caf\u00e9 \u2713"}, ensure_ascii=False)
        trial = {"case": "one", "kind": "incident", "baseline": 2, "candidate": 1, "correct": True}
        packet = json.dumps({"tree": "0" * 40, "mode": "regevolve", "target": "t", "change": "caf\u00e9", "metric": "m",
                             "evaluator": "e", "parents": [], "trials": [trial, {**trial, "case": "two", "kind": "holdout"}]},
                            ensure_ascii=False)
        path, handles = self.root / "input file.json", set()
        for encoding in ("utf-8", "utf-8-sig", "utf-16", "utf-16-be"):
            mark = b"\xfe\xff" if encoding == "utf-16-be" else b""

            def put(text):
                path.write_bytes(mark + text.encode(encoding))
                return path

            review = self.tool("axiom.py", "--repo", self.repo, "review", put(claim))
            self.assertFalse(any(r["needs_review"] for r in json.loads(review.stdout).values()))
            saved = json.loads(self.tool("cortex.py", "--db", self.cortex, "save", put(finding)).stdout)["handle"]
            shown = json.loads(self.tool("cortex.py", "--db", self.cortex, "read", saved).stdout)
            self.assertEqual(shown["claim"], "otter caf\u00e9 \u2713")
            handles.add(json.loads(self.tool("evolve.py", "--db", self.cortex, put(packet)).stdout)["handle"])
        self.assertEqual(len(handles), 1)

    def test_check_reports_data_that_is_not_text_and_records_outside_history(self):
        self.find()
        data = self.pack()
        for sql in ("UPDATE artifacts SET payload=CAST(payload AS BLOB)",
                    "INSERT INTO artifacts VALUES ('" + synapse.digest({"x": 1}) + "', '{\"x\":1}')"):
            self.put(data)
            with closing(sqlite3.connect(self.brain / "brain.sqlite")) as db, db:
                db.execute(sql)
            done = self.tool("pulse.py", "check", ok=False)
            self.assertEqual((done.returncode, "Traceback" in done.stderr), (1, False))
            self.assertTrue(json.loads(done.stdout)["problems"])

    def test_an_action_is_saved_only_if_the_circuit_names_it(self):
        # A pinned tool could gain an action that takes private text, so only listed names are saved.
        spec = pulse.circuit()
        spec["scripts"]["Homeostasis"]["actions"].remove("configure")
        env = {"DARVIS_BRAIN": str(self.brain), "T3CODE_THREAD_ID": "listed"}
        args = ["--db", str(self.root / "shared.sqlite"), "configure", "demo", "trial", "100", "100", "100"]
        with mock.patch.dict(os.environ, env), mock.patch.object(pulse, "circuit", return_value=spec), \
                mock.patch.object(sys, "argv", list(sys.argv)), mock.patch.object(sys, "stdout", pulse.Copy(open(os.devnull, "w"))), \
                mock.patch.object(pulse.atexit, "register"):
            self.addCleanup(sys.stdout.stream.close)
            pulse.run("Homeostasis", args)
        self.assertEqual(self.lit(), [("Homeostasis", None, "working"), ("Homeostasis", None, "done")])

    def test_save_help_shows_the_finding_format(self):
        shown = self.tool("cortex.py", "save", "--help").stdout
        for field in ("project", "claim", "status", "evidence", "next", "tags", "supersedes", "proven"):
            self.assertIn(field, shown)


if __name__ == "__main__":
    unittest.main()
