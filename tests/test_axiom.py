from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import axiom


class SleepReplayTest(unittest.TestCase):
    def test_review_transferred_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            awake, sleep = (Path(tmp) / name for name in ("awake", "sleep"))
            subprocess.run(["git", "init", "-q", str(awake)], check=True)

            def commit(repo, content):
                (repo / "source").write_text(content)
                axiom.synapse.git(repo, "add", "source")
                axiom.synapse.git(repo, "-c", "user.name=test", "-c", "user.email=test@localhost",
                                  "commit", "-qm", "source")

            commit(awake, "stable\nmoving\n")
            now = datetime.now(timezone.utc)
            records = [axiom.checkpoint(awake, word, "source", word, 1, now)
                       for word in ("stable", "moving")]
            expired = dict(records[0], objective="expired",
                           recorded=(now - timedelta(hours=9)).isoformat())
            subprocess.run(["git", "clone", "-q", str(awake), str(sleep)], check=True)
            commit(sleep, "stable\n")
            journal = list(map(json.dumps, [*records, records[1], expired]))
            result = axiom.review(sleep, journal, now, 8)
            self.assertEqual(result, axiom.review(sleep, journal, now, 8))
            self.assertEqual({row["objective"]: row["needs_review"] for row in result.values()},
                             {"stable": False, "moving": True})
            self.assertTrue(all(row["passes"]["awake"]["matched"] for row in result.values()))
