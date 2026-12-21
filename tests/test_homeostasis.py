import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import homeostasis as home


ROOT = Path(home.__file__).resolve().parent


class HomeostasisTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        directory = Path(self.temp.name)
        self.db_path = directory / "budget.sqlite"
        self.file = directory / "source"
        self.file.write_bytes(b"abcdef")
        self.db = sqlite3.connect(self.db_path)
        self.addCleanup(self.db.close)
        home.initialize(self.db)
        self.command = [sys.executable, "-B", str(ROOT / "homeostasis.py"), "--db", str(self.db_path)]

    def test_processes_compete_at_shared_boundary(self):
        # Different projects, each with enough local credit, share a single ecosystem cap.
        for project in ("one", "two"):
            home.configure(self.db, project, "trial", 5, 5, 5)
        processes = [
            subprocess.Popen(self.command + ["reserve", p, "trial", p, str(self.file), "5"],
                             stderr=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            for p in ("one", "two")]
        outputs = [proc.communicate(timeout=20) for proc in processes]
        self.assertEqual(sorted(proc.returncode for proc in processes), [0, 1])
        self.assertIn("Insufficient", "".join(err for _, err in outputs))
        winner = next(json.loads(out)["id"] for out, _ in outputs if out)
        completed = subprocess.check_output(self.command + ["run", winner], text=True)
        row = json.loads(completed)
        self.assertEqual((row["charged"], row["measured"], row["digest"]),
                         (5, 5, hashlib.sha256(b"abcde").hexdigest()))
        self.file.unlink()
        self.assertEqual(json.loads(subprocess.check_output(self.command + ["run", winner], text=True)), row)
        self.assertIsNone(row["currency_cost"])

    def test_project_campaign_release_retry_reconcile(self):
        for name in ("a", "b"):
            home.configure(self.db, "one", name, 20, 12, 10)
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            home.reserve(self.db, "too-big", "one", "a", self.file, 11)
        first = home.reserve(self.db, "job", "one", "a", self.file, 10)
        self.assertEqual(first, home.reserve(self.db, "job", "one", "a", self.file, 10))
        with self.assertRaisesRegex(ValueError, "different work"):
            home.reserve(self.db, "job", "one", "b", self.file, 10)
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            home.reserve(self.db, "other", "one", "b", self.file, 3)
        self.assertEqual(home.run(self.db, "job")["measured"], 6)
        home.reserve(self.db, "other", "one", "b", self.file, 6)
        home.cancel(self.db, "other")
        self.assertEqual(home.cancel(self.db, "other")["charged"], 0)
        self.assertEqual(home.run(self.db, "other")["state"], "cancelled")
        self.assertEqual([s["available"] for s in home.balances(self.db, "one", "a")], [14, 6, 4])
        with self.assertRaisesRegex(ValueError, "original value"):
            home.configure(self.db, "one", "a", 25, 12, 10)

    def test_crash_after_hashing_retains_reservation(self):
        home.configure(self.db, "one", "a", 10, 10, 10)
        home.reserve(self.db, "job", "one", "a", self.file, 10)
        script = """
import hashlib, os, sqlite3, sys
import homeostasis as home
real = hashlib.sha256
class StopAfterHash:
    def update(self, chunk):
        real(chunk).digest()
        os._exit(71)
home.hashlib.sha256 = StopAfterHash
db = sqlite3.connect(sys.argv[1])
home.initialize(db)
home.run(db, 'job')
"""
        result = subprocess.run([sys.executable, "-B", "-c", script, str(self.db_path)],
                                cwd=ROOT, timeout=20)
        self.assertEqual(result.returncode, 71)
        row = home.run(self.db, "job")
        self.assertEqual((row["state"], row["charged"], row["measured"]), ("running", 10, None))
        with self.assertRaisesRegex(ValueError, "unstarted"):
            home.cancel(self.db, "job")
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            home.reserve(self.db, "next", "one", "a", self.file, 1)

    def test_failed_open_and_unconfigured_scope(self):
        with self.assertRaisesRegex(ValueError, "Configure"):
            home.reserve(self.db, "job", "one", "a", self.file, 2)
        home.configure(self.db, "one", "a", 10, 10, 10)
        self.file.unlink()
        home.reserve(self.db, "job", "one", "a", self.file, 2)
        with self.assertRaises(FileNotFoundError):
            home.run(self.db, "job")
        self.assertEqual(home.receipt(self.db, "job")["charged"], 0)
        self.assertEqual(home.run(self.db, "job")["state"], "failed")

    def test_failed_read_charges_the_bytes_already_hashed(self):
        home.configure(self.db, "one", "a", 10, 10, 10)
        home.reserve(self.db, "job", "one", "a", self.file, 6)
        real = os.fdopen

        class FailsAfterFour:
            def __init__(self, *args, **kwargs):
                self.file = real(*args, **kwargs)
                self.reads = 0

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.file.close()

            def fileno(self):
                return self.file.fileno()

            def read(self, size):
                self.reads += 1
                if self.reads > 1:
                    raise OSError("The device stopped")
                return self.file.read(min(size, 4))

        with mock.patch.object(home.os, "fdopen", FailsAfterFour), self.assertRaisesRegex(OSError, "stopped"):
            home.run(self.db, "job")
        row = home.receipt(self.db, "job")
        self.assertEqual((row["state"], row["charged"], row["measured"]), ("failed", 4, 4))
        self.assertEqual(home.balances(self.db, "one", "a")[0]["available"], 6)
