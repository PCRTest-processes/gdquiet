"""Settings > Windows notifications: the Recent notifications log."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import config  # noqa: E402


ROOT = Path(__file__).resolve().parent.parent


UI = ROOT / "app" / "ui"


class NotificationLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.w, self.app, self.done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(self.done)
        self.app._notify_rows = []
        self.shown = []

        class Icon:
            def notify(inner, body, head):
                self.shown.append((head, body))

        self.app.tray_icon = Icon()

    def rows(self):
        return self.app.get_notifications()["rows"]

    def test_shown_and_not_shown_with_why(self) -> None:
        with patch.object(self.app, "_window_out_of_sight", return_value=True), \
                patch.object(self.app, "_game_in_front", return_value=False):
            self.assertTrue(self.app._notify("best", "New best!", "New best on {0}: {1}%", "Bloodbath", "54"))
        with patch.object(self.app, "_window_out_of_sight", return_value=False):
            self.app._notify("goal", "Goal reached", "Goal reached: {0}", "10 runs")
        rows = self.rows()
        self.assertEqual([r["why"] for r in rows], ["window", "shown"])   # newest first
        self.assertEqual(rows[1]["text"], "New best on Bloodbath: 54%")

    def test_playing_and_switched_off(self) -> None:
        with patch.object(self.app, "_window_out_of_sight", return_value=True), \
                patch.object(self.app, "_game_in_front", return_value=True):
            self.app._notify("best", "New best!", "x")
            self.app._notify("update", "GD Quiet update ready", "y")
        self.app.cfg["notify_goal"] = False
        self.app._notify("goal", "Goal reached", "z")
        self.assertEqual([r["why"] for r in self.rows()], ["off", "later", "playing"])
        self.assertEqual(self.shown, [])

    def test_an_update_asked_again_and_again_is_one_row(self) -> None:
        with patch.object(self.app, "_window_out_of_sight", return_value=True), \
                patch.object(self.app, "_game_in_front", return_value=True):
            for _ in range(5):
                self.app._notify("update", "GD Quiet update ready", "Version {0} is ready.", "8.3.3")
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["times"], 5)

    def test_kept_between_starts_and_capped(self) -> None:
        import app_notify

        with patch.object(self.app, "_window_out_of_sight", return_value=False):
            for i in range(app_notify.NOTIFY_LOG_KEEP + 10):
                self.app._notify("goal", "Goal reached", f"Goal {i}")
        saved = json.loads((config.app_data_dir() / app_notify.NOTIFY_LOG_FILE).read_text(encoding="utf-8"))
        self.assertEqual(len(saved), app_notify.NOTIFY_LOG_KEEP)
        del self.app._notify_rows
        self.assertEqual(len(self.rows()), app_notify.NOTIFY_LOG_KEEP)
        self.assertEqual(self.app.clear_notifications()["rows"], [])

    def test_page(self) -> None:
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="nt-recent"', html)
        from web_api import WebApi

        self.assertIn("rows", WebApi(self.app).get_notifications())


if __name__ == "__main__":
    unittest.main()
