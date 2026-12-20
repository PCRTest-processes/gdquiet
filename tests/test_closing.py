"""Closing GD Quiet: what's put back first, and what's finished after."""

from __future__ import annotations

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import fake, stop_worker  # noqa: E402

import obs_clips  # noqa: E402
from test_app import web_app  # noqa: E402
from test_obs_clips import FakeObs  # noqa: E402


class ClosingTests(unittest.TestCase):
    def test_sound_comes_back_before_clips_are_finished(self) -> None:
        with web_app() as (app, _api):
            stop_worker(app)
            order: list[str] = []
            app.audio_ctrl.restore = lambda: order.append("sound back")
            app.obs_clipper.shutdown = fake(lambda: order.append("clips"))
            with patch("web_ui.mark_clean_exit", side_effect=lambda: order.append("clean exit")):
                app._cleanup_sync()
            self.assertEqual(order, ["sound back", "clips", "clean exit"])

    def test_the_window_goes_away_before_the_cleanup(self) -> None:
        with web_app() as (app, _api):
            order: list[str] = []
            app.window = MagicMock()
            app.window.hide.side_effect = lambda: order.append("hidden")
            app._shutdown_and_save = lambda: order.append("cleanup")
            try:
                self.assertTrue(app._on_window_closing())
            finally:
                app.window = None
            self.assertEqual(order, ["hidden", "cleanup"])

    def test_a_cut_still_running_as_gd_quiet_closes_is_stopped_cleanly(self) -> None:
        obs = FakeObs()
        self.addCleanup(obs.close)
        folder = Path(tempfile.mkdtemp())
        rec = folder / "2026-12-03 18-00-00.mkv"
        rec.write_bytes(b"recording")
        obs.record_on, obs.record_seconds, obs.record_path = True, 3600.0, str(rec)
        clipper = obs_clips.ObsClipper(lambda: (obs.port, ""), get_options=lambda: {"long_record": True})
        clipper._own_recording = True
        clipper._pending = [{"reason": "Tidal Wave complete", "rename_to": None, "folder": None,
                             "start": 0.0, "end": 3500.0, "at": time.time()}]
        started = threading.Event()

        def slow_cut(src, dst, start, end=None, cancel=None):
            Path(dst).write_bytes(b"half a clip")    # a long attempt: still copying
            started.set()
            while not (cancel is not None and cancel.is_set()):
                time.sleep(0.01)
            raise obs_clips.CutCancelled("GD Quiet closed before the clip was cut")

        with patch.object(obs_clips, "cut_video", slow_cut):
            clipper.shutdown(timeout=0.3)
        self.assertTrue(started.is_set())
        self.assertFalse(any(p.name.startswith("Tidal Wave") for p in folder.iterdir()))   # no broken clip
        self.assertTrue(rec.exists())                     # the recording it's in is kept
        self.assertIn("GD Quiet closed first", clipper.status["message"])
        self.assertFalse(clipper._busy)


if __name__ == "__main__":
    unittest.main()
