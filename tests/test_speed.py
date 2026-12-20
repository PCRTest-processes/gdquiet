"""GD Quiet's own CPU use and lag: work that's skipped or reused so the game and the window stay smooth."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import BASE_CONFIG, make_app  # noqa: E402

import memory_reader as mr  # noqa: E402
import window_audio  # noqa: E402


class LagTests(unittest.TestCase):
    def test_sessions_skip_reading_every_speaker_property(self) -> None:
        # pycaw's own version read every property of the speakers (25 ms) on each call.
        from pycaw.pycaw import AudioUtilities

        self.assertIs(AudioUtilities.GetAudioSessionManager, window_audio._fast_session_manager)

    def test_percent_label_search_backs_off_in_the_same_level(self) -> None:
        with patch.object(mr, "_kernel32"):
            reader = mr.GameLevelReader()
        clock = [1000.0]
        with patch.object(reader, "_play_layer", return_value=0x5000), patch.object(
            reader, "_find_label", return_value=None
        ) as search, patch.object(mr.time, "monotonic", side_effect=lambda: clock[0]):
            for _ in range(60):          # a minute of reads, one a second
                reader.read_percent()
                clock[0] += 1.0
            # 1 s, 1 s, 1 s, then 2, 4, 8, 10, 10...: about 9 searches, not 60.
            self.assertLess(search.call_count, 12)
            calls = search.call_count
            # A new level (another PlayLayer) searches straight away again.
            with patch.object(reader, "_play_layer", return_value=0x6000):
                reader.read_percent()
            self.assertEqual(search.call_count, calls + 1)

    def test_the_pages_refresh_leaves_out_the_level_profiles(self) -> None:
        cfg = dict(BASE_CONFIG)
        cfg["level_profiles"] = {"id:1": {"name": "A", "level_id": "1", "enabled": True, "mute_at_percent": 50.0}}
        web_ui, app, done = make_app(cfg)
        try:
            api = web_ui.WebApi(app)
            slim = api.get_state(True, True)
            self.assertNotIn("level_profiles", slim["cfg"])
            self.assertEqual([l["key"] for l in slim["levels"]], ["id:1"])   # the page's list is still there
            self.assertIn("level_profiles", api.get_state()["cfg"])           # the full state is unchanged
        finally:
            done()


if __name__ == "__main__":
    unittest.main()
