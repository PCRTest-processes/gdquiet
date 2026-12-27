from __future__ import annotations

import ctypes
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access)

import perf_monitor  # noqa: E402
import run_tracker  # noqa: E402
import single_instance  # noqa: E402


class FakeKernel32:
    def __init__(self, exists: bool, wait_result: int = 0x102) -> None:
        self.exists, self.wait_result = exists, wait_result
        self.closed = False
        self.CreateMutexW = lambda *_a: 42
        self.GetLastError = lambda: single_instance.ERROR_ALREADY_EXISTS if self.exists else 0
        self.WaitForSingleObject = lambda _h, _ms: self.wait_result

    def CloseHandle(self, _h):
        self.closed = True


class FakeUser32:
    def __init__(self, hwnd: int, minimized: bool = False, always_on_top: bool = False) -> None:
        self.hwnd, self.calls = hwnd, []
        self.FindWindowW = lambda _c, _t: self.hwnd
        self.IsIconic = lambda _h: minimized
        self.GetWindowLongW = lambda _h, _i: 0x8 if always_on_top else 0

    def ShowWindow(self, hwnd, cmd):
        self.calls.append(("show", cmd))

    def SetWindowPos(self, hwnd, after, x, y, w, h, flags):
        assert flags == 0x13   # (never moved, resized, or made active by this)
        self.calls.append(("place", ctypes.c_ssize_t(after.value).value))

    def SetForegroundWindow(self, hwnd):
        self.calls.append(("front", hwnd))

    def MessageBoxW(self, *_a):
        self.calls.append(("message",))


class SingleInstanceTests(unittest.TestCase):
    def test_first_copy_runs(self) -> None:
        self.assertTrue(single_instance.claim(FakeKernel32(exists=False)))

    def test_second_copy_exits_while_the_first_runs(self) -> None:
        k32 = FakeKernel32(exists=True)
        self.assertFalse(single_instance.claim(k32))
        self.assertTrue(k32.closed)

    def test_a_copy_that_is_closing_lets_the_new_one_start(self) -> None:
        self.assertTrue(single_instance.claim(FakeKernel32(exists=True, wait_result=0)))
        self.assertTrue(single_instance.claim(FakeKernel32(exists=True, wait_result=0x80)))

    def test_running_copy_is_brought_forward_or_explained(self) -> None:
        u32 = FakeUser32(hwnd=7)
        single_instance.show_running_copy(u32)
        # Above the others even if Windows keeps it from being the active one, then let go of.
        self.assertEqual(u32.calls, [("show", 5), ("place", -1), ("place", -2), ("front", 7)])
        u32 = FakeUser32(hwnd=7, minimized=True)
        single_instance.show_running_copy(u32)
        self.assertEqual(u32.calls[:2], [("show", 5), ("show", 9)])
        u32 = FakeUser32(hwnd=7, always_on_top=True)
        single_instance.show_running_copy(u32)
        self.assertNotIn(("place", -2), u32.calls)
        u32 = FakeUser32(hwnd=0)
        single_instance.show_running_copy(u32)
        self.assertEqual(u32.calls, [("message",)])

    def test_one_thats_still_loading_is_waited_for(self) -> None:
        """(A double-click on the pin: the second copy showed the first one's window half loaded.)"""
        looks: list = []

        def loading() -> FakeUser32:
            u32 = FakeUser32(hwnd=7)

            def find(_kind, title):   # no window titled that yet, and then there is
                looks.append(title)
                return 7 if title == "GD Quiet" and looks.count("GD Quiet") > 4 else 0

            u32.FindWindowW = find
            return u32

        u32 = loading()
        with patch.object(single_instance, "is_running", return_value=True):
            single_instance.show_running_copy(u32)
        self.assertEqual(u32.calls, [("show", 5), ("place", -1), ("place", -2), ("front", 7)])
        self.assertEqual(set(looks), {"GD Quiet"})   # never the one that says it's starting

        # It closed while it was loading, or never gets there: not waited for forever.
        looks.clear()
        u32 = loading()
        with patch.object(single_instance, "is_running", side_effect=[True, False]):
            single_instance.show_running_copy(u32)
        self.assertEqual((u32.calls, looks.count("GD Quiet")), ([("message",)], 3))
        with patch.object(single_instance, "is_running", return_value=True), patch.object(single_instance, "WAIT_FOR_LOADING_S", 0.0):
            looks.clear()
            u32 = loading()
            single_instance.show_running_copy(u32)
        self.assertEqual(u32.calls, [("message",)])

    def test_a_running_copy_is_found_by_its_mutex(self) -> None:
        name = f"Local\\gdq-test-single-{id(self)}"
        with patch.object(single_instance, "MUTEX_NAME", name), patch.object(single_instance, "_held", None):
            self.assertFalse(single_instance.is_running())
            self.assertTrue(single_instance.claim())
            self.assertTrue(single_instance.is_running())
            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(single_instance._held))
            self.assertFalse(single_instance.is_running())


class DamagedFilesTests(unittest.TestCase):
    def test_damaged_deaths_file_doesnt_stop_startup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deaths.json"
            good = [0] * 100
            good[40] = 3
            path.write_text(json.dumps({"levels": {"id:1": {"name": "A", "bins": ["x"] * 100},
                                                   "id:2": {"name": "B", "bins": good}}}))
            stats = run_tracker.DeathStats(path)
            self.assertEqual([r["key"] for r in stats.levels()], ["id:2"])

    def test_damaged_performance_file_doesnt_break_sampling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "performance.json"
            path.write_text(json.dumps({"levels": {"id:1": {"name": "A", "seconds": 5},
                                                   "id:2": {"name": "B", "fps_time": "bad"}, "id:3": []}}))
            monitor = perf_monitor.PerformanceMonitor(path, lambda: {})
            levels = monitor._load()
            self.assertEqual(sorted(levels), ["id:1"])
            stats = perf_monitor.PerformanceStats(levels)
            stats.add(1.0, 240.0, 0.25, "id:1", "A", in_level=True)   # no KeyError
            self.assertAlmostEqual(stats.levels["id:1"]["seconds"], 5.25)


if __name__ == "__main__":
    unittest.main()
