from __future__ import annotations

import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access)

import perf_monitor  # noqa: E402
import perf_monitor as pm  # noqa: E402


def director(frames: int, timer: int, frame_time: float) -> bytes:
    """A director like GD 2.208's: frame time float at 0xA0, a timer-like
    counter at 0xD8 (rises 4x faster) and the total frames at 0xFC."""
    raw = bytearray(0x400)
    struct.pack_into("<f", raw, 0xA0, frame_time)
    struct.pack_into("<I", raw, 0xD8, timer)
    struct.pack_into("<I", raw, 0xFC, frames)
    return bytes(raw)


class FrameCounterTests(unittest.TestCase):
    def test_picks_the_counter_that_matches_the_frame_time(self) -> None:
        # Live GD 2.208 at its 240 FPS cap: frames +120 per 0.5 s, the other counter +480.
        samples = [(i * 0.5, director(3934887 + 120 * i, 1182512344 + 480 * i, 1 / 240)) for i in range(4)]
        self.assertEqual(pm.pick_frame_counter(samples), 0xFC)

    def test_nothing_rising_means_no_counter(self) -> None:
        samples = [(i * 0.5, director(100, 200, 1 / 240)) for i in range(4)]
        self.assertIsNone(pm.pick_frame_counter(samples))
        self.assertIsNone(pm.pick_frame_counter(samples[:2]))


class ReadableReadTests(unittest.TestCase):
    """8.2.7: the director near the end of a block of the game's memory, with nothing
    readable after it (the Processing tab said "Waiting for Geometry Dash...")."""

    def counter(self, readable_end: int):
        fc = pm.FrameCounter.__new__(pm.FrameCounter)

        class Reader:
            def _read(self, address, size):
                if address + size > readable_end:
                    return None   # ReadProcessMemory fails for the whole read
                return bytes((address + i) & 0xFF for i in range(size))

        fc.reader = Reader()
        return fc

    def test_reads_up_to_where_memory_stops(self) -> None:
        start = 0x10000DF0
        raw = self.counter(0x10001000)._read_readable(start, 0x400)
        self.assertEqual(len(raw), 0x210)
        self.assertEqual(raw[0], 0xF0)

    def test_everything_readable_is_one_read(self) -> None:
        self.assertEqual(len(self.counter(0x20000000)._read_readable(0x10000DF0, 0x400)), 0x400)

    def test_nothing_readable(self) -> None:
        self.assertIsNone(self.counter(0x10000000)._read_readable(0x10000DF0, 0x400))

    def test_spans_several_readable_pages(self) -> None:
        self.assertEqual(len(self.counter(0x10002000)._read_readable(0x10000F00, 0x2000)), 0x1100)


class StatsTests(unittest.TestCase):
    def feed(self, stats, fps_values, level="id:14", name="Clubstep", in_level=True, counted=True, start=1000.0):
        t = start
        for fps in fps_values:
            stats.add(t, fps, 0.25, level, name, in_level, counted)
            t += 0.25
        return t

    def test_lag_is_time_well_below_the_usual_fps(self) -> None:
        stats = pm.PerformanceStats()
        t = self.feed(stats, [240.0] * 40)                  # learns that the game runs at 240
        self.assertEqual(stats.target_fps(), 240.0)
        t = self.feed(stats, [120.0, 110.0, 240.0, 240.0, 150.0], start=t)   # two lag spikes
        row = pm.PerformanceStats.summary(stats.levels["id:14"])
        self.assertEqual(row["spikes"], 2)
        self.assertAlmostEqual(row["lag_pct"], 100 * 0.75 / 11.25, places=2)  # 3 of 45 readings
        self.assertEqual(row["low_fps"], 110.0)
        self.assertEqual(stats.levels["id:14"]["name"], "Clubstep")

    def test_menus_and_background_time_dont_count_toward_levels(self) -> None:
        stats = pm.PerformanceStats()
        self.feed(stats, [240.0] * 40)
        before = dict(stats.levels["id:14"])
        self.feed(stats, [30.0] * 10, in_level=False)          # in the menus
        self.feed(stats, [30.0] * 10, counted=False)           # GD wasn't the active window
        self.assertEqual(stats.levels["id:14"]["seconds"], before["seconds"])
        self.assertEqual(stats.current_fps, 30.0)              # still shown live

    def test_snapshot_ranks_levels_by_lag_and_skips_short_ones(self) -> None:
        stats = pm.PerformanceStats()
        t = self.feed(stats, [240.0] * 60, level="id:1", name="Smooth")
        t = self.feed(stats, [240.0] * 40 + [100.0] * 20, level="id:2", name="Laggy", start=t)
        self.feed(stats, [100.0] * 8, level="id:3", name="Too short", start=t)   # 2 s
        snap = stats.snapshot(now=t + 5)
        self.assertEqual([r["name"] for r in snap["levels"]], ["Laggy", "Smooth"])
        self.assertGreater(snap["levels"][0]["lag_pct"], 30)
        self.assertTrue(all(h[0] <= 0 for h in snap["history"]))

    def test_history_keeps_the_last_three_minutes(self) -> None:
        stats = pm.PerformanceStats()
        self.feed(stats, [240.0] * 1000)                        # 250 s
        self.assertLessEqual(stats.history[-1][0] - stats.history[0][0], pm.PerformanceStats.HISTORY_S)


