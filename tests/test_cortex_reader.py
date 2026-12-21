"""The thread reader must act as if findings outside the grant do not exist."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

import cortex
import cortex_reader
import synapse


class CortexReaderTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "cortex.sqlite"
        with closing(sqlite3.connect(self.path)) as db:
            cortex.initialize(db)

    def save(self, project, claim, **fields):
        with closing(sqlite3.connect(self.path)) as db:
            return cortex.save(db, {"project": project, "claim": claim, "status": "observed",
                                    "evidence": ["fixture"], **fields})["handle"]

    def ask(self, action, value, projects=("Alpha",)):
        return cortex_reader.respond({"db": str(self.path), "projects": list(projects),
                                      "action": action, "value": value})

    def found(self, words, projects=("Alpha",)):
        return [hit["handle"] for hit in self.ask("find", words, projects)["hits"]]

    def missing(self, handle, projects=("Alpha",)):
        with self.assertRaisesRegex(ValueError, "Unknown handle"):
            self.ask("read", handle, projects)

    def test_hidden_correction_hides_every_finding_it_outdates(self):
        first = self.save("Alpha", "otter valve one")
        second = self.save("Alpha", "otter valve two", supersedes=[first])
        self.assertEqual(self.ask("read", first)["replaced_by"], second)
        hidden = self.save("Gamma", "otter valve three", supersedes=[second])
        for handle in (first, second, hidden):
            self.missing(handle)
        self.assertEqual(self.found("otter valve"), [])
        self.assertEqual(self.ask("read", second, ("Alpha", "Gamma"))["replaced_by"], hidden)

    def test_hidden_original_leaves_no_handle_or_tag(self):
        oldest = self.save("Gamma", "private one", tags=["zebracode"])
        hidden = self.save("Gamma", "private two", tags=["quaggacode"], supersedes=[oldest])
        shown = self.save("Alpha", "otter valve", tags=["otter"], supersedes=[hidden])
        later = self.save("Alpha", "otter valve again", supersedes=[shown])
        for handle in (shown, later):
            text = str(self.ask("read", handle))
            for secret in (oldest, hidden, "zebracode", "quaggacode"):
                self.assertNotIn(secret, text)
        self.assertNotIn("supersedes", self.ask("read", shown))
        self.assertEqual(self.ask("read", later)["supersedes"], [shown])
        self.assertEqual(self.ask("read", later)["tags"], ["otter"])
        self.assertEqual(self.found("zebracode"), [])
        self.assertEqual(self.found("quaggacode"), [])
        self.assertEqual(self.found("zebracode", ("Alpha", "Gamma")), [later])

    def test_older_corrections_do_not_leak_uncopied_tags(self):
        # Corrections saved before tags were copied get their tags from the index alone.
        hidden = self.save("Gamma", "private", tags=["zebracode"])
        kept = self.save("Alpha", "lantern", tags=["lampcode"])
        with closing(sqlite3.connect(self.path)) as db, db:
            shown = synapse.put(db, {"project": "Alpha", "claim": "otter valve", "status": "observed",
                                     "evidence": ["fixture"], "supersedes": [hidden, kept],
                                     "contract": cortex.CONTRACT})
            db.execute("INSERT INTO findings VALUES (?,1,NULL)", (shown,))
            db.execute("UPDATE findings SET replaced_by=? WHERE handle IN (?,?)", (shown, hidden, kept))
            self.assertEqual([h["handle"] for h in cortex.search(db, "zebracode")], [shown])
        self.assertEqual(self.found("zebracode"), [])
        self.assertEqual(self.found("lampcode"), [shown])
        self.assertEqual(self.ask("read", shown)["supersedes"], [kept])

    def test_a_chosen_tag_is_removed_if_any_hidden_ancestor_has_it(self):
        oldest = self.save("Gamma", "private one", tags=["zebracode"])
        with closing(sqlite3.connect(self.path)) as db, db:
            hidden = synapse.put(db, {"project": "Gamma", "claim": "private two", "status": "observed",
                                      "evidence": ["fixture"], "supersedes": [oldest], "contract": cortex.CONTRACT})
            db.execute("INSERT INTO findings VALUES (?,1,NULL)", (hidden,))
            db.execute("UPDATE findings SET replaced_by=? WHERE handle=?", (hidden, oldest))
        shown = self.save("Alpha", "otter valve", tags=["zebracode", "otter"], supersedes=[hidden])
        self.assertEqual(self.ask("read", shown)["tags"], ["otter"])
        self.assertEqual(self.found("zebracode"), [])

    def test_other_records_with_a_granted_project_stay_hidden(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            campaign = synapse.put(db, {"contract": "sisyphus.campaign/v1", "project": "Alpha",
                                        "claim": "otter valve"})
        self.missing(campaign)
        self.assertEqual(self.found("otter valve"), [])

    def test_hits_are_limited_and_counted(self):
        for number in range(7):
            self.save("Alpha", f"otter valve {number}")
        self.save("Gamma", "otter valve hidden")
        result = self.ask("find", "otter valve")
        self.assertEqual((len(result["hits"]), result["more"]), (5, 2))

    def test_a_changed_record_is_refused(self):
        handle = self.save("Alpha", "otter valve")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE artifacts SET payload=replace(payload, 'otter', 'stoat')")
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.ask("read", handle)

    def test_database_is_read_only(self):
        self.save("Alpha", "otter valve")
        with mock.patch.object(cortex_reader, "find", lambda db, *_: db.execute("DELETE FROM findings")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                self.ask("find", "otter valve")

    def test_wal_database_is_refused_without_side_files(self):
        handle = self.save("Alpha", "otter valve")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
        before = sorted(p.name for p in self.path.parent.iterdir())
        with self.assertRaisesRegex(ValueError, "WAL"):
            self.ask("read", handle)
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), before)


if __name__ == "__main__":
    unittest.main()
