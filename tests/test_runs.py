from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access)
from _helpers import make_app, some  # noqa: E402

import config  # noqa: E402
import run_tracker as rt  # noqa: E402
from run_stats import RunStats  # noqa: E402
from run_tracker import RunTracker  # noqa: E402
from test_rules import reading  # noqa: E402


def play(tracker, values, level="id:14", t=100.0, step=0.016, entered=False):
    events = []
    for v in values:
        events += tracker.update(level, v, t, entered_level=entered)
        t += step
    return events, t


class RunTrackerTests(unittest.TestCase):
    def test_a_death_ends_a_full_run(self) -> None:
        tr = rt.RunTracker()
        events, t = play(tr, [0.0 + i * 0.5 for i in range(100)])   # 0% to 49.5%
        self.assertTrue(tr.full_run)
        events, t = play(tr, [0.0, 0.0], t=t)                         # died, back to 0
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "run_end")
        self.assertAlmostEqual(events[0]["peak"], 49.5)
        self.assertTrue(events[0]["full"])
        self.assertTrue(tr.full_run)                                  # the new run is from 0

    def test_practice_respawn_and_start_positions_are_not_full_runs(self) -> None:
        tr = rt.RunTracker()
        _e, t = play(tr, [i * 0.5 for i in range(120)])              # practice from 0 to 59.5
        events, t = play(tr, [40.0, 40.1, 40.2], t=t)                 # died, back to a checkpoint at 40%
        self.assertEqual(events[0]["type"], "run_end")
        self.assertIs(tr.full_run, False)
        # A start position seen right after entering the level.
        tr = rt.RunTracker()
        play(tr, [35.0, 35.1], entered=True)
        self.assertIs(tr.full_run, False)

    def test_dying_at_1_percent_counts_when_it_was_opened_right_there(self) -> None:
        # (GD Quiet opened with the level paused at 1%, which shows whole numbers.)
        tr = rt.RunTracker()
        events, _t = play(tr, [1.0] * 5 + ([0.0] * 5 + [1.0] * 5) * 3 + [0.0, 0.0])
        self.assertEqual([(e["type"], e["peak"]) for e in events], [("run_end", 1.0)] * 4)
        self.assertEqual(play(rt.RunTracker(), [1.0, 1.0, 0.0, 1.0, 1.0])[0], [])               # (one misread frame isn't one)

    def test_joining_part_way_is_unknown_so_it_still_mutes(self) -> None:
        tr = rt.RunTracker()
        play(tr, [42.0, 42.1, 42.2])                                   # GD Quiet started mid-run
        self.assertIsNone(tr.full_run)

    def test_one_misread_frame_isnt_a_death_and_completion_is_reported(self) -> None:
        tr = rt.RunTracker()
        _e, t = play(tr, [i * 1.0 for i in range(50)])
        events, t = play(tr, [4.9, 50.0, 51.0], t=t)                  # one misread "4.9"
        self.assertEqual(events, [])
        events, _t = play(tr, [i * 1.0 for i in range(52, 101)], t=t)
        self.assertEqual([e["type"] for e in events], ["complete"])

    def test_new_level_or_a_long_gap_starts_fresh_without_a_death(self) -> None:
        tr = rt.RunTracker()
        _e, t = play(tr, [10.0, 11.0, 12.0])
        events, t = play(tr, [0.0, 0.1], level="id:99", t=t)
        self.assertEqual(events, [])
        events, _t = play(tr, [0.0, 0.1], level="id:99", t=t + 10)  # left and came back
        self.assertEqual(events, [])


