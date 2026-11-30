import copy
import json
import os
from pathlib import Path
import tempfile
import unittest

import metron


def draft(**changes):
    return {"objective": "Find the cheapest route that stays correct", "workload": "fixture",
            "subject": "tree-1", "environment": "fixture host", "tools": "tools-1",
            "evaluator": "exact-json/v1", "reproduce": "python -m unittest", "limits": ["fixture"],
            "cost_unit": "usd", "routes": ["small", "large"], "repeats": 2,
            "packets": {"a": {"text": "Add 1 and 1.", "answer": {"sum": 2}},
                        "b": {"text": "Is 3 odd?", "answer": {"odd": True, "note": None}}}, **changes}


def run(contract, costs=(("small", 0.1), ("large", 1.0))):
    attempts = [{"session": f"{route}-{name}-{repeat}", "route": route, "packet": name, "prompt": metron.prompt(contract, name),
                 "tools": contract["tools"], "subject": contract["subject"], "outcome": "finished",
                 "answer": copy.deepcopy(contract["packets"][name]["answer"]), "executed": True,
                 "cost": cost + repeat / 100, "seconds": 1.0}
                for route, cost in costs for name in contract["packets"] for repeat in range(2)]
    return {"attempts": attempts, "acquisition": {route: 0 for route, _ in costs}}


