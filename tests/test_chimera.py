import unittest
import chimera


class ChimeraTest(unittest.TestCase):
    def test_handoff_only_investigates_failures_and_errors(self):
        report = {key: {"objective": key, "expected": 1,
                        "passes": {"current": {"revision": "abc", "matched": matched}}}
                  for key, matched in [("ok", True), ("miss", False), ("error", None)]}
        self.assertEqual([(p["claim"], p["task"]) for p in chimera.findings(report)],
                         [("error", "inspect-check"), ("miss", "investigate-claim")])

    def test_paired_trial_and_wrong_destination(self):
        calls = chimera.trial(["one", "two"])["calls"]
        self.assertEqual([call["route"] for call in calls], ["one", "two", "two", "one"])
        self.assertTrue(all(call["tasks"] == calls[0]["tasks"] for call in calls))
        answers = {key: dict(action=action, target=number)
                   for key, (_, action, number) in chimera.CASES.items()}
        self.assertTrue(all(chimera.score(answers).values()))
        answers["b"]["target"] = 14
        self.assertFalse(chimera.score(answers)["b"])
        with self.assertRaises(ValueError):
            chimera.score({})
