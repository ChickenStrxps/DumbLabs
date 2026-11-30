from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from zipfile import ZipFile

import cortex
from cortex_compile import compile_archive
from task_timer import plan


class TimedResearchTest(unittest.TestCase):
    def test_budget_boundaries(self):
        passes = [("expensive", 9, 150), ("short", 3, 4)]
        def at(elapsed):
            return plan(100, 5, 10, 2, passes, 100 + elapsed)
        self.assertEqual(at(0)["next"], "short")
        self.assertFalse(at(4)["can_finish"])
        self.assertTrue(at(5)["can_finish"])
        self.assertEqual(at(5)["next"], "short")
        self.assertEqual(at(6)["action"], "replan")
        self.assertEqual(at(8)["action"], "verify")
        self.assertEqual(at(10)["action"], "stop")
        self.assertEqual(at(11)["seconds_left"], 0)

    def test_archive_replay_and_failure(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        cortex.initialize(db)
        cortex.save(db, dict(project="Bench", claim="copper cable", status="open"))
        source = b' "COPPER cable" \r\n"nope"\n"copper cable"'
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "out.zip"
            with self.assertRaises(ValueError):
                compile_archive(db, BytesIO(b'"valid"\n"the"'), output)
            self.assertFalse(output.exists())
            compile_archive(db, BytesIO(source), output)
            with self.assertRaises(FileExistsError):
                compile_archive(db, BytesIO(b"invalid"), output)
            with ZipFile(output) as archive:
                self.assertEqual(archive.read("queries.jsonl"), source)
                catalog = json.loads(archive.read("catalog.json"))
                rows = archive.read("results.jsonl").splitlines()
                self.assertEqual(len(rows), 3)
                for line, row in zip(source.splitlines(), rows):
                    self.assertEqual([catalog[i] for i in json.loads(row)], cortex.search(db, json.loads(line)))