class DeathStatsTests(unittest.TestCase):
    def test_records_deaths_and_suggests_a_mute_percent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stats = rt.DeathStats(Path(tmp) / "deaths.json")
            for pct in [10] * 5 + [30] * 10 + [47.5] * 12 + [60] * 3:
                stats.add("id:14", "Clubstep", pct)
            stats.add("id:14", "Clubstep", 100.0)        # completions aren't deaths
            s = some(stats.summary("id:14"))
            self.assertEqual(s["total"], 30)
            self.assertEqual(s["spots"][0], {"from": 46, "to": 48, "deaths": 12})
            self.assertEqual(s["suggested"], 48)          # 3 in 4 runs die before 48%
            stats.save()
            again = rt.DeathStats(Path(tmp) / "deaths.json")
            self.assertEqual(again.levels(), [{"key": "id:14", "name": "Clubstep", "deaths": 30}])
            again.reset("id:14")
            self.assertIsNone(again.summary("id:14"))

    def test_no_suggestion_until_enough_deaths(self) -> None:
        stats = rt.DeathStats(Path(tempfile.gettempdir()) / "unused-deaths.json")
        for pct in (5, 6, 7):
            stats.add("id:1", "A", pct)
        self.assertIsNone(some(stats.summary("id:1"))["suggested"])


class AutostartTests(unittest.TestCase):
    def test_adds_and_removes_the_startup_entry(self) -> None:
        import autostart

        store: dict[str, str] = {}

        class Key:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        fake = type("winreg", (), {
            "HKEY_CURRENT_USER": 1, "KEY_SET_VALUE": 2, "REG_SZ": 1,
            "OpenKey": staticmethod(lambda *a: Key()),
            "SetValueEx": staticmethod(lambda _k, name, _r, _t, value: store.__setitem__(name, value)),
            "DeleteValue": staticmethod(
                lambda _k, name: store.pop(name) if name in store else (_ for _ in ()).throw(FileNotFoundError())
            ),
            "QueryValueEx": staticmethod(lambda _k, name: (store[name], 1) if name in store else (_ for _ in ()).throw(OSError())),
        })
        with patch.dict(sys.modules, {"winreg": fake}):
            exe = Path(r"C:\Program Files\GD Quiet\GDQuiet.exe")
            self.assertTrue(autostart.set_autostart(True, exe))
            self.assertEqual(autostart.current_command(), f'"{exe}" --autostart')
            self.assertTrue(autostart.set_autostart(False, None))
            self.assertIsNone(autostart.current_command())
            self.assertTrue(autostart.set_autostart(False, None))   # already gone: fine

    def test_the_tests_never_use_the_real_startup_list(self) -> None:
        import autostart

        self.assertNotIn("CurrentVersion", autostart._key(autostart.RUN_KEY))
        self.assertNotIn("CurrentVersion", autostart._key(autostart.APPROVED_KEY))
        with patch.dict(os.environ, {autostart.TEST_KEY_ENV: ""}):
            self.assertEqual(autostart._key(autostart.RUN_KEY), autostart.RUN_KEY)   # (the app: the real one)

    def test_switched_off_in_windows_own_list(self) -> None:
        import autostart

        class Key:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        for data, off in ((b"\x03\x00\x00\x00", True), (b"\x02\x00\x00\x00", False), (b"\x07", True), (b"", False)):
            fake = type("winreg", (), {"HKEY_CURRENT_USER": 1, "OpenKey": staticmethod(lambda *a: Key()),
                                       "QueryValueEx": staticmethod(lambda _k, _n, d=data: (d, 3))})
            with patch.dict(sys.modules, {"winreg": fake}):
                self.assertEqual(autostart.disabled_in_windows(), off, data)


