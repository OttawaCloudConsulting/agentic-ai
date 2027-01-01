"""Replay the 1 December study. Needs its saved files, which are not in this repository:
    MODEL_SELECTION_STUDY=<study folder> python3 -m unittest test_replay
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import analyse  # noqa: E402
from common import Data, read  # noqa: E402
from december import convert  # noqa: E402

STUDY = os.environ.get("MODEL_SELECTION_STUDY", "")


@unittest.skipUnless(os.path.isdir(STUDY), "set MODEL_SELECTION_STUDY to the December study folder")
class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        convert(STUDY, cls.tmp.name + "/seven")
        convert(STUDY, cls.tmp.name + "/eleven", with_dropped=True)
        cls.seven, cls.eleven = Data(cls.tmp.name + "/seven"), Data(cls.tmp.name + "/eleven")
        cls.saved = lambda self, name: read(os.path.join(STUDY, "data", name))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_routing_matches_every_slot(self):
        ours, slots = analyse.route(self.seven), 0
        for key, old in self.saved("iter06-routing.json").items():
            for field, value in old.items():
                self.assertEqual(ours[key][field], value, f"{key}.{field}")
            slots += sum(s in old for s in analyse.SLOTS)
        self.assertEqual(slots, 63)

    def test_profiles_match(self):
        self.assertEqual(analyse.profile(self.seven), self.saved("iter07-profile.json"))
        self.assertEqual(analyse.profile(self.seven, uncapped=True), self.saved("iter07-profile-uncapped.json"))

    def test_effort_check_matches(self):
        models = ["Fable 5.2", "Opus 5.5", "Sonnet 5.5", "Haiku 5.5", "GPT-6.2 Astra", "GPT-6.2 Sol", "GPT-6.1 Terra", "Gemini 4 Neon"]
        self.assertEqual(analyse.effort_check(self.eleven, models), self.saved("iter04-effort-check.json"))

    def test_same_task_costs_match(self):
        ours = analyse.same_task(self.eleven)
        left_out = 0
        for bench, old in self.saved("iter02-bench-subcost.json").items():
            key = lambda p: (p["label"], round(p["score"], 6), round(p["api"], 8), round(p["sub"], 8))
            own = {f"{r['model']} {r['effort']}" for r in self.eleven.rows(bench) if "~" in r["variantId"]}  # the study priced these by mistake
            kept = [p for p in old["points"] if p["label"] not in own]
            left_out += len(old["points"]) - len(kept)
            self.assertEqual(sorted(map(key, ours[bench]["points"])), sorted(map(key, kept)), bench)
            if len(kept) == len(old["points"]):
                self.assertEqual(sorted(ours[bench]["undominated"]), sorted(old["all"]), bench)
        self.assertEqual(left_out, 3)


if __name__ == "__main__":
    unittest.main()
