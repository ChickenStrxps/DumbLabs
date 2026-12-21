"""Check that only verified activity from a DumbLabs run is imported."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import struct
import sys
import unittest
from unittest import mock
import warnings
import zipfile

SPEC = importlib.util.spec_from_file_location(
    "github_activity", Path(__file__).resolve().parents[1] / "brain/github_activity.py")
activity = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(activity)
RUN = 42
DATA = b"activity " * 50


def pack(name="brain.sqlite"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zipped:
        zipped.writestr(name, DATA)
    return out.getvalue()


def changed(archive, value, local, central):
    """Change the same field in both copies of a zip entry's header."""
    out = bytearray(archive)
    for mark, offset in ((b"PK\x03\x04", local), (b"PK\x01\x02", central)):
        at = out.rfind(mark) + offset
        out[at:at + 2] = struct.pack("<H", value)
    return bytes(out)


class GitHubActivityTest(unittest.TestCase):
    def load(self, archive=None, *, text=None, digest=None, **fields):
        """Run the real command on a fake GitHub reply. Return its output and error."""
        archive = pack() if archive is None else archive
        repository = {"id": 7, "full_name": activity.REPOSITORY}
        run = {"id": RUN, "path": activity.WORKFLOW, "head_repository": {"id": 7}, "repository": repository,
               "status": "completed", "conclusion": "success", "run_attempt": 1, "head_sha": "a" * 40, **fields}
        source = {"id": RUN, "repository_id": 7, "head_repository_id": run["head_repository"]["id"], "head_sha": "a" * 40}
        artifact = {"id": 9, "name": "darvis-brain-1", "expired": False, "size_in_bytes": len(archive),
                    "digest": digest or "sha256:" + hashlib.sha256(archive).hexdigest(), "workflow_run": source}

        def request(endpoint):
            if endpoint.endswith("/zip"):
                return archive
            if "artifacts" in endpoint:
                return json.dumps({"total_count": 1, "artifacts": [artifact]}).encode()
            return text or json.dumps(run).encode()

        out = io.TextIOWrapper(io.BytesIO(), encoding="utf8")
        real = activity.database
        with mock.patch.object(activity, "database", lambda n: real(n, request)), \
                mock.patch.object(sys, "argv", ["github_activity.py", str(RUN)]), contextlib.redirect_stdout(out), \
                warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                activity.main()
                error = None
            except SystemExit as stop:
                error = str(stop.code)
        out.flush()
        return out.buffer.getvalue(), error

    def refused(self, *args, **settings):
        data, error = self.load(*args, **settings)
        self.assertEqual(data, b"")
        self.assertIn("GitHub activity import failed", error or "")

    def test_a_verified_run_is_imported(self):
        self.assertEqual(self.load(), (DATA, None))

    def test_a_changed_archive_is_refused(self):
        # This archive is valid and the right size, so only the digest shows it is not the one GitHub saved.
        self.refused(digest="sha256:" + "0" * 64)

    def test_another_file_name_is_refused(self):
        for name in ("other.sqlite", "../brain.sqlite", "BRAIN.SQLITE"):
            self.refused(pack(name))

    def test_a_run_from_a_fork_is_refused(self):
        self.refused(head_repository={"id": 8})

    def test_broken_replies_fail_without_a_traceback(self):
        self.refused(repository={"id": 7, "full_name": None})
        self.refused(text=b"[" * 200000)
        self.refused(changed(pack(), 1, 6, 8))  # Encrypted
        self.refused(changed(pack(), 99, 8, 10))  # Unknown compression method
        broken = bytearray(pack())
        start = 30 + len("brain.sqlite")
        broken[start:start + 6] = b"\xff" * 6
        self.refused(bytes(broken))


if __name__ == "__main__":
    unittest.main()
