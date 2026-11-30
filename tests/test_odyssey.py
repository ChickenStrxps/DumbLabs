import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import odyssey

os.environ["DARVIS_BRAIN"] = "off"  # Keep test runs out of real activity.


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

    def test_blank_or_malformed_evidence_does_not_count(self):
        self.node.update(state="Integrated", integration="A fresh thread used it")
        for by in ("  ", True, 1, ["name"]):
            self.review()
            self.node["review"]["by"] = by
            self.assertEqual(self.plan()["Base"]["state"], "Implemented", by)
        for review in (None, [], "done", {"by": "someone"}, {"by": "someone", "blobs": None}):
            self.node["review"] = review
            self.assertEqual(self.plan()["Base"]["state"], "Implemented", review)
        self.review()
        for text in ("  ", True, 1, ["used"], None):
            self.node["integration"] = text
            self.assertEqual(self.plan()["Base"]["state"], "Independently verified", text)
        self.node["state"] = "Blocked"
        for reason in ("  ", True, ["why"]):
            self.node["reason"] = reason
            with self.assertRaisesRegex(ValueError, "Base needs a reason"):
                self.plan()

    def test_unsafe_paths_only_drop_their_own_item(self):
        outside = self.root.parent / "outside-odyssey.txt"
        outside.write_text("x", encoding="utf8")
        self.addCleanup(outside.unlink)
        self.spec["delivery"][0].update(state="Implemented", paths=["tool.py"])
        for path in ("../" + outside.name, str(outside), ":(glob)*.py", "*.py", "", "./base.py", ".git/HEAD", ".GIT/HEAD",
                     chr(0xD800)):
            self.node["paths"] = ["base.py", path]
            items = self.plan()
            self.assertEqual((items["Base"]["state"], items["Ship"]["state"]), ("Proposed", "Implemented"), path)
            self.assertIn(path, items["Base"]["recheck"])
        for paths in ("base.py", [1], {"base.py": 1}):
            self.node["paths"] = paths
            with self.assertRaisesRegex(ValueError, "Base"):
                self.plan()

    def test_only_the_exact_name_on_disk_counts(self):
        # Windows opens one file under many names, so compare the written path with the real one.
        self.write("long file name.py", "long\n")
        (self.root / "folder").mkdir()
        self.write("folder/inner.py", "inner\n")
        self.commit()
        self.spec["delivery"][0].update(state="Implemented", paths=["folder/inner.py"])
        for path in ("base.py.", "base.py ", "base.py. .", "BASE.py", "Base.py", "FOLDER/inner.py", "folder./inner.py",
                     "folder /inner.py", "GIT~1/HEAD", "git~1/config", "LONGFI~1.PY", ".git./HEAD", ".git /HEAD",
                     "NUL", "nul.txt", "CON", "folder", "base.py/x", "a" * 300, "a/" * 2500 + "b", "a" * 40000):
            with self.subTest(path=path[:40]):
                self.node["paths"] = ["base.py", path]
                items = self.plan()
                self.assertEqual((items["Base"]["state"], items["Ship"]["state"]), ("Proposed", "Implemented"))
                self.assertEqual(items["Base"]["recheck"], [path])
                self.assertNotIn(path, odyssey.blobs(self.root, [path, "base.py"]))

    def test_links_never_count_as_evidence(self):
        with tempfile.TemporaryDirectory() as outside:
            outside = Path(outside)
            (outside / "evil.py").write_text("evil", encoding="utf8")
            (self.root / "real").mkdir()
            self.write("real/inner.py", "inner\n")
            made = []
            for name, target, wanted in (("away", outside, "evil.py"), ("near", self.root / "real", "inner.py")):
                link = self.root / name
                if os.name == "nt":
                    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
                    self.addCleanup(lambda link=link: link.exists() and link.rmdir())  # This keeps the target.
                else:
                    link.symlink_to(target, target_is_directory=True)
                made.append(name + "/" + wanted)
            if os.name != "nt":
                (self.root / "file.py").symlink_to(outside / "evil.py")
                made.append("file.py")
            for path in made:
                with self.subTest(path=path):
                    self.assertTrue((self.root / path).is_file())
                    self.node.update(paths=["base.py", path], state="Independently verified", review={
                        "by": "a separate reviewer", "blobs": {p: self.git("hash-object", "--", p) for p in ("base.py", path)}})
                    self.assertEqual((self.plan()["Base"]["state"], self.plan()["Base"]["recheck"]), ("Proposed", [path]))
            if os.name == "nt":
                for name in ("away", "near"):
                    (self.root / name).rmdir()

    def test_the_repository_itself_can_be_reached_through_a_link(self):
        with tempfile.TemporaryDirectory() as folder:
            link = Path(folder) / "link"
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.root)], check=True, capture_output=True)
            else:
                link.symlink_to(self.root, target_is_directory=True)
            try:
                self.assertEqual(odyssey.blobs(link, ["base.py"]), odyssey.blobs(self.root, ["base.py"]))
                self.assertEqual(list(odyssey.blobs(link, ["base.py"])), ["base.py"])
            finally:
                link.rmdir() if os.name == "nt" else link.unlink()

    def test_one_unreadable_file_only_drops_its_own_item(self):
        real = odyssey.git

        def locked(repo, *args):
            if args[0] == "hash-object" and "tool.py" in args:
                raise subprocess.CalledProcessError(128, "git")
            return real(repo, *args)

        self.node["paths"] = ["base.py", "tool.py"]
        self.spec["delivery"][0].update(state="Implemented", paths=["base.py"])
        with mock.patch("odyssey.git", locked):
            items = self.plan()
        self.assertEqual((items["Base"]["state"], items["Ship"]["state"]), ("Proposed", "Implemented"))
        self.assertEqual(items["Base"]["recheck"], ["tool.py"])

    def test_inherited_git_settings_cannot_change_the_repository(self):
        with tempfile.TemporaryDirectory() as other:
            subprocess.check_call(["git", "init", "-q", other])
            with mock.patch.dict(os.environ, {"GIT_DIR": str(Path(other) / ".git")}):
                head = odyssey.git(self.root, "rev-parse", "HEAD").decode().strip()
        self.assertEqual(head, self.git("rev-parse", "HEAD"))

    def test_weaker_requirements_are_listed(self):
        self.spec["delivery"][0].update(state="Implemented", paths=["tool.py"])
        self.assertEqual(self.plan()["Ship"]["unmet_requirements"], [])
        self.node["reason"] = "Named cause"
        for state in ("Proposed", "Blocked", "Experimental", "Regressed", "Superseded"):
            self.node["state"] = state
            item = self.plan()["Ship"]
            self.assertEqual((item["state"], item["unmet_requirements"]), ("Implemented", ["Base"]), state)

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

    def test_release_needs_one_exact_commit_tag(self):
        self.node.update(state="Released", integration="A fresh thread used it")
        self.review()
        self.git("tag", "v1")
        self.git("tag", "blob", "HEAD:base.py")
        self.git("tag", "-am", "note", "annotated")
        for release in ("v*", "--help", "-d", "v1~0", "v1^{commit}", "v2", "V1", "blob", "", "  ", True, ["v1"],
                        chr(0xD800)):
            self.node["release"] = release
            self.assertEqual(self.plan()["Base"]["state"], "Integrated", release)
        for release in ("v1", "annotated"):
            self.node["release"] = release
            self.assertEqual(self.plan()["Base"]["state"], "Released", release)
        self.assertEqual(self.git("tag").split(), ["annotated", "blob", "v1"])

    def test_a_tag_name_that_is_not_utf8_is_harmless(self):
        self.review()
        self.node.update(state="Released", integration="Checked by hand", release="v1")
        self.git("tag", "v1")
        commit = self.git("rev-parse", "HEAD").encode()
        with (self.root / ".git/packed-refs").open("ab") as file:
            file.write(commit + b" refs/tags/v\xff\n")
        self.assertIn(b"refs/tags/v\xff", odyssey.git(self.root, "for-each-ref", "--format=%(refname)"))
        self.assertEqual(self.plan()["Base"]["state"], "Released")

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
        self.node.update(state="Blocked", reason="<script>", acceptance="<script>")
        self.spec["delivery"][0]["acceptance"] = "<script>"
        registry = self.root / "registry.json"
        registry.write_text(json.dumps(self.spec), encoding="utf8")
        page = odyssey.render(odyssey.roadmap(self.root, registry))
        self.assertIn("Blocked", page)
        self.assertEqual(page.count("&lt;script&gt;"), 3)
        self.assertIn("Unmet requirements · Base", page)
        self.assertNotIn("<script>", page)


if __name__ == "__main__":
    unittest.main()
