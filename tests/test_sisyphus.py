from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import campaign
import lookup_workload
import sisyphus
import synapse


class CampaignTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "labs.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        campaign.initialize(self.db)
        synapse.git(self.root, "init", "-q")
        (self.root / "sample.txt").write_text("a a ba 2a a2\n_b b a\nb\n", encoding="ascii")
        synapse.git(self.root, "add", "sample.txt")
        self.tree = synapse.git(self.root, "write-tree").decode().strip()
        self.cid = self.prepare()

    def prepare(self, project="train", limit=3, level="ecosystem"):
        return campaign.prepare(self.db,self.root,project,"text","sample.txt",["a","b","a"],
                                limit=limit,level=level,ref=self.tree)

    def act(self, cid, action, actor="owner"):
        packet = campaign.preview(self.db,cid,action,actor)
        return campaign.apply(self.db,cid,action,actor,packet["approval"])

    def finish(self, cid):
        self.act(cid,"start")
        state = self.act(cid,"step")
        while state["state"] == "running":
            state = self.act(cid,"step")
        return state

    def test_approvals_concurrency_and_state(self):
        packet = campaign.preview(self.db,self.cid,"start","owner")
        with self.assertRaises(ValueError):
            campaign.apply(self.db,self.cid,"start","other",packet["approval"])
        self.act(self.cid,"start")
        approval = campaign.preview(self.db,self.cid,"step","owner")["approval"]
        def submit():
            with closing(sqlite3.connect(self.path)) as db:
                return campaign.apply(db,self.cid,"step","owner",approval)["head"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(len(set(pool.map(lambda _:submit(), range(2)))),1)
        self.assertEqual(campaign.status(self.db,self.cid)["remaining"],2)
        stale = campaign.preview(self.db,self.cid,"step","owner")
        self.act(self.cid,"checkpoint")
        self.act(self.cid,"resume")
        with self.assertRaises(ValueError):
            campaign.apply(self.db,self.cid,"step","owner",stale["approval"])
        self.assertEqual(self.act(self.cid,"stop")["state"],"stopped")

    def test_reference_cache_timing_context_and_feedback(self):
        final = self.finish(self.cid)
        self.assertEqual(final["state"],"complete")
        for item in final["results"]:
            self.assertTrue(campaign.get(self.db,item["receipt"])["correct"])
        repeat = self.prepare("second",limit=1)
        self.assertTrue(self.finish(repeat)["results"][0]["reused"])
        with patch.object(campaign,"timing_context",return_value="different interpreter"):
            other = self.prepare("third",limit=1)
            self.assertFalse(self.finish(other)["results"][0]["reused"])
        card = campaign.feedback(self.db,self.cid,"method","Include acquisition in the objective.")
        catalog = campaign.catalog(self.db,self.cid)
        self.assertIn(card["event"],catalog["resources"])
        self.assertFalse(catalog["attention"])

    def test_timeout_remains_evidence_and_influences_next_queue(self):
        self.act(self.cid,"start")
        self.act(self.cid,"step")
        with patch.object(campaign,"step",side_effect=subprocess.TimeoutExpired("candidate",1)):
            state = self.act(self.cid,"step")
        self.assertEqual(state["state"],"exhausted")
        failure = state["results"][-1]["failure"]
        self.assertEqual(campaign.get(self.db,failure)["reason"],"TimeoutExpired")
        new = campaign.prepare(self.db,self.root,"second","text","sample.txt",["a","b","a"],seconds=1,ref=self.tree)
        plan = campaign.get(self.db,new)
        self.assertIn(failure,plan["knowledge"])
        self.assertNotIn("cache",plan["queue"])

    def test_incorrect_answer_fails_and_is_never_cached(self):
        self.act(self.cid,"start")
        import json
        bad = subprocess.CompletedProcess([],0,json.dumps(dict(answer="wrong",cost=1,operations={})).encode())
        original = subprocess.run
        def substitute(args,**kwargs):
            return bad if "_worker" in args else original(args,**kwargs)
        with patch.object(subprocess,"run",side_effect=substitute):
            self.assertEqual(self.act(self.cid,"step")["state"],"failed")
        self.assertEqual(self.db.execute("select count(*) from lookup_cache").fetchone()[0],0)

    def test_scope_limits_and_incomparable_inputs(self):
        with self.assertRaises(ValueError):
            lookup_workload.workload(self.root,"../sample.txt",["a"],self.tree)
        with self.assertRaises(ValueError):
            lookup_workload.workload(self.root,"sample.txt",["a"]*65,self.tree)
        other = campaign.prepare(self.db,self.root,"p","text","sample.txt",["b"],ref=self.tree)
        with self.assertRaises(ValueError):
            campaign.compare(self.db,self.cid,other)


class SelectorTest(unittest.TestCase):
    def test_pair_timings_only_with_their_own_baseline(self):
        def row(workload, strategy, cost):
            return dict(workload=workload,project="p",domain="d",features=["exact"],
                        strategy=strategy,cost=cost,correct=True)
        observations = [row("a","scan",100),row("a","index",150),row("b","scan",10000)]
        features = dict(domain="other",traits=["exact"])
        result = sisyphus.select_strategy(observations,features,["scan","index"],"unseen","ecosystem")
        self.assertEqual(result,["scan","index"])
        self.assertEqual(sisyphus.select_strategy(observations,dict(domain="d",traits=["unique"]),
                                                  ["scan","index"],"unseen","ecosystem"),["scan","index"])
