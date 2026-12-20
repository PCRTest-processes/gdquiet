""""Share lag stats": what the summary holds, and the numbers in it."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app, some  # noqa: E402

import config  # noqa: E402
import perf_monitor  # noqa: E402


class LagStatsTests(unittest.TestCase):
    def test_summary_is_numbers_only(self) -> None:
        from types import SimpleNamespace

        _web_ui, app, done = make_app()
        try:
            start = time.monotonic()
            app._stats_reset(start - 120)            # two minutes of readings
            for i in range(200):
                app._stats_note(SimpleNamespace(scan_ms=10.0 + i % 50, is_playing=i % 2 == 0))  # type: ignore[arg-type]
            s = app._stats_summary(start)
            assert s is not None
            self.assertEqual(set(s), {"app_version", "windows", "cpu_cores", "mode", "minutes", "in_level", "cpu_pct",
                                      "scan_ms_avg", "scan_ms_p95", "reads_per_s", "fps_avg", "fps_low"})
            self.assertAlmostEqual(s["in_level"], 0.5)
            self.assertAlmostEqual(s["minutes"], 2.0, places=1)
            self.assertGreater(s["scan_ms_p95"], s["scan_ms_avg"])
            self.assertIsNone(app._stats_summary(time.monotonic()))   # the window restarted
        finally:
            done()

    def test_install_id_is_random_and_kept(self) -> None:
        _web_ui, app, done = make_app()
        try:
            first = app._stats_install_id()
            self.assertRegex(first, r"^[0-9a-f]{32}$")
            self.assertEqual(app._stats_install_id(), first)
        finally:
            done()

    def test_off_by_default(self) -> None:
        self.assertFalse(config.DEFAULT_CONFIG["share_lag_stats"])


class LagStatsFpsTests(unittest.TestCase):
    def test_6_fps_only_while_the_game_is_active(self) -> None:
        stats = perf_monitor.PerformanceStats()
        t = 0.0
        for _ in range(40):
            t += 0.25
            stats.add(t, 240.0, 0.25, "id:1", "L", in_level=True, counted=True)
        for _ in range(40):
            t += 0.25
            stats.add(t, 20.0, 0.25, "id:1", "L", in_level=True, counted=False)   # alt-tabbed: Windows slows it
        avg, low = stats.take_window()
        self.assertEqual((avg, low), (240.0, 240.0))
        self.assertEqual(stats.take_window(), (None, None))     # each summary starts over


class LagStatsPercentileTests(unittest.TestCase):
    def test_5_p95_by_nearest_rank(self) -> None:
        web_ui, app, done = make_app()
        try:
            now = time.monotonic()
            with app._stats_lock:
                app._stats_started = now - 120
                app._stats_scan_ms = [float(v) for v in range(1, 11)]   # 1..10 ms
                app._stats_reads = 10
            summary = app._stats_summary(now)
            self.assertEqual(some(summary)["scan_ms_p95"], 10.0)   # was 9.0 (and the lowest of two samples)
        finally:
            done()


if __name__ == "__main__":
    unittest.main()
