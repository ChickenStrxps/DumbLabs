"""Publishing the brain app is checked, and a failure leaves the last build openable."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "brain"))
import publish  # noqa: E402

COMMIT = "a" * 40


def runner(dirty="", fail=None, moves=False):
    """Pretend to run git and cargo. Fail the step whose command contains `fail`."""
    heads = iter([COMMIT, "b" * 40 if moves else COMMIT])
    calls = []

    def run(command, **options):
        calls.append(command)
        out = ""
        if command[:2] == ["git", "status"]:
            out = dirty
        elif command[:2] == ["git", "rev-parse"]:
            out = next(heads)
        code = 1 if fail and fail in command else 0
        return subprocess.CompletedProcess(command, code, out, "")
    return run, calls


class Publish(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.folder = self.root / "BrainApp"
        self.built = self.root / "built.exe"
        self.built.write_bytes(b"new build")

    def test_refuses_uncommitted_changes_failed_checks_and_moving_commits(self):
        for options, words in [
            (dict(dirty=" M src/app.rs"), "uncommitted"),
            (dict(fail="clippy"), "Clippy failed"),
            (dict(fail="test"), "Tests failed"),
            (dict(fail="build"), "Release build failed"),
            (dict(moves=True), "changed during"),
        ]:
            run, _ = runner(**options)
            with self.assertRaisesRegex(SystemExit, words):
                publish.check(self.root, runner=run)

    def test_checks_run_clippy_with_warnings_as_errors_then_tests_then_build(self):
        run, calls = runner()
        self.assertEqual(publish.check(self.root, runner=run), COMMIT)
        cargo = [call for call in calls if call[0] == "cargo"]
        self.assertEqual([call[1] for call in cargo], ["clippy", "test", "build"])
        self.assertIn("warnings", cargo[0])

    def test_checks_embedded_registry_before_and_after_build(self):
        run, calls = runner()
        publish.check(self.root, runner=run)
        checks = [cmd for cmd in calls if cmd[:2] == ["git", "status"]]
        self.assertEqual(len(checks), 2)
        for cmd in checks:
            self.assertIn("../docs/ascension/registry.json", cmd)

    @unittest.skipIf(sys.platform == "win32", "POSIX executable bit")
    def test_fresh_install_preserves_execute_permission(self):
        self.built.chmod(0o755)
        publish.install(self.built, self.folder, COMMIT)
        self.assertTrue((self.folder / publish.EXE).stat().st_mode & 0o100)

    def test_publishes_the_app_then_the_record_and_keeps_an_open_file(self):
        self.folder.mkdir()
        (self.folder / publish.EXE).write_bytes(b"old build")
        digest = publish.install(self.built, self.folder, COMMIT)
        self.assertEqual((self.folder / publish.EXE).read_bytes(), b"new build")
        record = json.loads((self.folder / publish.RECORD).read_text())
        self.assertEqual(record, {"commit": COMMIT, "sha256": digest})
        self.assertEqual(digest, publish.sha256(self.built))
        old = list(self.folder.glob(publish.EXE + ".old-*"))
        self.assertEqual([path.read_bytes() for path in old], [b"old build"])

    def test_a_failed_record_restores_the_last_build(self):
        self.folder.mkdir()
        (self.folder / publish.EXE).write_bytes(b"old build")
        (self.folder / publish.RECORD).write_text("old record")
        with mock.patch.object(publish.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                publish.install(self.built, self.folder, COMMIT)
        self.assertEqual((self.folder / publish.EXE).read_bytes(), b"old build")
        self.assertEqual((self.folder / publish.RECORD).read_text(), "old record")

    @unittest.skipUnless(sys.platform == "win32", "Windows locks running app files")
    def test_publishing_works_while_the_app_is_open(self):
        self.folder.mkdir()
        app = self.folder / publish.EXE
        app.write_bytes(Path(sys.executable).read_bytes())
        open_app = subprocess.Popen([str(app), "-c", "import time; time.sleep(30)"])
        try:
            publish.install(self.built, self.folder, COMMIT)
            self.assertEqual(app.read_bytes(), b"new build")
        finally:
            open_app.kill()
            open_app.wait()


if __name__ == "__main__":
    unittest.main()
