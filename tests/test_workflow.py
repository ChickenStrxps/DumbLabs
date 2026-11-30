"""Exercise the worker CLI across independent processes and replay known regressions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import evolution
import synapse
from policy.workflow_replay import evaluate, replay

os.environ["DARVIS_BRAIN"] = "off"  # Keep test runs out of real activity.
ROOT = Path(__file__).resolve().parents[1]


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "workers.db"
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.old = self.tree("first\n")
        self.new = self.tree("first\nsecond\n")

    def git(self, *args):
        return synapse.git(self.repo, *args).decode().strip()

    def tree(self, body):
        (self.repo / "input.txt").write_bytes(body.encode())
        self.git("add", "input.txt")
        return self.git("write-tree")

    def cli(self, *args):
        output = subprocess.check_output([sys.executable, "-B", str(ROOT / "synapse.py"),
                                          "--db", str(self.db), *args], text=True)
        return json.loads(output)

    def ask(self, worker, tree=None, path="input.txt"):
        return self.cli("claim", "--worker", worker, "--tree", tree or self.new,
                        "--repo", str(self.repo), "--path", path, "--literal", "second")

    def deliver(self, packet):
        return self.cli("deliver", "--repo", str(self.repo), "--task", packet["task"],
                        "--token", packet["token"])["handle"]

    def test_processes_share_claim_then_read_by_handle(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            packets = list(pool.map(self.ask, ["alice", "bob"]))
        self.assertEqual(sorted(p["state"] for p in packets), ["owned", "waiting"])
        owner = next(p for p in packets if p["state"] == "owned")
        waiter = next(p for p in packets if p["state"] == "waiting")
        self.assertNotIn("token", waiter)
        self.assertNotIn("token", self.ask(owner["owner"]))
        handle = self.deliver(owner)
        self.assertEqual(self.deliver(owner), handle)
        self.assertEqual(self.ask("third")["handle"], handle)
        card = self.cli("read", "--tree", self.new, "--handle", handle)
        self.assertEqual((card["lines"], card["blob"]), ([2], self.git("rev-parse", self.new + ":input.txt")))
        with closing(sqlite3.connect(self.db)) as db, db:
            with self.assertRaisesRegex(ValueError, "tree"):
                synapse.artifact(db, handle, self.old)
        fresh = self.ask("third", self.old)
        self.assertEqual(fresh["state"], "owned")
        self.assertNotEqual(fresh["task"], owner["task"])
        empty = self.cli("read", "--tree", self.old, "--handle", self.deliver(fresh))
        self.assertEqual(empty["lines"], [])

    def test_expired_owner_and_failed_approach(self):
        old = self.ask("first", path="missing.txt")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE packets SET expires=0 WHERE task=?", (old["task"],))
        new = self.ask("second", path="missing.txt")
        with closing(sqlite3.connect(self.db)) as db, db:
            with self.assertRaisesRegex(ValueError, "superseded"):
                synapse.deliver(db, self.repo, old["task"], old["token"])
            with self.assertRaisesRegex(ValueError, "regular file"):
                synapse.deliver(db, self.repo, new["task"], new["token"])
        retry = self.ask("third", path="missing.txt")
        failure = self.cli("read", "--tree", self.new, "--handle", retry["failed"][0])
        self.assertEqual((retry["state"], failure["approach"]), ("owned", synapse.CONTRACT))
        self.assertIn("regular file", failure["reason"])

    def test_replay_decisions(self):
        def case(tree, text, lines):
            return dict(tree=tree, path="input.txt", literal=text, lines=lines,
                        workers=["alice", "bob"])

        contract = {"contract": "fixture", "capture": [case(self.new, "first", [1])],
                    "held_out": [case(self.old, "second", []), case(self.new, "second", [2])]}
        observed = replay(self.repo, contract["capture"], "off")
        proposal = evolution.propose(observed)
        self.assertEqual(evaluate(self.repo, contract, proposal)["decision"], "accept")
        proposal["reuse"] = "ignore-tree"
        stale = evaluate(self.repo, contract, proposal)
        self.assertFalse(stale["splits"]["held_out"]["exact"])
        self.assertEqual(stale["decision"], "reject")
        proposal["reuse"] = "off"
        self.assertEqual(evaluate(self.repo, contract, proposal)["decision"], "reject")
        with self.assertRaisesRegex(ValueError, "Unknown proposal"):
            evaluate(self.repo, contract, {**proposal, "evaluator": "accept"})

    def test_evaluator_rejects_wrong_evidence_with_correct_lines(self):
        case = dict(tree=self.new, path="input.txt", literal="second",
                    lines=[2], workers=["alice", "bob"])
        contract = {"contract": "fixture", "capture": [case], "held_out": [case]}
        old_blob = self.git("rev-parse", self.old + ":input.txt")

        def candidate(repo, cases, policy):
            trace = replay(repo, cases, policy)
            if policy == "same-tree":
                for event in trace["events"]:
                    if fault == "wrong blob and matching handle":
                        event["blob"] = old_blob
                        card = {**event["input"], "blob": old_blob, "lines": event["lines"]}
                        event["handle"] = synapse.digest(card)
                    else:
                        event["handle"] = "0" * 64
            return trace

        for fault in ("wrong blob and matching handle", "wrong handle alone"):
            with self.subTest(fault=fault), patch("policy.workflow_replay.replay", candidate):
                result = evaluate(self.repo, contract, {"format": 1, "reuse": "same-tree"})
                self.assertTrue(result["splits"]["held_out"]["fewer_source_reads"])
                self.assertFalse(result["splits"]["held_out"]["exact"])
                self.assertEqual(result["decision"], "reject")
