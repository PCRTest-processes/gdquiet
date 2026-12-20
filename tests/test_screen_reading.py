"""Reading the % from the screen: the capture, OCR scans, the read area, the screen test, and when a reading counts as play."""

from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import BASE_CONFIG, some  # noqa: E402

import config  # noqa: E402
import screen_reader  # noqa: E402
import screen_reader as sr  # noqa: E402
from PIL import Image  # noqa: E402
from test_app import web_app  # noqa: E402


class FakeOcr:
    def __init__(self) -> None:
        self.widths: list[int] = []
        self.quick: list[bool] = []
        self.luma: list[bool] = []

    def read_percent_with_meta(self, img: Image.Image, last_percent=None, prefer_luma=False, quick=False):
        self.widths.append(img.width)
        self.quick.append(quick)
        self.luma.append(prefer_luma)
        return None, "", None, prefer_luma


class CoveredGameTests(unittest.TestCase):
    def test_percent_isnt_read_from_a_window_covering_the_game(self) -> None:
        import screen_reader as sr

        readings: list = []
        cfg = dict(BASE_CONFIG)
        cfg["level_label_enabled"] = False
        w = sr.ScreenPercentWatcher(get_settings=lambda: cfg, on_reading=readings.append)

        class NoGrab:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def grab(self, _rect):
                raise AssertionError("read the screen while the game was covered")

        with patch.object(sr, "compute_capture_rect", return_value=({"left": 0, "top": 0, "width": 1920, "height": 108}, "GD")), \
                patch.object(sr, "region_shows_process", return_value=False), \
                patch.object(sr.mss, "MSS", return_value=NoGrab()), \
                patch.object(sr.WinRtPercentOcr, "available", return_value=True):
            w.start()
            deadline = time.monotonic() + 3
            while not readings and time.monotonic() < deadline:
                time.sleep(0.05)
            w.stop()
            time.sleep(0.3)
        self.assertTrue(readings)
        self.assertIn("covered", readings[0].status_text)
        self.assertFalse(any(r.should_mute for r in readings))


class RegionTests(unittest.TestCase):
    def test_9_a_damaged_region_falls_back(self) -> None:
        from unittest.mock import patch

        # A pretend game window, so the region's own values are what's read.
        with patch.object(screen_reader, "find_window_client_rect", return_value=(0, 0, 800, 600)):
            for bad in ({"kind": "window_rel"}, {"kind": "window_rel", "rx": "x", "ry": 0, "rw": 1, "rh": 1},
                        {"kind": "screen", "left": "abc"}, {"kind": "screen", "width": None}):
                self.assertIsNone(screen_reader.compute_region_rect(bad, "geometrydash.exe"), bad)   # raised before
            ok = screen_reader.compute_region_rect({"kind": "window_rel", "rx": 0.1, "ry": 0, "rw": 0.5, "rh": 0.1},
                                                   "geometrydash.exe")
            self.assertEqual(some(some(ok)[0])["left"], 80)


class ScreenTestTests(unittest.TestCase):
    def test_1_the_headline_uses_the_tests_length(self) -> None:
        with web_app() as (app, api):
            api.set_setting("test_duration_s", 60)
            st = api.toggle_screen_test()
            self.assertEqual(st["status"]["headline"], "TESTING (60S)")
            api.toggle_screen_test()
        with web_app() as (app, api):
            api.set_setting("test_duration_s", 45)
            self.assertIn("Start 45s test", app.get_state()["test"]["verdict"])

    def test_5_a_test_started_while_paused_pauses_watching_again(self) -> None:
        with web_app() as (app, api):
            api.set_setting("watch_enabled", False)
            api.toggle_screen_test()
            self.assertTrue(app.cfg["watch_enabled"])                   # needed to read the screen
            api.toggle_screen_test()                                    # stopped
            self.assertFalse(app.cfg["watch_enabled"])                  # back how it was

    def test_5_a_test_while_watching_leaves_watching_on(self) -> None:
        with web_app() as (app, api):
            api.toggle_screen_test()
            api.toggle_screen_test()
            self.assertTrue(app.cfg["watch_enabled"])

    def test_6_the_chart_gets_a_few_hundred_points_at_most(self) -> None:
        with web_app() as (app, api):
            api.toggle_screen_test()
            app.test_session.samples = [(i / 250, float(i % 100)) for i in range(30000)]
            samples = app.get_state()["test"]["samples"]
            self.assertLessEqual(len(samples), app.TEST_CHART_POINTS)
            self.assertEqual(samples[-1], app.test_session.samples[-1])   # the newest point is kept