class MetronTests(unittest.TestCase):
    def setUp(self):
        self.contract = metron.seal(draft())
        self.record = run(self.contract)

    def decide(self):
        return metron.judge(self.contract, self.record)

    def abstains(self, reason):
        result = self.decide()
        self.assertEqual(result["decision"], "abstain")
        self.assertIsNone(result["route"])
        self.assertIn(reason, " ".join(result["problems"]))
        return result

    def test_recommends_the_cheapest_correct_route_for_this_workload_only(self):
        result = self.decide()
        self.assertEqual((result["decision"], result["route"], result["workload"]),
                         ("recommend", "small", "fixture"))
        self.assertAlmostEqual(result["routes"]["small"]["cost"], 0.42)
        self.assertEqual(result["problems"], [])

    def test_wrong_fast_route_loses_even_when_it_is_cheaper(self):
        self.record["attempts"][0]["answer"] = {"sum": 3}
        result = self.decide()
        self.assertEqual((result["route"], result["routes"]["small"]["wrong"]), ("large", 1))

    def test_native_types_must_match(self):
        for wrong in ({"sum": 2.0}, {"sum": "2"}, {"sum": 2, "extra": 1}, None):
            self.record["attempts"][0]["answer"] = wrong
            self.assertEqual(self.decide()["routes"]["small"]["wrong"], 1, wrong)
        self.record["attempts"][0]["answer"] = {"sum": 2}
        self.record["attempts"][2]["answer"] = {"odd": 1, "note": None}
        self.assertEqual(self.decide()["routes"]["small"]["wrong"], 1)

    def test_launch_before_the_freeze_never_counts(self):
        # The prompt was sent before this contract existed, so it cannot hold its commitment.
        self.record["attempts"][0]["prompt"] = self.contract["packets"]["a"]["text"]
        self.abstains("prompt")

    def test_contract_changed_after_launch_never_counts(self):
        self.contract["packets"]["a"]["answer"] = {"sum": 3}
        for attempt in self.record["attempts"]:
            if attempt["packet"] == "a":
                attempt["answer"] = {"sum": 3}
        self.abstains("prompt")

    def test_same_draft_frozen_twice_has_different_commitments(self):
        # The salt stops a tested session from checking guesses against the commitment.
        self.assertNotEqual(metron.commitment(metron.seal(draft())), metron.commitment(self.contract))
        self.assertNotIn(self.contract["salt"], metron.prompt(self.contract, "a"))

    def test_incomplete_or_mismatched_evidence_abstains(self):
        for field, value, reason in (("outcome", "cut off", "unfinished"), ("cost", None, "cost"),
                                     ("cost", float("nan"), "cost"), ("cost", -1, "cost"), ("cost", True, "cost"),
                                     ("seconds", None, "time"), ("tools", "tools-2", "tools"),
                                     ("subject", "tree-2", "subject"), ("executed", None, "execution"),
                                     ("executed", False, "execution")):
            with self.subTest(field=field, value=value):
                self.record = run(self.contract)
                self.record["attempts"][0][field] = value
                self.abstains(reason)

    def test_missing_extra_and_unplanned_attempts_abstain(self):
        self.record["attempts"].pop()
        self.abstains("2 attempts")
        self.record = run(self.contract)
        self.record["attempts"].append({**self.record["attempts"][0], "session": "extra"})
        self.abstains("2 attempts")
        for field in ("route", "packet"):
            self.record = run(self.contract)
            self.record["attempts"].append({**self.record["attempts"][0], field: "surprise"})
            self.abstains("unplanned")

    def test_acquisition_cost_is_required_and_can_change_the_winner(self):
        del self.record["acquisition"]["small"]
        self.abstains("acquisition")
        self.record["acquisition"]["small"] = None
        self.abstains("acquisition")
        self.record["acquisition"]["small"] = 10
        self.abstains("cheaper")

    def test_overlapping_costs_abstain(self):
        self.record = run(self.contract, (("small", 0.100), ("large", 0.105)))
        self.abstains("overlap")

    def test_costs_that_only_touch_still_overlap(self):
        for attempt in self.record["attempts"]:
            attempt["cost"] = 0.5 if attempt["route"] == "small" or attempt["session"].endswith("0") else 1.0
        self.abstains("overlap")

    def test_one_session_cannot_fill_two_repeats(self):
        attempts = self.record["attempts"]
        attempts[1] = copy.deepcopy(attempts[0])
        self.abstains("another attempt's session")
        attempts[1]["session"] = " " + attempts[0]["session"] + " "
        self.abstains("another attempt's session")
        # A session is one launch, so it cannot cover another route or packet either.
        self.record = run(self.contract)
        self.record["attempts"][-1]["session"] = self.record["attempts"][0]["session"]
        self.abstains("another attempt's session")
        for value in (None, "", "  ", 7, True):
            self.record = run(self.contract)
            self.record["attempts"][0]["session"] = value
            self.abstains("does not name its session")

    def test_judge_rejects_contracts_that_cannot_be_frozen(self):
        for change in ({"repeats": 1}, {"routes": ["small"]}, {"routes": ["small", "small"]}, {"salt": ""},
                       {"salt": "A" * 64}, {"salt": None}, {"contract": "other/v9"}, {"limits": []}, {"surprise": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                contract = {**self.contract, **change}
                metron.judge(contract, run(contract))

    def test_files_with_repeated_keys_or_invalid_numbers_are_refused(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "record.json"
            for text in ('{"cost": null, "cost": 0.1}', '{"packets": {"a": 1, "a": 2}}',
                         '{"cost": NaN}', '{"cost": Infinity}'):
                path.write_text(text, encoding="utf8")
                with self.subTest(text=text), self.assertRaises(ValueError):
                    metron.load(path)

    def test_unusable_numbers_abstain_and_output_stays_valid_json(self):
        self.record["attempts"][0]["cost"] = 10 ** 400
        self.abstains("cost is unknown")
        for huge in (1e308, 10 ** 308):
            with self.subTest(huge=huge):
                self.record = run(self.contract)
                for attempt in self.record["attempts"]:
                    if attempt["route"] == "large":
                        attempt["cost"] = huge
                result = self.abstains("total")
                json.dumps(result, allow_nan=False)
                self.assertIsNone(result["routes"]["large"]["cost"])

    def test_no_correct_route_abstains(self):
        for attempt in self.record["attempts"]:
            attempt["answer"] = {}
        self.abstains("no route")

    def test_unknown_total_stays_unknown(self):
        self.record["attempts"][0]["cost"] = None
        self.assertIsNone(self.decide()["routes"]["small"]["cost"])

    def test_small_or_incomplete_contracts_cannot_be_frozen(self):
        one = {"a": {"text": "x", "answer": 1}}
        for change in ({"repeats": 1}, {"repeats": True}, {"packets": one}, {"routes": ["small"]},
                       {"routes": ["small", "small"]}, {"evaluator": ""}, {"limits": []},
                       {"packets": {**one, "b": {"text": "", "answer": 1}}},
                       {"packets": {**one, "b": {"text": "x"}}}, {"surprise": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                metron.seal(draft(**change))

    def test_freeze_keeps_the_key_out_of_workspaces_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            work = root / "work"
            work.mkdir()
            private = root / "private.json"
            with self.assertRaisesRegex(ValueError, "workspace"):
                metron.freeze(draft(), work / "nested" / "key.json", [work])
            with self.assertRaisesRegex(ValueError, "workspace"):
                metron.freeze(draft(), private, [])
            (root / "file.txt").write_text("x", encoding="utf8")
            for bad in ("", "  ", root / "wrok", root / "file.txt"):
                with self.subTest(workspace=bad), self.assertRaisesRegex(ValueError, "workspace"):
                    metron.freeze(draft(), private, [work, bad])
            # On Windows, this name would store the key on the workspace folder itself.
            with self.assertRaisesRegex(ValueError, "file name"):
                metron.freeze(draft(), root / "work:key.json", [work])
            self.assertFalse(private.exists())
            receipt = metron.freeze(draft(), private, [work])
            saved = json.loads(private.read_text(encoding="utf8"))
            self.assertEqual(receipt["commitment"], metron.commitment(saved))
            self.assertNotIn("answer", json.dumps(receipt["prompts"]))
            self.assertEqual(receipt["prompts"]["a"], metron.prompt(saved, "a"))
            before = private.read_bytes()
            with self.assertRaises(FileExistsError):
                metron.freeze(draft(), private, [work])
            self.assertEqual(private.read_bytes(), before)


    @unittest.skipUnless(os.name == "nt", "Windows gives one folder several spellings")
    def test_freeze_recognizes_other_spellings_of_a_workspace(self):
        with tempfile.TemporaryDirectory() as root:
            work = Path(root).resolve() / "work"
            work.mkdir()
            share = "\\\\localhost\\" + str(work).replace(":", "$", 1)
            for spelling in ("\\\\?\\" + str(work), share):
                if not os.path.isdir(spelling):
                    continue  # The administrative share can be off.
                for key, folder in ((work / "key.json", spelling), (Path(spelling) / "key.json", work)):
                    with self.subTest(key=str(key), folder=str(folder)), \
                            self.assertRaisesRegex(ValueError, "workspace|network"):
                        metron.freeze(draft(), key, [folder])
            self.assertEqual(list(work.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
