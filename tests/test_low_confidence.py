"""Checks added while testing the least-proven features (7.9.7): a level's best following
Settings > Best % and attempts everywhere, and the Developer tab's Inspect reaching the window."""

from __future__ import annotations

import inspect as pyinspect
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402


class BestFollowsTheSettingTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_label_enabled=True, level_profiles={
            "id:14": {"name": "Clubstep (14)", "level_id": "14", "enabled": True,
                      "best_percent": 70.0, "attempts": 400, "gd_best": 62.0, "gd_attempts": 740},
        })
        self.web, self.app, self.done = make_app(cfg)
        self.api = self.web.WebApi(self.app)
        self.app._active_level_key = "id:14"
        self.app._active_level_name = "Clubstep (14)"

    def tearDown(self) -> None:
        self.done()

    def row(self) -> dict:
        return next(r for r in self.api.get_state()["levels"] if r["key"] == "id:14")

    def test_geometry_dashs_numbers_win_while_on(self) -> None:
        self.assertEqual((self.row()["best"], self.row()["attempts"]), (62.0, 740))
        self.assertEqual(self.app._rule_values()["level.best"], 62.0)

    def test_counted_by_gd_quiet_shows_only_gd_quiets(self) -> None:
        self.api.set_setting("memory_read_stats", False)
        self.assertEqual((self.row()["best"], self.row()["attempts"]), (70.0, 400))   # (no stale game numbers)
        self.assertFalse(self.row()["stats_from_game"])
        self.assertEqual(self.app._rule_values()["level.best"], 70.0)


class InspectTests(unittest.TestCase):
    def test_inspect_reaches_the_window(self) -> None:
        import web_ui

        src = pyinspect.getsource(web_ui.run_web_app)
        self.assertIn('webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False', src)
        self.assertIn("debug=inspect,", src)

    def test_this_pywebview_honours_it(self) -> None:
        import webview.platforms.edgechromium as edge

        src = Path(edge.__file__).read_text(encoding="utf-8")
        self.assertIn("AreDevToolsEnabled = _state['debug']", src)
        self.assertIn("OPEN_DEVTOOLS_IN_DEBUG", src)


if __name__ == "__main__":
    unittest.main()
