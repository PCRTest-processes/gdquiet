"""Settings > Troubleshooting > Why it muted: each mute and unmute with its reason."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import app_mute_log  # noqa: E402
import screen_reader  # noqa: E402


def reading(percent, should_mute, raw=None, **kw) -> screen_reader.ScreenReading:
    return screen_reader.ScreenReading(
        percent=percent,
        raw_text=raw if raw is not None else ("" if percent is None else f"{percent}%"),
        should_mute=should_mute,
        is_playing=kw.pop("is_playing", percent is not None),
        status_text="Watching",
        preview_image=None,
        **kw,
    )


class MuteLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        self.app.cfg.update({"watch_enabled": True, "mute_at_percent": 50.0, "audio_mode": "mute",
                             "selected_apps": ["spotify.exe", "chrome.exe"], "rules": []})

    def whys(self) -> list[str]:
        return [e["why"] for e in self.api.get_mute_log()["entries"]]

    def test_the_watch_loop_says_why(self) -> None:
        self.app._on_screen_reading(reading(42.0, False))
        self.assertEqual(self.whys(), [])                                   # no change: nothing noted
        self.app._on_screen_reading(reading(51.5, True))
        first = self.api.get_mute_log()["entries"][0]
        self.assertEqual((first["what"], first["why"]), ("Muted", "Passed the mute % (50%)"))
        self.assertEqual((first["percent"], first["source"]), (51.5, "the screen"))
        self.assertEqual(first["apps"], ["chrome.exe", "spotify.exe"])
        self.app._on_screen_reading(reading(51.5, True))                   # still muted: not noted again
        self.app._on_screen_reading(reading(51.5, False, stalled=True))
        self.app._on_screen_reading(reading(53.0, True, raw="memory: 53%"))
        self.app._on_screen_reading(reading(None, False))
        entries = self.api.get_mute_log()["entries"]
        self.assertEqual([e["why"] for e in entries],
                         ["Left the level", "Passed the mute % (50%)", "Died", "Passed the mute % (50%)"])
        self.assertEqual(entries[1]["source"], "game memory")
        self.assertEqual(entries[0]["source"], "")                         # (no % read)

    def test_each_kind_of_unmute(self) -> None:
        r = self.app._mute_reason
        self.assertEqual(r(False, reading(30.0, False), 50.0, False, True, True, None), "A new attempt, below the mute % (50%)")
        self.assertEqual(r(False, reading(30.0, False, stalled=True, paused=True), 50.0, False, True, True, None), "Paused")
        self.assertEqual(r(False, reading(100.0, False), 50.0, False, True, True, None), "Beat the level (100%)")
        self.assertEqual(r(False, reading(80.0, False), 50.0, False, True, True, None), "Past the end of the mute zone")
        self.assertEqual(r(False, reading(None, False, is_playing=True), 50.0, False, True, True, None), "Couldn't read the %")
        self.assertEqual(r(False, reading(60.0, False), 50.0, True, True, True, None), "The screen test is running (it never mutes)")
        self.assertEqual(r(False, reading(60.0, False), 50.0, False, False, True, None), "Watching is paused")
        self.assertEqual(r(True, reading(20.0, False), 50.0, False, True, True, True), "A rule")
        with patch.object(self.app, "_run_allows_mute", return_value=False):
            self.assertIn("practice", r(False, reading(60.0, False), 50.0, False, True, False, None))

    def test_buttons_and_links_say_who(self) -> None:
        self.app._apply_mute_state(True, why="Passed the mute % (50%)", percent=55.0, source="the screen")
        self.api.force_restore_all()
        self.assertTrue(self.whys()[0].startswith("Unmute all"))
        with patch.object(self.app, "_deck_status", return_value={}):
            self.app._deck_do("mute", "")
        self.app._on_screen_reading(reading(20.0, False))
        self.assertEqual(self.whys()[0], "Mute now (a Stream Deck link or the phone remote)")
        self.api.toggle_watching()
        self.assertEqual(self.whys()[0], "Watching was paused")

    def test_only_the_last_ones_are_kept_and_diagnostics_has_them(self) -> None:
        for i in range(app_mute_log.MUTE_LOG_SIZE + 10):
            self.app._apply_mute_state(i % 2 == 0, why=f"step {i}")
        entries = self.api.get_mute_log()["entries"]
        self.assertEqual(len(entries), app_mute_log.MUTE_LOG_SIZE)
        self.assertEqual(entries[0]["why"], f"step {app_mute_log.MUTE_LOG_SIZE + 9}")   # newest first
        text = self.api.get_diagnostics()
        self.assertIn("Why it muted", text)
        self.assertIn(f"step {app_mute_log.MUTE_LOG_SIZE + 9}", text)

    def test_ducking_is_named(self) -> None:
        self.app.cfg["audio_mode"] = "duck"
        self.app._apply_mute_state(True, why="x")
        self.assertEqual(self.api.get_mute_log()["entries"][0]["what"], "Ducked")


if __name__ == "__main__":
    unittest.main()