class WatcherTests(unittest.TestCase):
    def test_8_a_crash_handling_a_level_reading_is_logged(self) -> None:
        def boom(*_a):
            raise RuntimeError("kaboom")

        watcher = screen_reader.ScreenPercentWatcher(lambda: {}, lambda r: None, on_level_result=boom)
        with self.assertLogs("gdquiet", level="ERROR") as logs:
            watcher._post_level_result("Clubstep", "Clubstep", None, "ok")
        self.assertTrue(any("kaboom" in line for line in logs.output))


class ScanSpeedDefaultsTests(unittest.TestCase):
    def tearDown(self) -> None:
        config.config_path().unlink(missing_ok=True)

    def _load_with(self, saved: dict) -> dict:
        path = config.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(saved), encoding="utf-8")
        return config.load_config()

    def test_old_default_speeds_move_to_the_lighter_ones(self) -> None:
        cfg = self._load_with({"scan_interval_playing_ms": 15, "scan_interval_idle_ms": 45})
        self.assertEqual(cfg["scan_interval_playing_ms"], config.DEFAULT_CONFIG["scan_interval_playing_ms"])
        self.assertEqual(cfg["scan_interval_idle_ms"], config.DEFAULT_CONFIG["scan_interval_idle_ms"])
        self.assertGreaterEqual(cfg["scan_interval_playing_ms"], 30)
        self.assertGreaterEqual(cfg["scan_interval_idle_ms"], 200)

    def test_a_speed_you_typed_in_is_kept(self) -> None:
        cfg = self._load_with({"scan_interval_playing_ms": 20, "scan_interval_idle_ms": 100})
        self.assertEqual((cfg["scan_interval_playing_ms"], cfg["scan_interval_idle_ms"]), (20, 100))

    def test_fast_memory_reads_are_not_every_4_ms(self) -> None:
        self.assertGreaterEqual(sr.MEMORY_READ_WAIT_S["fast"], 0.01)


class ScreenScanTests(unittest.TestCase):
    def test_menus_read_the_whole_capture_at_most_once_a_second(self) -> None:
        watcher = sr.ScreenPercentWatcher(get_settings=dict, on_reading=lambda _r: None)
        ocr = FakeOcr()
        img = Image.new("RGB", (1920, 108))
        for _ in range(10):
            watcher._scan_image(ocr, img, auto_roi=True, last_x_frac=None, prefer_luma=False)  # type: ignore[arg-type]
        full = [w for w in ocr.widths if w == 1920]
        self.assertEqual(len(full), 1)             # not 10
        self.assertEqual(len(ocr.widths), 11)      # the narrow band every time
        # In the menus each read is one quick OCR pass, alternating the preprocessing.
        self.assertTrue(all(ocr.quick))
        self.assertIn(True, ocr.luma)
        self.assertIn(False, ocr.luma)

    def test_whole_capture_every_frame_while_a_percent_was_just_seen(self) -> None:
        watcher = sr.ScreenPercentWatcher(get_settings=dict, on_reading=lambda _r: None)
        watcher._hit_at = time.monotonic()
        ocr = FakeOcr()
        img = Image.new("RGB", (1920, 108))
        for _ in range(5):
            watcher._scan_image(ocr, img, auto_roi=True, last_x_frac=0.5, prefer_luma=False)  # type: ignore[arg-type]
        self.assertEqual(len([w for w in ocr.widths if w == 1920]), 5)
        self.assertFalse(any(ocr.quick))           # playing: the full read every time


if __name__ == "__main__":
    unittest.main()
