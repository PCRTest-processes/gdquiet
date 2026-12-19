"""8.2.12: with Geometry Dash closed, the sidebar's status says "Game closed" (and no
leftover %), and the Overview's Current setup says whether it's running."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "app" / "ui"


class GameClosedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.w, self.app, self.done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(self.done)

    def status(self) -> dict:
        return self.app.get_state(False, False)["status"]

    def test_closed(self) -> None:
        self.app._rule_edges["game"] = False
        st = self.status()
        self.assertEqual((st["code"], st["sub"], st["game_open"]), ("closed", "Open Geometry Dash to start", False))

    def test_open_or_not_checked_yet_is_watching(self) -> None:
        for value in (True, None):
            with self.subTest(game=value):
                self.app._rule_edges["game"] = value
                st = self.status()
                self.assertEqual(st["code"], "watching")
                self.assertEqual(st["game_open"], value)

    def test_paused_still_says_paused(self) -> None:
        self.app._rule_edges["game"] = False
        self.app.cfg["watch_enabled"] = False
        self.assertEqual(self.status()["code"], "paused")

    def test_no_leftover_percent_when_closed(self) -> None:
        self.app._last_percent_value = 2.11
        import time

        self.app._last_percent_seen_at = time.monotonic()
        self.app._rule_edges["game"] = True
        self.assertEqual(self.app.get_live()["percent"], 2.11)
        self.app._rule_edges["game"] = False
        self.assertIsNone(self.app.get_live()["percent"])

    def test_the_page_shows_it(self) -> None:
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="ov-setup-game"', html)
        js = (UI / "app-state.js").read_text(encoding="utf-8")
        self.assertIn('status.code === "closed" ? "Game closed"', js)
        css = (UI / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".watcher-head.closed", css)


if __name__ == "__main__":
    unittest.main()
