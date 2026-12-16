"""The sidebar level card's extra part (Settings > Sidebar > Level card shows)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402

KEY = "id:14"


class SideCardTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_label_enabled=True, level_profiles={
            KEY: {"name": "Clubstep (14)", "level_id": "14", "enabled": True, "mute_at_percent": 50.0},
        })
        self.web, self.app, self.done = make_app(cfg)
        self.api = self.web.WebApi(self.app)
        self.app.run_stats.reset(KEY)   # (run data persists between tests in the sandbox)
        for a, b in [(0, 12), (0, 30), (42.8, 61), (42.8, 100)]:
            self.app.run_stats.add(KEY, "Clubstep (14)", a, b, completed=b >= 100)

    def tearDown(self) -> None:
        self.done()

    def test_the_setting_only_takes_its_choices(self) -> None:
        self.assertEqual(self.app.cfg["side_card_extra"], "runs")
        self.api.set_setting("side_card_extra", "session")
        self.assertEqual(self.app.cfg["side_card_extra"], "session")
        self.api.set_setting("side_card_extra", "nonsense")
        self.assertEqual(self.app.cfg["side_card_extra"], "session")

    def test_latest_runs(self) -> None:
        d = self.api.get_side_card(KEY, "runs")
        self.assertEqual(d["runs"][-1], [42.8, 100.0])
        self.assertEqual(len(d["runs"]), 4)

    def test_this_session(self) -> None:
        d = self.api.get_side_card(KEY, "session")
        self.assertEqual(d["tries"], 4)
        self.assertEqual(d["best_from_0"], 30)
        self.assertEqual(d["furthest"], 100)

    def test_goal_and_days_and_deaths_answer(self) -> None:
        self.assertIsNone(self.api.get_side_card(KEY, "goal")["goal"])   # (none set: the card says how)
        self.assertIn("days", self.api.get_side_card(KEY, "days"))
        self.assertIn("summary", self.api.get_side_card(KEY, "deaths"))
        self.assertEqual(self.api.get_side_card(KEY, "bogus"), {"kind": "bogus", "key": KEY})

    def test_quick_controls_nudge_the_level(self) -> None:
        self.api.nudge_level_pct(KEY, 1)
        self.assertEqual(self.app.cfg["level_profiles"][KEY]["mute_at_percent"], 51.0)
        self.api.nudge_level_pct(KEY, -1)
        self.api.nudge_level_pct(KEY, -1)
        self.assertEqual(self.app.cfg["level_profiles"][KEY]["mute_at_percent"], 49.0)


if __name__ == "__main__":
    unittest.main()
