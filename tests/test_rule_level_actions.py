"""8.3.0: rule actions that change the level being played (as the Levels tab does): its
category, on/off, its mute %, favorite, and checking off the start position an attempt
started from."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402
import rules as R  # noqa: E402
import start_positions as SP  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402
from test_start_positions import DEADLOCK  # noqa: E402


class LevelActionTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_profiles={
            "id:1": {"name": "Bloodbath", "level_id": "1", "enabled": False, "difficulty": "extreme_demon"}})
        _web_ui, self.app, self.done = make_app(cfg)
        self.app._active_level_key, self.app._active_level_name = "id:1", "Bloodbath (1)"

    def tearDown(self) -> None:
        self.done()

    def run_action(self, action: dict, values: dict | None = None) -> str:
        clean = R.clean_action(action)
        return self.app._rule_action(clean, values if values is not None else self.app._rule_values())

    def profile(self) -> dict:
        return self.app.cfg["level_profiles"]["id:1"]

    def test_move_to_a_category_with_variables(self) -> None:
        self.assertIn("moved to Extreme Demon", self.run_action({"do": "level_category", "category": "{level.difficulty_name}"}))
        self.assertEqual(self.profile()["category"], "Extreme Demon")
        self.assertIn("Extreme Demon", self.app.cfg["level_categories"])       # made for it
        self.assertIsNotNone(self.app._undo_state())                          # (Undo works, like the tab)
        self.assertIn("taken out", self.run_action({"do": "level_category", "category": ""}))
        self.assertNotIn("category", self.profile())

    def test_on_off_mute_percent_and_favorite(self) -> None:
        self.run_action({"do": "level_on", "on": True})
        self.assertTrue(self.profile()["enabled"])
        self.run_action({"do": "level_mute_at", "value": 72})
        self.assertEqual(self.profile()["mute_at_percent"], 72.0)
        self.run_action({"do": "level_favorite", "on": True})
        self.assertTrue(self.profile()["favorite"])
        self.run_action({"do": "level_favorite", "on": False})
        self.assertNotIn("favorite", self.profile())
        self.run_action({"do": "level_on", "on": False})
        self.assertFalse(self.profile()["enabled"])

    def test_check_off_the_start_position_the_attempt_started_from(self) -> None:
        self.app.startpos_store.put("id:1", "Bloodbath", SP.parse_level(DEADLOCK))
        self.assertIn("didn't start from", self.run_action({"do": "startpos_done"}, {"run.startpos": 0}))
        self.assertIn("#2 checked off", self.run_action({"do": "startpos_done"}, {"run.startpos": 2}))
        self.assertEqual([p["done"] for p in self.app.get_start_positions("id:1")["positions"]], [False, True, False])

    def test_skipped_without_a_saved_level(self) -> None:
        self.app._active_level_key = ""
        self.assertIn("no saved level", self.run_action({"do": "level_on", "on": True}))

    def test_written_as_code_and_back(self) -> None:
        rule = R.parse_rule('rule "Beaten"\nwhen level_complete\ndo\n  level_category "Beaten"\n  level_favorite on\n  startpos_done\nend')
        self.assertEqual([a["do"] for a in rule["do"]], ["level_category", "level_favorite", "startpos_done"])
        again = R.parse_rule(R.rule_code(rule))
        self.assertEqual(again["do"], rule["do"])
        with self.assertRaises(R.RuleError):
            R.parse_rule('rule "x"\nwhen died\ndo\n  level_on\nend')                   # needs on/off


if __name__ == "__main__":
    unittest.main()