class MonitorTests(unittest.TestCase):
    def test_saves_and_loads_level_stats_on_this_pc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "performance.json"
            mon = pm.PerformanceMonitor(path, lambda: {})
            for i in range(30):
                mon.stats.add(1000 + i * 0.25, 240.0, 0.25, "id:14", "Clubstep", True, True)
            mon.save()
            again = pm.PerformanceMonitor(path, lambda: {})
            self.assertIn("id:14", again.stats.levels)
            again.reset()
            self.assertEqual(pm.PerformanceMonitor(path, lambda: {}).stats.levels, {})

    def test_off_until_memory_reading_is_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mon = pm.PerformanceMonitor(Path(tmp) / "p.json", lambda: {"enabled": False})
            with patch.object(pm, "FrameCounter") as counter:
                self.assertIsNone(mon._sample_once(None))
            counter.assert_not_called()
            self.assertEqual(mon.snapshot()["status"], "off")

    def test_ping_measures_a_connection_and_handles_no_reply(self) -> None:
        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with patch.object(pm.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("1.2.3.4", 443))]), \
                patch.object(pm.socket, "create_connection", return_value=Conn()):
            self.assertIsInstance(pm.measure_ping(), float)
        with patch.object(pm.socket, "getaddrinfo", side_effect=OSError("offline")):
            self.assertIsNone(pm.measure_ping())


class StuckWatchTests(unittest.TestCase):
    def setUp(self) -> None:
        from diagnostics import StuckWatch

        self.t = [0.0]
        self.watch = StuckWatch("Part", after_s=30.0, clock=lambda: self.t[0])

    def test_written_once_after_30_s_with_why_and_again_when_working(self) -> None:
        with self.assertLogs("gdquiet", level="INFO") as logs:
            self.watch.update(True, "Looking for the frame counter...")
            self.t[0] = 29
            self.watch.update(True, "Looking for the frame counter...")
            self.assertFalse(self.watch.stuck)
            self.t[0] = 31
            self.watch.update(True, "Looking for the frame counter...")
            self.t[0] = 60
            self.watch.update(True, "Looking for the frame counter...")   # (not again)
            self.watch.update(True, "Couldn't read it.")                  # a new reason: once more
            self.watch.update(False)
        text = "\n".join(logs.output)
        self.assertEqual(text.count("still waiting"), 2)
        self.assertIn("Looking for the frame counter...", text)
        self.assertIn("working again", text)

    def test_no_reason_says_so(self) -> None:
        with self.assertLogs("gdquiet", level="WARNING") as logs:
            self.watch.update(True, "")
            self.t[0] = 40
            self.watch.update(True, "")
        self.assertIn("no reason given", logs.output[0])

    def test_processing_waits_always_say_why(self) -> None:
        import perf_monitor as pm

        fc = pm.FrameCounter.__new__(pm.FrameCounter)

        class Reader:
            message = ""
            _pid = 5

            def _ensure_process(self):
                return True

            def _qword(self, _a):
                return 1   # not the director's vtable any more

        fc.reader = Reader()
        fc._director, fc._vtable, fc._offset, fc.message = 100, 2, 0, ""
        self.assertIsNone(fc.frames())
        self.assertIn("looking for its frame counter again", fc.message)


class PerformanceSaveTests(unittest.TestCase):
    def test_11_a_failed_save_is_tried_again(self) -> None:
        import tempfile

        import perf_monitor

        folder = Path(tempfile.mkdtemp())
        monitor = perf_monitor.PerformanceMonitor(folder / "missing" / "performance.json", lambda: {})
        monitor.stats.add(1.0, 60.0, 0.25, "id:14", "Clubstep", in_level=True)
        monitor.save()
        self.assertTrue(monitor.stats.changed)        # couldn't be written: still to save
        monitor._path = folder / "performance.json"
        monitor.save()
        self.assertFalse(monitor.stats.changed)
        self.assertIn("id:14", (folder / "performance.json").read_text(encoding="utf-8"))


class FpsHistoryTests(unittest.TestCase):
    def test_history_uses_a_clock_that_cant_jump(self) -> None:
        mon = perf_monitor.PerformanceMonitor(Path(tempfile.mkdtemp()) / "performance.json", lambda: {})
        mon.stats.add(time.monotonic() - 10.0, 240.0, 0.25)
        with patch.object(perf_monitor.time, "time", return_value=time.time() - 3600.0):   # clock set back an hour
            snap = mon.snapshot()
        age = snap["history"][0][0]
        self.assertTrue(-11.0 < age < -9.0, age)


if __name__ == "__main__":
    unittest.main()
