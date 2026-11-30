import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import odyssey


class OdysseyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.git("init", "-q")
        self.write("base.py", "base\n")
        self.write("tool.py", "one\n")
        self.commit()
        self.spec = {"contract": "odyssey.registry/v1", "baseline": self.git("rev-parse", "HEAD"), "relationships": {},
                     "regions": [{"id": "Base", "branch": "Test", "requires": [], "acceptance": "Works",
                                  "state": "Implemented", "paths": ["base.py"], "baseline_paths": ["base.py"]}],
                     "delivery": [{"id": "Ship", "requires": ["Base"], "acceptance": "Ships", "state": "Proposed"}]}
        self.node = self.spec["regions"][0]

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                        "-c", "core.autocrlf=false", "-C", str(self.root), *args],
                                       text=True, stderr=subprocess.DEVNULL).strip()

    def write(self, name, text):
        (self.root / name).write_text(text, encoding="utf8", newline="\n")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "change")

    def plan(self):
        registry = self.root / "registry.json"
        registry.write_text(json.dumps(self.spec), encoding="utf8")
        result = odyssey.roadmap(self.root, registry)
        registry.unlink()
        return {item["id"]: item for item in result["items"]}

    def review(self):
        self.node["review"] = {"by": "a separate reviewer", "blobs": odyssey.blobs(self.root, self.node["paths"])}

    def test_states_are_explicit_and_known(self):
        items = self.plan()
        self.assertEqual((items["Base"]["state"], items["Ship"]["state"]), ("Implemented", "Proposed"))
        for state in ("open", "Done", None):
            self.node["state"] = state
            with self.assertRaisesRegex(ValueError, "state"):
                self.plan()
        del self.node["state"]
        with self.assertRaisesRegex(ValueError, "state"):
            self.plan()

    def test_missing_file_drops_the_claim(self):
        self.node["paths"] = ["base.py", "absent.py"]
        item = self.plan()["Base"]
        self.assertEqual((item["claimed_state"], item["state"]), ("Implemented", "Proposed"))
        self.assertIn("absent.py", item["recheck"])
        self.node["paths"] = []
        with self.assertRaisesRegex(ValueError, "paths"):
            self.plan()

    def test_blocked_regressed_and_superseded_need_a_reason(self):
        for state in ("Blocked", "Regressed", "Superseded"):
            self.node.update(state=state)
            self.node.pop("reason", None)
            with self.assertRaisesRegex(ValueError, "reason"):
                self.plan()
            self.node["reason"] = "Named cause"
            self.assertEqual(self.plan()["Base"]["state"], state)

    def test_verification_covers_only_the_reviewed_bytes(self):
        self.node["state"] = "Independently verified"
        self.assertEqual(self.plan()["Base"]["state"], "Implemented")
        self.review()
        self.assertEqual(self.plan()["Base"]["state"], "Independently verified")
        self.node["review"]["by"] = ""
        self.assertEqual(self.plan()["Base"]["state"], "Implemented")
        self.review()
        self.write("base.py", "changed\n")
        item = self.plan()["Base"]
        self.assertEqual(item["state"], "Implemented")
        self.assertIn("base.py", item["recheck"])
        self.commit()
        self.assertEqual(self.plan()["Base"]["state"], "Implemented")

    def test_integration_needs_evidence_and_committed_files(self):
        self.node.update(state="Integrated", integration="A fresh thread used it")
        self.write("base.py", "two\n")
        self.review()
        self.assertEqual(self.plan()["Base"]["state"], "Independently verified")
        self.commit()
        self.assertEqual(self.plan()["Base"]["state"], "Integrated")
        del self.node["integration"]
        self.assertEqual(self.plan()["Base"]["state"], "Independently verified")

    def test_release_needs_a_tag_with_the_same_files(self):
        self.node.update(state="Released", integration="A fresh thread used it", release="v1")
        self.review()
        self.assertEqual(self.plan()["Base"]["state"], "Integrated")
        self.git("tag", "v1")
        self.assertEqual(self.plan()["Base"]["state"], "Released")
        self.write("base.py", "after release\n")
        self.commit()
        self.review()
        self.assertEqual(self.plan()["Base"]["state"], "Integrated")

    def test_untracked_and_modified_files_are_visible(self):
        self.write("base.py", "local edit\n")
        self.write("new.py", "new\n")
        self.node["paths"] = ["base.py", "new.py"]
        item = self.plan()["Base"]
        self.assertEqual(item["baseline_drift"], ["base.py"])
        self.assertEqual(item["uncommitted"], ["base.py", "new.py"])
        self.commit()
        item = self.plan()["Base"]
        self.assertEqual((item["baseline_drift"], item["uncommitted"]), (["base.py"], []))

    def test_unknown_and_circular_dependencies_fail(self):
        self.node["requires"] = ["Nobody"]
        with self.assertRaises(ValueError):
            self.plan()
        self.node["requires"] = ["Ship"]
        with self.assertRaises(ValueError):
            self.plan()

    def test_registry_tracks_every_region_and_explicit_state(self):
        items = {item["id"]: item for item in odyssey.roadmap()["items"]}
        spec = json.loads(odyssey.REGISTRY.read_text(encoding="utf8"))
        self.assertEqual((len(spec["regions"]), len({r["branch"] for r in spec["regions"]})), (24, 9))
        self.assertTrue(set(spec["relationships"]) <= set(items))
        for child, parent in (("Kosmos", "Synapse"), ("Aisthesis", "Synapse"), ("Aesthesis", "Eidos"),
                              ("Sisyphus", "Evolution"), ("Capillary", "Evolution"), ("Alchemy", "Psychotic")):
            self.assertIn(parent, spec["relationships"][child])

    def test_html_shows_the_state_and_escapes_text(self):
        self.node.update(state="Blocked", reason="<script>")
        registry = self.root / "registry.json"
        registry.write_text(json.dumps(self.spec), encoding="utf8")
        page = odyssey.render(odyssey.roadmap(self.root, registry))
        self.assertIn("Blocked", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script>", page)


if __name__ == "__main__":
    unittest.main()
