"""Cross-process acceptance for the committed campaign observation feed."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import campaign
import synapse


ROOT = Path(__file__).resolve().parents[1]
CRASH = """
import os, sys, sqlite3, aisthesis
db = sqlite3.connect(sys.argv[1])
def terminate_before_ack(statement):
    if statement.startswith('DELETE FROM aisthesis_pending WHERE seq='):
        os._exit(47)
db.set_trace_callback(terminate_before_ack)
aisthesis.consume(db, 'roadmap')
"""


class CampaignObservationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "campaign.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        campaign.initialize(self.db)
        self.cid = self.prepare()

    def prepare(self):
        return campaign.prepare(self.db, ROOT, "DumbLabs", "python", "campaign.py", ["prepare"])

    def cli(self, command, *args):
        output = subprocess.check_output(
            [sys.executable, "-B", "aisthesis.py", "--db", self.path, command, "roadmap", *args],
            cwd=ROOT, timeout=15)
        return json.loads(output)

    def act(self, cid, action):
        preview = campaign.preview(self.db, cid, action, "local")
        return campaign.apply(self.db, cid, action, "local", preview["approval"])["head"]

    def test_replay_crash_revoke_and_scope(self):
        self.cli("grant", self.cid, "start.running", "checkpoint.paused")
        self.cli("grant", self.cid, "start.running")
        other = self.prepare()
        self.act(other, "start")
        approved = campaign.preview(self.db, self.cid, "start", "local")["approval"]
        head1 = campaign.apply(self.db, self.cid, "start", "local", approved)["head"]
        self.assertEqual(head1, campaign.apply(self.db, self.cid, "start", "local", approved)["head"])
        head2 = self.act(self.cid, "checkpoint")
        # Kill a genuine second process after writing its feed entry, just before acknowledgment.
        result = subprocess.run([sys.executable, "-B", "-c", CRASH, str(self.path)],
                                cwd=ROOT, timeout=15)
        self.assertEqual(result.returncode, 47)
        self.assertEqual(self.cli("feed")["feed"], [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM aisthesis_pending").fetchone(), (2,))

        # Two independent workers race to deliver overlapping batches.
        with ThreadPoolExecutor(max_workers=2) as pool:
            batches = list(pool.map(lambda _: self.cli("consume")["observations"], range(2)))
        feed = self.cli("feed")["feed"]
        self.assertEqual([entry["event"] for entry in feed], [head1, head2])
        self.assertEqual(sorted(batches[0] + batches[1]), sorted(e["observation"] for e in feed))
        for entry in feed:
            self.assertEqual(synapse.digest(campaign.get(self.db, entry["observation"])), entry["observation"])
            self.assertEqual(campaign.get(self.db, entry["observation"])["resource"], self.cid)
        self.assertEqual(self.cli("feed", "--after", str(feed[0]["cursor"]))["feed"], feed[1:])
        # Replay the original delivery envelope after the original acknowledgment was lost.
        with self.db:
            self.db.execute("INSERT INTO aisthesis_pending(consumer,resource,kind,event) VALUES (?,?,?,?)",
                            ("roadmap", self.cid, "start.running", head1))
        self.assertEqual(self.cli("consume"), {"observations": []})
        self.assertEqual(self.cli("feed")["feed"], feed)

        self.act(self.cid, "resume")  # This kind is outside the subscription.
        self.assertEqual(self.cli("consume")["observations"], [])
        self.act(self.cid, "checkpoint")
        self.assertEqual(self.cli("revoke", self.cid)["discarded"], 1)
        self.act(self.cid, "resume")
        self.act(self.cid, "checkpoint")
        self.cli("grant", self.cid, "checkpoint.paused")
        self.assertEqual(self.cli("consume")["observations"], [])
        self.assertEqual(self.cli("feed")["feed"], feed)

    def test_consume_rechecks_the_grant(self):
        self.cli("grant", self.cid, "start.running")
        self.act(self.cid, "start")
        # Remove only the grant. revoke would also discard the queued event.
        with self.db:
            self.db.execute("DELETE FROM aisthesis_grants")
        self.assertEqual(self.db.execute("SELECT count(*) FROM aisthesis_pending").fetchone(), (1,))
        self.assertEqual(self.cli("consume"), {"observations": []})
        self.assertEqual(self.cli("feed")["feed"], [])

    def test_producer_rollback_leaves_no_event(self):
        self.cli("grant", self.cid, "start.running")
        with self.assertRaisesRegex(RuntimeError, "abandon"):
            with synapse.transaction(self.db):
                info = campaign.status(self.db, self.cid)
                event = synapse.event(self.db, self.cid, "start.running", info["objective"], info["head"], [])
                self.db.execute("UPDATE campaigns SET head=? WHERE id=?", (event, self.cid))
                raise RuntimeError("abandon uncommitted revision")
        self.assertEqual(self.cli("consume")["observations"], [])
        self.assertEqual(self.cli("feed")["feed"], [])
