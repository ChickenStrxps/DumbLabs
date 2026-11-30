from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import axiom

os.environ["DARVIS_BRAIN"] = "off"  # Keep test runs out of real activity.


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

    def test_claim_keeps_quotes_backslashes_and_unicode(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            literal = 'raise ValueError("two words \u2013") ends with ' + chr(92)
            (Path(tmp) / "source").write_text(literal + "\n", encoding="utf8")
            axiom.synapse.git(tmp, "add", "source")
            axiom.synapse.git(tmp, "-c", "user.name=test", "-c", "user.email=test@localhost", "commit", "-qm", "source")
            claim = dict(objective='Keep "quotes"', path="source", literal=literal, expected=1)

            def run(data):
                return subprocess.run([sys.executable, "-B", axiom.__file__, "--repo", tmp, "claim"],
                                      input=json.dumps(data).encode(), capture_output=True)

            record = json.loads(run(claim).stdout)
            self.assertEqual(record["query"]["literal"], literal)
            result, = axiom.review(tmp, [json.dumps(record)], datetime.now(timezone.utc), 8).values()
            self.assertFalse(result["needs_review"])
            self.assertNotEqual(run({**claim, "expected": "1"}).returncode, 0)