class AutostartSyncTests(unittest.TestCase):
    """The startup entry follows the setting: put back if it went missing (and said in the log),
    checked again while GD Quiet runs and at close."""

    def setUp(self) -> None:
        from _helpers import make_app
        import config

        cfg = dict(config.DEFAULT_CONFIG)
        cfg["start_with_windows"] = True
        self.web_ui, self.app, done = make_app(cfg)
        self.addCleanup(done)
        self.exe = Path(r"C:\GD Quiet\GDQuiet.exe")
        self.entry: dict[str, str] = {}
        for name, fn in (("current_command", lambda: self.entry.get("cmd")),
                         ("set_autostart", self.fake_set),
                         ("disabled_in_windows", lambda: self.entry.get("off") == "1")):
            p = patch.object(self.web_ui.autostart, name, side_effect=fn)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(self.web_ui, "startup_executable_path", return_value=self.exe)
        p.start()
        self.addCleanup(p.stop)

    def fake_set(self, enabled, exe):
        if enabled:
            self.entry["cmd"] = self.web_ui.autostart.command_for(exe)
        else:
            self.entry.pop("cmd", None)
        return True

    def test_a_missing_entry_is_put_back_and_logged(self) -> None:
        with self.assertLogs("gdquiet", "INFO") as logs:
            self.app._sync_autostart("checked while running")
        self.assertEqual(self.entry["cmd"], f'"{self.exe}" --autostart')
        self.assertIn("was missing, added it again (checked while running)", "\n".join(logs.output))
        self.assertEqual(self.app._autostart_note, "")

    def test_setting_off_removes_it(self) -> None:
        self.entry["cmd"] = "x"
        self.app.cfg["start_with_windows"] = False
        self.app._sync_autostart()
        self.assertNotIn("cmd", self.entry)

    def test_windows_refusing_or_skipping_it_is_said_on_the_page(self) -> None:
        self.web_ui.autostart.set_autostart.side_effect = lambda *a: False
        with self.assertLogs("gdquiet", "WARNING"):
            self.app._sync_autostart()
        self.assertIn("didn't allow", self.app.get_state(False, True)["autostart_note"])
        self.web_ui.autostart.set_autostart.side_effect = self.fake_set
        self.entry["off"] = "1"                      # switched off in Task Manager > Startup apps
        self.app._sync_autostart()
        self.assertIn("Task Manager", self.app.get_state(False, True)["autostart_note"])

    def test_checked_again_while_running(self) -> None:
        calls = []
        self.app.AUTOSTART_CHECK_S = 0
        self.app._closing = False

        def once(when=""):
            calls.append(when)
            self.app._closing = True
        with patch.object(self.app, "_sync_autostart", side_effect=once):
            self.app._autostart_loop()
        self.assertEqual(calls, ["checked while running"])
        self.app._closing = False

    def test_and_at_close_in_the_installed_app(self) -> None:
        with patch.object(self.web_ui, "is_packaged_executable", return_value=True), \
                patch.object(self.app, "_sync_autostart") as sync:
            self.app._cleanup_sync()
        sync.assert_called_once_with("at close")


class RunTests(unittest.TestCase):
    def test_5_a_completed_run_is_one_attempt_not_a_death(self) -> None:
        web_ui, app, done = make_app()
        try:
            saved = []
            app._heart_on = lambda: True                              # type: ignore[method-assign]
            app.heart.bpm, app.heart.measured_at = 120, time.time()
            app.heart_store.add_attempt = lambda *a, **k: saved.append(a)  # type: ignore[method-assign]
            tracker = RunTracker()
            t = 1000.0
            for pct in [0.0, 30.0, 70.0, 100.0, 100.0, 100.0, 0.0, 0.0]:   # beat it, then restart
                t += 0.5
                for event in tracker.update("id:9", pct, t):
                    app._heart_attempt(event)
            self.assertEqual(len(saved), 1)
            self.assertTrue(saved[0][7])             # completed
            self.assertEqual(saved[0][4], 0.0)       # where it started is known now
        finally:
            done()

    def test_10_a_first_best_keeps_gd_quiets_recording(self) -> None:
        web_ui, app, done = make_app()
        try:
            kept = []
            app.obs_clipper.note_run_worth_keeping = lambda: kept.append(1)   # type: ignore[method-assign]
            app._run_best_before = 0.0
            app._on_run_end({"level": "id:5", "peak": 42.0, "full": True, "completed": False, "started_at": 1.0})
            self.assertEqual(kept, [1])
        finally:
            done()


