"""Core rules of the twelve newer regions, run through their real command lines."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HANDLE = re.compile(r"^[0-9a-f]{64}$")


class Regions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.db = self.dir / "regions.sqlite"

    def tearDown(self):
        self.temp.cleanup()

    def tool(self, name, *args, ok=True):
        env = {**os.environ, "DARVIS_BRAIN": "off", "PYTHONIOENCODING": "utf-8"}
        env.pop("DARVIS_INSTANCE", None)
        done = subprocess.run([sys.executable, "-B", str(ROOT / name), "--db", str(self.db), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
        if not ok:
            self.assertNotEqual(done.returncode, 0, done.stdout)
            return done.stderr
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        if "handle" in result:
            self.assertRegex(result["handle"], HANDLE)
        return result

    def file(self, name, content):
        path = self.dir / name
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    # Telos

    def test_telos_rejects_broader_child_scope_and_child_of_replaced_parent(self):
        parent = self.tool("telos.py", "set", "--objective", "Model traffic", "--scope", "model,tests")["handle"]
        child = self.tool("telos.py", "child", parent, "--objective", "Write tests", "--scope", "tests")
        self.assertEqual(child["parent"], parent)
        self.assertIn("broader", self.tool("telos.py", "child", parent, "--objective", "x", "--scope", "tests,deploy",
                                           ok=False))
        self.tool("telos.py", "replace", parent, "--objective", "Model traffic v2", "--scope", "model,tests,docs")
        self.assertIn("stale", self.tool("telos.py", "child", parent, "--objective", "y", "--scope", "tests", ok=False))
        check = self.tool("telos.py", "check", child["handle"])
        self.assertFalse(check["valid"])
        self.assertEqual(check["replaced"], [parent])

    # Kairos

    def test_kairos_suppresses_repeat_and_holds_unrelated_low_urgency(self):
        goal = self.tool("telos.py", "set", "--objective", "Calibrate the traffic model", "--scope", "model")["handle"]
        first = self.tool("kairos.py", "notice", "--text", "Build failed!", "--urgency", 3, "--objective", goal)
        self.assertEqual(first["decision"], "delivered")
        self.assertEqual(self.tool("kairos.py", "notice", "--text", "build  FAILED", "--urgency", 3)["decision"],
                         "suppressed")
        self.assertEqual(self.tool("kairos.py", "notice", "--text", "New font available", "--urgency", 0,
                                   "--objective", goal)["decision"], "held")
        self.assertEqual(self.tool("kairos.py", "notice", "--text", "Traffic data refreshed", "--urgency", 0,
                                   "--objective", goal)["decision"], "delivered")
        # A held notice does not suppress the same notice later.
        self.assertEqual(self.tool("kairos.py", "notice", "--text", "New font available", "--urgency", 2)["decision"],
                         "delivered")

    # Noesis

    def test_noesis_pins_prediction_to_commit_and_scores_it(self):
        repo = self.dir / "repo"
        repo.mkdir()
        git = lambda *a: subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True)
        git("init", "-q")
        (repo / "a.py").write_text("def grow(x):\n    return x\n")
        (repo / "b.py").write_text("from a import grow\n")
        (repo / "c.py").write_text("print('grower')\n")
        git("add", ".")
        git("-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "one")
        head = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        guess = self.tool("noesis.py", "predict", "--repo", repo, "--symbol", "grow")
        self.assertEqual(guess["commit"], head)
        self.assertEqual(guess["predicted"], ["a.py", "b.py"])
        score = self.tool("noesis.py", "score", guess["handle"], "--actual", "a.py,c.py")
        self.assertEqual((score["precision"], score["recall"], score["missed"]), (0.5, 0.5, ["c.py"]))

    # Oracle

    def test_oracle_reuses_fresh_and_refreshes_stale_or_changed(self):
        page = self.file("page.txt", "Speed-flow curves follow the BPR function.")
        url = "https://example.org/bpr"
        self.assertEqual(self.tool("oracle.py", "reuse", "--url", url)["state"], "missing")
        cited = self.tool("oracle.py", "cite", "--url", url, "--file", page, "--question", "Which curve?")
        fresh = self.tool("oracle.py", "reuse", "--url", url, "--file", page)
        self.assertEqual((fresh["state"], fresh["handle"]), ("fresh", cited["handle"]))
        self.assertEqual(self.tool("oracle.py", "reuse", "--url", url, "--max-age", 0)["state"], "stale")
        changed = self.file("page2.txt", "Speed-flow curves follow Akcelik's function.")
        self.assertEqual(self.tool("oracle.py", "reuse", "--url", url, "--file", changed)["state"], "changed")
        self.assertIn("http", self.tool("oracle.py", "cite", "--url", "file:///x", "--file", page, "--question", "q",
                                        ok=False))

    # Phronesis

    def test_phronesis_keeps_ranges_flags_cheaper_option_and_records_outcome(self):
        options = self.file("options.json", [
            {"name": "agent model", "benefit": [60, 100], "cost": 30, "risk": 0.2, "reversible": True},
            {"name": "queue model", "benefit": [50, 80], "cost": 10, "risk": 0.1, "reversible": True},
            {"name": "lookup table", "benefit": [5, 10], "cost": 1, "risk": 0, "reversible": True},
            {"name": "simple queue", "benefit": [30, 55], "cost": 4, "risk": 0.3, "reversible": True},
        ])
        decision = self.tool("phronesis.py", "weigh", "--objective", "Pick a model", "--options", options)
        self.assertEqual(decision["pick"], "queue model")
        self.assertEqual(decision["value"], [35.0, 62.0])
        self.assertEqual(decision["cheaper_alternatives"], ["simple queue"])  # Not the lookup table: no overlap.
        self.assertEqual(decision["uncertain_against"], ["agent model"])
        swapped = self.file("swapped.json", [
            {"name": "big", "benefit": [90, 100], "cost": 20, "risk": 0, "reversible": False},
            {"name": "small", "benefit": [80, 95], "cost": 5, "risk": 0, "reversible": True},
        ])
        self.assertEqual(self.tool("phronesis.py", "weigh", "--objective", "o", "--options", swapped)
                         ["cheaper_alternatives"], [])  # The pick is already the cheaper one.
        outcome = self.tool("phronesis.py", "outcome", decision["handle"], "--value", 70, "--note", "measured")
        self.assertEqual((outcome["option"], outcome["picked"], outcome["within"]), ("queue model", True, False))
        other = self.tool("phronesis.py", "outcome", decision["handle"], "--value", 40, "--option", "agent model",
                          "--note", "measured the runner-up")
        self.assertEqual((other["picked"], other["predicted"], other["within"]), (False, [18.0, 50.0], True))
        self.assertIn("No option", self.tool("phronesis.py", "outcome", decision["handle"], "--value", 1, "--option",
                                             "nope", "--note", "n", ok=False))
        bad = self.file("bad.json", [{"name": "x", "benefit": [5, 1], "cost": 0, "risk": 0}, {"name": "y",
                                     "benefit": [1, 2], "cost": 0, "risk": 0}])
        self.assertIn("Invalid", self.tool("phronesis.py", "weigh", "--objective", "o", "--options", bad, ok=False))

    # Praxis

    def test_praxis_refuses_outside_root_dry_runs_checks_and_skips_done_work(self):
        root = self.dir / "root"
        root.mkdir()
        content = self.file("content.txt", "hello")
        run = lambda *a, ok=True: self.tool("praxis.py", "run", "--root", root, *a, ok=ok)
        self.assertIn("outside", run("--op", "write", "--path", "../escape.txt", "--content-file", content, ok=False))
        self.assertFalse((self.dir / "escape.txt").exists())
        (root / "out").mkdir()
        sibling = root / "out/a.txt.praxis"
        sibling.write_text("unrelated")
        dry = run("--op", "write", "--path", "out/a.txt", "--content-file", content, "--dry-run")
        self.assertEqual(dry["state"], "would-change")
        self.assertFalse((root / "out/a.txt").exists())
        self.assertEqual(run("--op", "write", "--path", "out/a.txt", "--content-file", content)["state"], "changed")
        self.assertEqual((root / "out/a.txt").read_text(), "hello")
        self.assertEqual(sibling.read_text(), "unrelated")
        self.assertEqual(run("--op", "write", "--path", "out/a.txt", "--content-file", content)["state"], "already-done")
        self.assertEqual(run("--op", "copy", "--path", "b.txt", "--source", "out/a.txt")["state"], "changed")
        self.assertEqual(run("--op", "mkdir", "--path", "out")["state"], "already-done")

    # Hermes

    def test_hermes_keeps_all_evidence_in_both_styles(self):
        findings = self.file("findings.json", [
            {"claim": "Queue model fits", "evidence": ["RMSE 4.1 on held-out day", "commit abc123"], "next": "tune"},
            {"claim": "Agent model is slower", "evidence": ["12 s vs 0.3 s median"], "status": "proven"},
        ])
        concise = self.tool("hermes.py", "brief", "--findings", findings, "--style", "concise")
        expanded = self.tool("hermes.py", "brief", "--findings", findings, "--style", "expanded")
        self.assertLess(concise["words"], expanded["words"])
        import sqlite3
        db = sqlite3.connect(self.db)
        for result in (concise, expanded):
            text = json.loads(db.execute("SELECT payload FROM artifacts WHERE handle=?",
                                         (result["handle"],)).fetchone()[0])["text"]
            for evidence in ("RMSE 4.1 on held-out day", "commit abc123", "12 s vs 0.3 s median"):
                self.assertIn(evidence, text)
        db.close()
        empty = self.file("empty.json", [{"claim": "unsupported", "evidence": []}])
        self.assertIn("evidence", self.tool("hermes.py", "brief", "--findings", empty, ok=False))

    # Aesthesis

    def test_aesthesis_separates_projects_and_usability(self):
        self.tool("aesthesis.py", "prefer", "--project", "sim", "--aspect", "color", "--value", "dark teal")
        self.tool("aesthesis.py", "prefer", "--project", "sim", "--aspect", "color", "--value", "warm amber")
        self.tool("aesthesis.py", "prefer", "--project", "car", "--aspect", "color", "--value", "red")
        self.tool("aesthesis.py", "usability", "--project", "sim", "--note", "Legend too small to read")
        profile = self.tool("aesthesis.py", "profile", "--project", "sim")
        self.assertEqual(profile["preferences"], {"color": "warm amber"})
        self.assertEqual([r["value"] for r in profile["replaced"]], ["dark teal"])
        self.assertEqual(profile["usability"], ["Legend too small to read"])
        self.assertEqual(self.tool("aesthesis.py", "profile", "--project", "car")["usability"], [])

    # Capillary

    def test_capillary_finds_overlapping_skills(self):
        for name, text in {"a": "Review pull requests for correctness bugs and style",
                           "b": "Review pull requests for correctness bugs",
                           "c": "Render charts and dashboards"}.items():
            (self.dir / "skills" / name).mkdir(parents=True)
            (self.dir / "skills" / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {text}\n---\nBody\n")
        result = self.tool("capillary.py", "inventory", "--dir", self.dir / "skills")
        self.assertEqual(result["skills"], 3)
        self.assertEqual([p["skills"] for p in result["overlaps"]], [["a", "b"]])

    # Shakespeare

    def test_shakespeare_recommends_only_a_correct_candidate_beyond_margin(self):
        slow = self.file("slow.py", "import time; time.sleep(0.25); print(42)")
        fast = self.file("fast.py", "print(42)")
        wrong = self.file("wrong.py", "print(41)")
        check = self.file("check.py", "import sys; sys.exit(sys.stdin.read().strip() != '42')")
        duel = lambda base, cand: self.tool("shakespeare.py", "duel", "--baseline", f"{sys.executable} {base}",
                                            "--candidate", f"{sys.executable} {cand}",
                                            "--check", f"{sys.executable} {check}", "--runs", 3)
        self.assertEqual(duel(slow, fast)["decision"], "recommend")
        held = duel(slow, wrong)
        self.assertEqual(held["decision"], "hold")
        self.assertIn("candidate failed the check", held["reasons"])
        self.assertEqual(duel(fast, slow)["decision"], "hold")

    # Psychotic and Alchemy

    def test_psychotic_gives_falsifiable_hypotheses_from_fixed_operators(self):
        result = self.tool("psychotic.py", "invent", "--problem", "Model city traffic", "--assumption",
                           "drivers pick shortest routes", "--assumption", "demand is constant", "--metric", "RMSE")
        self.assertEqual(result["generator"], "fixed operators")
        self.assertGreaterEqual(len(result["hypotheses"]), 5)
        for h in result["hypotheses"]:
            self.assertIn("Falsified if", h["test"])
            self.assertIn("RMSE", h["test"])
        again = self.tool("psychotic.py", "invent", "--problem", "Model city traffic", "--assumption",
                          "drivers pick shortest routes", "--assumption", "demand is constant", "--metric", "RMSE")
        self.assertEqual(again["hypotheses"], result["hypotheses"])  # Fixed operators are repeatable.

    def test_alchemy_freezes_constraints_and_refuses_changed_ones(self):
        ideas = self.tool("psychotic.py", "invent", "--problem", "p", "--assumption", "a", "--metric", "RMSE")
        exp = self.tool("alchemy.py", "refine", ideas["handle"], "--index", 0, "--baseline", 10, "--direction", "lower",
                        "--margin", 0.1, "--constraint", "same data", "--constraint", "under 1 s")
        self.assertRegex(exp["frozen"], HANDLE)
        self.assertIn("changed", self.tool("alchemy.py", "result", exp["handle"], "--value", 5, "--frozen", "0" * 64,
                                           "--note", "n", ok=False))
        self.assertTrue(self.tool("alchemy.py", "result", exp["handle"], "--value", 9, "--frozen", exp["frozen"],
                                  "--note", "n")["supported"])
        self.assertFalse(self.tool("alchemy.py", "result", exp["handle"], "--value", 9.5, "--frozen", exp["frozen"],
                                   "--note", "n")["supported"])
        self.assertIn("not a Psychotic", self.tool("alchemy.py", "refine", exp["handle"], "--index", 0, "--baseline", 1,
                                                   "--direction", "lower", "--constraint", "c", ok=False))


if __name__ == "__main__":
    unittest.main()
