"""8.3.3: Go back to stable (Beta updates), a reason for every wait and a log line when
stuck, one shared search for Geometry Dash (less CPU with it closed), Recent
notifications, and Try it on each rule in the list."""

from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402
import memory_reader  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402

UI = ROOT / "app" / "ui"


class SharedGameSearchTests(unittest.TestCase):
    def setUp(self) -> None:
        memory_reader.forget_game_pid()
        self.addCleanup(memory_reader.forget_game_pid)

    class Proc:
        def __init__(self, name, pid):
            self.info, self.pid = {"name": name}, pid

    def test_one_search_is_shared_for_a_moment(self) -> None:
        calls = []

        def procs(_attrs):
            calls.append(1)
            return iter([self.Proc("explorer.exe", 1), self.Proc("GeometryDash.exe", 42)])

        with patch.object(memory_reader.psutil, "process_iter", side_effect=procs):
            for _ in range(50):   # the watcher's readers, many times a second
                self.assertEqual(memory_reader.find_game_pid("geometrydash.exe"), 42)
        self.assertEqual(len(calls), 1)

    def test_closed_is_shared_too_and_noticed_when_it_opens(self) -> None:
        running = []
        with patch.object(memory_reader.psutil, "process_iter",
                          side_effect=lambda _a: iter([self.Proc(n, 7) for n in running])), \
                patch.object(memory_reader, "PID_CACHE_S", 0.05):
            self.assertIsNone(memory_reader.find_game_pid("GeometryDash.exe"))
            running.append("GeometryDash.exe")
            self.assertIsNone(memory_reader.find_game_pid("GeometryDash.exe"))   # (within the moment)
            time.sleep(0.25)   # (well past it: Windows' clock ticks every ~16 ms)
            self.assertEqual(memory_reader.find_game_pid("GeometryDash.exe"), 7)

    def test_a_reader_with_the_game_closed_doesnt_search_every_pass(self) -> None:
        calls = []
        with patch.object(memory_reader.psutil, "process_iter", side_effect=lambda _a: calls.append(1) or iter([])):
            reader = memory_reader.GameLevelReader("geometrydash.exe")
            for _ in range(30):
                self.assertFalse(reader._ensure_process())
        self.assertEqual(len(calls), 1)
        self.assertEqual(reader.message, "Geometry Dash isn't running.")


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


class BackToStableTests(unittest.TestCase):
    def setUp(self) -> None:
        self.w, self.app, self.done = make_app(dict(config.DEFAULT_CONFIG, beta_updates=True))
        self.addCleanup(self.done)

    def test_on_a_pack_it_restarts_with_beta_updates_off(self) -> None:
        import app_betas
        import beta_overlay

        with patch.dict(beta_overlay.state, {"active": True}), \
                patch.object(app_betas, "launcher_path", return_value=Path("GDQuiet.exe")), \
                patch.object(app_betas, "restart_through_launcher") as restart, \
                patch.object(self.app, "_exit_for_update"):
            self.app.beta_back_to_stable()
        self.assertFalse(self.app.cfg["beta_updates"])
        restart.assert_called_once()
        self.assertEqual(restart.call_args.kwargs.get("target_tag", ""), "")

    def test_on_a_whole_beta_it_installs_stable(self) -> None:
        import beta_overlay

        self.app._is_beta_build = True
        with patch.dict(beta_overlay.state, {"active": False}), \
                patch.object(self.app, "downgrade_to_stable", return_value={}) as down:
            self.app.beta_back_to_stable()
        down.assert_called_once()
        self.assertFalse(self.app.cfg["beta_updates"])

    def test_on_stable_it_just_turns_betas_off(self) -> None:
        import beta_overlay

        self.app._is_beta_build = False
        with patch.dict(beta_overlay.state, {"active": False}):
            self.app.beta_back_to_stable()
        self.assertFalse(self.app.cfg["beta_updates"])
        self.assertEqual(self.app._footer_message, "Beta updates are off.")


class RuleTryInListTests(unittest.TestCase):
    def test_each_rule_has_try_it(self) -> None:
        js = (UI / "app-rules.js").read_text(encoding="utf-8")
        self.assertIn('rlSmallBtn("Try it"', js)
        self.assertIn("function rlTryShow(box, res)", js)

    def test_a_saved_rule_can_be_tried_as_it_is(self) -> None:
        w, app, done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(done)
        saved = app.save_rule({"name": "Hi", "when": {"event": "died"}, "if": [], "do": [{"do": "alert", "text": "x"}]})
        rule = saved["rules"][0]   # (as the list has it: with its summary and code)
        res = app.test_rule(rule)
        self.assertNotIn("error", res)
        self.assertEqual(res["branch"], "do")


if __name__ == "__main__":
    unittest.main()