class DeathStatsSaveTests(unittest.TestCase):
    def test_1_a_failed_save_is_tried_again_not_lost(self) -> None:
        folder = Path(tempfile.mkdtemp())
        stats = rt.DeathStats(folder / "deaths.json")
        stats.add("id:14", "Clubstep", 40.0)
        stats._path = folder / "missing-folder" / "deaths.json"   # can't be written
        stats.save()
        self.assertTrue(stats._dirty)                  # still needs saving
        stats._path = folder / "deaths.json"
        stats.save()
        data = json.loads((folder / "deaths.json").read_text(encoding="utf-8"))
        self.assertEqual(sum(data["levels"]["id:14"]["bins"]), 1)

    def test_1_saving_while_deaths_are_added_never_breaks(self) -> None:
        import threading

        stats = rt.DeathStats(Path(tempfile.mkdtemp()) / "deaths.json")
        stop = threading.Event()

        def add_lots() -> None:
            i = 0
            while not stop.is_set():
                stats.add(f"id:{i % 60}", "x", float(i % 99))
                i += 1

        worker = threading.Thread(target=add_lots)
        worker.start()
        try:
            for _ in range(80):
                stats.save()                           # used to raise "dictionary changed size"
        finally:
            stop.set()
            worker.join()
        stats.save()
        self.assertFalse(stats._dirty)


class RunTrackerGapTests(unittest.TestCase):
    def test_6_the_same_run_carries_on_after_the_percent_goes_unreadable(self) -> None:
        tr = rt.RunTracker()
        t = 100.0
        for i in range(60):                              # 0% to 29.5%
            tr.update("id:14", i * 0.5, t)
            t += 0.05
        started_at, start = tr.started_at, tr.start
        tr.update("id:14", 34.0, t + 8.0)               # 8 s without a % (alt-tab), then further on
        self.assertEqual(tr.started_at, started_at)     # still the same attempt
        self.assertEqual(tr.start, start)
        self.assertTrue(tr.full_run)

    def test_6_a_lower_percent_after_a_gap_is_still_a_new_run(self) -> None:
        tr = rt.RunTracker()
        t = 100.0
        for i in range(60):
            tr.update("id:14", i * 0.5, t)
            t += 0.05
        tr.update("id:14", 10.0, t + 8.0)               # died during the gap: can't know where it started
        self.assertIsNone(tr.full_run)
        self.assertEqual(tr.started_at, t + 8.0)

    def test_6_a_very_long_gap_starts_fresh(self) -> None:
        tr = rt.RunTracker()
        tr.update("id:14", 0.0, 100.0)
        tr.update("id:14", 5.0, 101.0)
        tr.update("id:14", 6.0, 101.0 + rt.CONTINUE_MAX_S + 5)
        self.assertEqual(tr.started_at, 101.0 + rt.CONTINUE_MAX_S + 5)


class RunStatsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.day = ["2026-12-10"]
        self.stats = RunStats(Path(self.dir.name) / "runs.json", today=lambda: self.day[0])

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_best_runs_drop_the_ones_an_earlier_start_beats(self) -> None:
        for start, end in ((0, 67), (32, 100), (40, 90), (55, 100), (0, 12), (70, 85)):
            self.stats.add("k", "Bloodbath", start, end, completed=end == 100)
        s = some(self.stats.summary("k"))
        self.assertEqual([(r["from"], r["to"]) for r in s["best_runs"]], [(0, 67), (32, 100)])
        self.assertEqual(s["to_end"], [{"from": 32, "count": 1}, {"from": 55, "count": 1}])
        self.assertEqual(s["best_from_0"], 67)
        self.assertEqual(s["completions"], 2)
        self.assertEqual(self.stats.completions("k"), 2)

    def test_how_often_each_part_is_passed(self) -> None:
        for _ in range(6):
            self.stats.add("k", "L", 0, 47)          # die at 47: get past 0-45, not 45-50
        for _ in range(2):
            self.stats.add("k", "L", 0, 60)
        s = some(self.stats.summary("k"))
        part = next(p for p in s["sections"] if p["from"] == 45)
        self.assertEqual((part["tries"], part["passed"]), (8, 2))
        self.assertEqual(part["rate"], 0.25)
        self.assertEqual(s["hardest"]["from"], 45)
        early = s["sections"][0]
        self.assertEqual((early["tries"], early["rate"]), (8, 1.0))
        self.assertIsNone(s["sections"][-1]["rate"])      # nobody got there: no rate

    def test_start_positions_only_count_from_their_part_on(self) -> None:
        for _ in range(3):
            self.stats.add("k", "L", 42.0, 52.0)          # starts inside 40-45: not a try at 40-45
        s = some(self.stats.summary("k"))
        self.assertEqual(s["sections"][8]["tries"], 0)    # 40-45
        self.assertEqual(s["sections"][9]["tries"], 3)    # 45-50
        self.assertEqual(s["from_start"], 0)

    def test_days_keep_the_best_from_zero_and_the_runs(self) -> None:
        self.stats.add("k", "L", 0, 30)
        self.stats.add("k", "L", 50, 100, completed=True)
        self.day[0] = "2026-12-11"
        self.stats.add("k", "L", 0, 44)
        days = some(self.stats.summary("k"))["days"]
        self.assertEqual(days, [{"day": "2026-12-10", "best": 30, "runs": 2, "completions": 1},
                                {"day": "2026-12-11", "best": 44, "runs": 1, "completions": 0}])

    def test_saved_and_loaded_and_a_damaged_file_is_survived(self) -> None:
        self.stats.add("k", "L", 0, 30)
        self.stats.save()
        again = RunStats(Path(self.dir.name) / "runs.json")
        self.assertEqual(some(again.summary("k"))["runs"], 1)
        path = Path(self.dir.name) / "runs.json"
        path.write_text('{"levels": {"k": {"runs": [["x", 3], [5, 2], [1, 9]], "ends": {"a": 1, "40": -2}, '
                        '"top": {"0": "nan"}, "days": {"bad": 1}}, "j": 7}}', encoding="utf-8")
        loaded = RunStats(path)
        s = some(loaded.summary("k"))
        self.assertEqual(s["runs"], 1)             # only [1, 9] was a real run
        self.assertEqual(s["to_end"], [])
        path.write_text("not json", encoding="utf-8")
        self.assertEqual(RunStats(path).levels(), [])

    def test_a_line_for_chat(self) -> None:
        self.assertIn("no runs", self.stats.text("k", "Bloodbath"))
        self.stats.add("k", "L", 0, 67)
        self.stats.add("k", "L", 32, 100, completed=True)
        self.assertEqual(self.stats.text("k", "Bloodbath"),
                         "Bloodbath: best 67% from 0; runs 32-100; to the end 32-100 x1")


class AppRunsTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_profiles={
            "id:9": {"name": "Runs Test", "level_id": "9", "enabled": True, "mute_at_percent": 90.0,
                     "best_percent": 10.0}})
        _web_ui, self.app, self.done = make_app(cfg)
        self.app._active_level_key, self.app._active_level_name = "id:9", "Runs Test (9)"
        self.app.run_stats.reset("id:9")

    def tearDown(self) -> None:
        self.done()

    def play(self, values: list[float]) -> None:
        for p in values:
            self.app._on_screen_reading(reading(p))

    def test_playing_records_runs_from_zero_and_from_a_start_position(self) -> None:
        self.play([i * 0.5 for i in range(41)])    # 0-20%
        self.play([0.0, 0.0])                      # died at 20
        self.play([0.5, 1.0, 1.5])
        out = self.app.get_deaths("id:9")
        self.assertEqual(out["runs"]["runs"], 1)
        self.assertEqual(out["runs"]["best_runs"], [{"from": 0, "to": 20.0}])
        self.assertIn("id:9", [lv["key"] for lv in out["levels"]])
        json.dumps(out, allow_nan=False)
        self.assertIsNone(self.app.reset_runs("id:9")["runs"])


if __name__ == "__main__":
    unittest.main()
