from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cortex
import evolve


def finding(**changes):
    return {"project": "Lab", "claim": "Table mode keeps PDF labels beside their values",
            "status": "observed", "evidence": ["pdf_modes.py: 12 of 12 known pairs"], **changes}


class CortexTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(closing(db := sqlite3.connect(":memory:")))
        self.db = db
        cortex.initialize(db)

    def test_saves_once_and_finds_again(self):
        first = cortex.save(self.db, finding())
        self.assertTrue(first["saved"])
        self.assertEqual(cortex.save(self.db, finding()), {"handle": first["handle"], "saved": False})
        hits = cortex.find(self.db, "pdf labels")["hits"]
        self.assertEqual([h["handle"] for h in hits], [first["handle"]])
        self.assertEqual(cortex.read(self.db, first["handle"])["evidence"], finding()["evidence"])

    def test_reads_a_unique_handle_prefix(self):
        handle = cortex.save(self.db, finding())["handle"]
        for quoted in (handle[:8], handle[:8] + "…", handle[:8].upper() + "..."):
            self.assertEqual(cortex.read(self.db, quoted)["claim"], finding()["claim"])
        for bad in (handle[:5], "zzzzzzzz"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cortex.read(self.db, bad)

    def test_rejects_claims_without_evidence_and_bad_records(self):
        for bad in (finding(evidence=[]), finding(status="sure"), finding(claim=" "), finding(extra=1),
                    finding(evidence="text"), finding(supersedes=["missing"]), finding(claim="x" * 9000), []):
            with self.subTest(bad=str(bad)[:60]), self.assertRaises(ValueError):
                cortex.save(self.db, bad)
        self.assertEqual(self.db.execute("SELECT count(*) FROM artifacts").fetchone(), (0,))
        self.assertTrue(cortex.save(self.db, finding(status="open", evidence=[]))["saved"])

    def test_a_newer_finding_replaces_the_old_one(self):
        old = cortex.save(self.db, finding(claim="Layout mode reads PDF tables"))["handle"]
        new = cortex.save(self.db, finding(supersedes=[old]))["handle"]
        self.assertEqual([h["handle"] for h in cortex.find(self.db, "pdf")["hits"]], [new])
        self.assertEqual(cortex.read(self.db, old)["replaced_by"], new)

    def test_a_replacement_keeps_the_old_search_words(self):
        first = cortex.save(self.db, finding(tags=["brief", "handoff"]))["handle"]
        second = cortex.save(self.db, finding(claim="Proof rejected", tags=["axiom"], supersedes=[first]))["handle"]
        third = finding(claim="Units were at fault", supersedes=[second])
        saved = cortex.save(self.db, third)
        self.assertEqual([h["handle"] for h in cortex.find(self.db, "brief handoff")["hits"]], [saved["handle"]])
        self.assertEqual(cortex.read(self.db, saved["handle"])["tags"], ["axiom", "brief", "handoff"])
        self.assertEqual(cortex.save(self.db, third), {"handle": saved["handle"], "saved": False})

    def test_stale_replacements_and_historical_tags(self):
        old = cortex.save(self.db, finding(tags=["jet", "engine"]))["handle"]
        # Insert the record produced by the original writer, which omitted inherited tags.
        legacy = finding(claim="Throttle corrected", supersedes=[old])
        with cortex.synapse.transaction(self.db):
            handle = cortex.synapse.put(self.db, {**legacy, "contract": cortex.CONTRACT})
            self.db.execute("INSERT INTO findings VALUES (?,1,NULL)", (handle,))
            self.db.execute("UPDATE findings SET replaced_by=? WHERE handle=?", (handle, old))
        latest = cortex.save(self.db, finding(claim="Throttle verified", supersedes=[handle]))["handle"]
        self.assertEqual(cortex.save(self.db, legacy), {"handle": handle, "saved": False})
        with self.assertRaisesRegex(ValueError, handle):
            cortex.save(self.db, finding(claim="Conflicting correction", supersedes=[old]))
        self.assertEqual([r["handle"] for r in cortex.search(self.db, "jet engine")], [latest])
        self.assertEqual(cortex.search(self.db, "jet skis"), [])
        self.assertEqual(cortex.search(self.db, "table tennis"), [])

    def test_failed_searches_stay_listed_until_a_finding_answers_them(self):
        for query in ("wheel arches", "Arches wheel"):
            self.assertEqual(cortex.find(self.db, query)["hits"], [])
        self.assertEqual(cortex.misses(self.db)["misses"], [{"query": "arches wheel", "count": 2}])
        cortex.save(self.db, finding(claim="Wheel arches need a helper"))
        self.assertEqual(cortex.misses(self.db)["misses"], [])

    def test_filler_and_one_shared_word_do_not_hide_a_miss(self):
        cortex.save(self.db, finding(claim="How to read the labels on a table"))
        for query in ("how do I get to the moon", "table tennis scoring"):
            self.assertEqual(cortex.find(self.db, query)["hits"], [])
        self.assertEqual({m["query"] for m in cortex.misses(self.db)["misses"]}, {"moon", "scoring table tennis"})
        self.assertEqual(len(cortex.find(self.db, "what are the table labels for")["hits"]), 1)
        with self.assertRaises(ValueError):
            cortex.find(self.db, "how do I")

    def test_finds_evolution_experiments_in_the_same_database(self):
        trial = {"baseline": 2, "candidate": 1, "correct": True}
        result = evolve.record(self.db, {
            "tree": "a" * 40, "mode": "regevolve", "target": "spec reader", "change": "Use table mode",
            "metric": "wrong rows", "evaluator": "pdf_modes.py", "parents": [],
            "trials": [{"case": "failure", "kind": "incident", **trial}, {"case": "unseen", "kind": "holdout", **trial}]})
        hits = cortex.find(self.db, "spec reader")["hits"]
        self.assertEqual([(h["handle"], h["status"]) for h in hits], [(result["handle"], "recommend")])


if __name__ == "__main__":
    unittest.main()
