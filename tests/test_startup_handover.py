"""8.2.1: before opening its window, GD Quiet waits for the last GD Quiet's page engine
(after an update or a quick restart) to let go of its page data folder: a window opened
meanwhile stayed white and "Not responding" until it did."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import config  # noqa: E402
import web_ui  # noqa: E402
import window_audio  # noqa: E402
from unittest.mock import MagicMock, patch  # noqa: E402
from test_app import reading  # noqa: E402

STORAGE = r"C:\Users\Someone\AppData\Roaming\GDQuiet\webview"


def engine(folder: str = STORAGE) -> SimpleNamespace:
    return SimpleNamespace(info={"name": "msedgewebview2.exe",
                                 "cmdline": ["msedgewebview2.exe", "--type=renderer", f"--user-data-dir={folder}\\EBWebView"]})


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


class HandoverTests(unittest.TestCase):
    def test_opens_straight_away_when_nothing_holds_the_folder(self) -> None:
        clock = Clock()
        others = [SimpleNamespace(info={"name": "msedgewebview2.exe", "cmdline": ["--user-data-dir=C:\\Other\\App"]}),
                  SimpleNamespace(info={"name": "chrome.exe", "cmdline": [STORAGE]})]
        waited = web_ui.wait_for_old_webview(STORAGE, processes=lambda: others, sleep=clock.sleep, clock=clock)
        self.assertEqual(waited, 0.0)

    def test_waits_for_the_last_page_engine_to_close(self) -> None:
        clock = Clock()
        # The old engine is still there for 1.5 s.
        procs = lambda: [engine()] if clock.t < 1.5 else []  # noqa: E731
        waited = web_ui.wait_for_old_webview(STORAGE, processes=procs, sleep=clock.sleep, clock=clock)
        self.assertGreaterEqual(waited, 1.5)
        self.assertLess(waited, 2.0)

    def test_never_holds_the_window_back_for_long(self) -> None:
        clock = Clock()
        waited = web_ui.wait_for_old_webview(STORAGE, timeout_s=10.0, processes=lambda: [engine()],
                                             sleep=clock.sleep, clock=clock)
        self.assertGreaterEqual(waited, 10.0)
        self.assertLess(waited, 10.5)

    def test_matches_the_folder_whatever_its_case(self) -> None:
        clock = Clock()
        procs = lambda: [engine(STORAGE.upper())] if clock.t < 1.0 else []  # noqa: E731
        self.assertGreaterEqual(web_ui.wait_for_old_webview(STORAGE, processes=procs, sleep=clock.sleep, clock=clock), 1.0)

    def test_a_failure_to_list_processes_doesnt_block(self) -> None:
        def broken():
            raise PermissionError("no")
        self.assertEqual(web_ui.wait_for_old_webview(STORAGE, processes=broken, clock=lambda: 0.0), 0.0)

    def test_the_first_memory_search_waits_for_the_window(self) -> None:
        from unittest.mock import patch
        import memory_reader as mr

        with patch.object(mr, "_kernel32"):
            reader = mr.GameLevelReader()
        reader.bits = 64
        reader._handle = 1
        reader._proc_checked_at = 1e12
        try:
            mr.SEARCH_ALLOWED.clear()
            with patch.object(reader, "_ensure_process", return_value=True), patch.object(reader, "_find_layout") as search:
                self.assertIsNone(reader._play_layer())
                search.assert_not_called()                       # not while the window opens
                self.assertEqual(reader._failures, 0)            # (and it doesn't count as a failure)
                self.assertIn("window", reader.message)
                mr.SEARCH_ALLOWED.set()
                search.return_value = False
                reader._play_layer()
                search.assert_called_once()
        finally:
            mr.SEARCH_ALLOWED.set()

    def test_ready_page_allows_the_search_and_times_the_window(self) -> None:
        from unittest.mock import MagicMock, patch
        import memory_reader as mr
        from _helpers import make_app

        _w, app, done = make_app()
        try:
            mr.SEARCH_ALLOWED.clear()
            app.window = MagicMock()
            app._ui_ready = False
            app._window_opening_at = web_ui.time.monotonic() - 1.0
            with patch.object(web_ui, "log") as lg:
                app.ui_ready()
            self.assertTrue(mr.SEARCH_ALLOWED.is_set())
            app.window.set_title.assert_called_once_with(app.WINDOW_TITLE)
            self.assertIn("Window ready", lg.return_value.info.call_args.args[0])
        finally:
            app.window = None
            mr.SEARCH_ALLOWED.set()
            done()

    def test_a_stuck_window_writes_what_was_running_to_the_log(self) -> None:
        from unittest.mock import MagicMock, patch
        from _helpers import make_app

        _w, app, done = make_app()
        try:
            user32 = MagicMock()
            user32.SendMessageTimeoutW.return_value = 0     # the window didn't answer
            calls = {"n": 0}

            def sleep(_s):
                calls["n"] += 1
                if calls["n"] > 2:
                    app._closing = True

            with patch.object(web_ui.ctypes, "windll", MagicMock(user32=user32)), \
                    patch.object(app, "_own_window", return_value=1234), \
                    patch.object(web_ui.time, "sleep", side_effect=sleep), patch.object(web_ui, "log") as lg:
                app._ui_watchdog()
            text = lg.return_value.warning.call_args.args[1]
            self.assertIn("--- ", text)                                   # (a stack for each thread)
            self.assertIn("test_a_stuck_window", text)                   # this test's own frame is in it
            self.assertEqual(lg.return_value.warning.call_count, 1)      # once, not every 2 s
        finally:
            app._closing = False
            done()

    def test_the_window_shows_once_its_page_has_drawn(self) -> None:
        from unittest.mock import MagicMock
        from _helpers import make_app

        src = Path(web_ui.__file__).read_text(encoding="utf-8")
        run = src[src.index("def run_web_app()"):]
        args = run.split("webview.create_window(")[1].split("\n    )")[0]
        self.assertIn("hidden=True,", args)              # always made hidden...
        self.assertNotIn("minimized=", args)             # ...never made minimized (its page wasn't drawn)
        _w, app, done = make_app()
        try:
            for start_minimized in (False, True):
                app.window = MagicMock()
                app._ui_ready = False
                app._show_on_ready, app._minimize_on_ready = True, start_minimized
                app._game_running = lambda: False   # (whatever is open on this PC)
                app.ui_ready()
                app.window.show.assert_called_once()     # drawn first...
                self.assertEqual(app.window.minimize.called, start_minimized)   # ...then minimized if asked
                app._ui_ready = False
                app.ui_ready()                           # (only the first time)
                app.window.show.assert_called_once()
        finally:
            app.window = None
            done()

    def test_it_runs_before_the_window_opens(self) -> None:
        src = (Path(web_ui.__file__)).read_text(encoding="utf-8")
        run = src[src.index("def run_web_app()"):]
        self.assertLess(run.index("wait_for_old_webview(storage)"), run.index("webview.start("))


class ReadyTitleTests(unittest.TestCase):
    def test_window_gets_its_title_only_when_the_page_is_ready(self) -> None:
        import single_instance

        web_ui, app, done = make_app()
        try:
            titles: list[str] = []
            window = type("W", (), {"set_title": lambda self, t: titles.append(t),
                                     "events": type("E", (), {"closing": type("C", (), {"__iadd__": lambda s, f: s})()})()})()
            with patch.object(web_ui.GDQuietWebApp, "UI_READY_FALLBACK_S", 60.0):
                app.attach_window(window)  # type: ignore[arg-type]
            self.assertEqual(titles, [])                 # still "GD Quiet (starting)": the launcher waits
            web_ui.WebApi(app).ui_ready()
            web_ui.WebApi(app).ui_ready()
            self.assertEqual(titles, ["GD Quiet"])       # once, when the page is ready
            self.assertNotEqual(web_ui.GDQuietWebApp.STARTING_TITLE, "GD Quiet")
            # A second launch still finds it while it's starting.
            found = []
            u32 = type("U", (), {"FindWindowW": lambda self, _c, t: found.append(t) or (7 if "starting" in t else 0),
                                 "ShowWindow": lambda self, h, n: None, "SetForegroundWindow": lambda self, h: None,
                                 "IsIconic": lambda self, h: False, "GetWindowLongW": lambda self, h, i: 0, "SetWindowPos": lambda self, *a: None})()
            single_instance.show_running_copy(u32)
            self.assertIn("GD Quiet (starting)", found)
        finally:
            app.window = None
            done()


class InFrontTests(unittest.TestCase):
    """GD Quiet's window comes to the front when it's ready (it opened behind the windows
    that were open before the launcher), unless it starts minimized on purpose."""

    def ready(self, minimized: bool, **cfg) -> list[str]:
        web_ui, app, done = make_app()
        calls: list[str] = []
        try:
            app.cfg.update(cfg)
            window = MagicMock()
            window.show.side_effect = lambda: calls.append("show")
            window.minimize.side_effect = lambda: calls.append("minimize")
            app.window = window
            app._ui_ready = False
            app._show_on_ready, app._minimize_on_ready = True, minimized
            with patch.object(app, "_bring_to_front", lambda: calls.append("front") or True), \
                    patch.object(app, "_show_behind", lambda: calls.append("behind") or True), \
                    patch.object(app, "_game_running", return_value=False):
                app.ui_ready()
        finally:
            app.window = None
            done()
        return calls

    def test_brought_to_the_front_once_shown(self) -> None:
        self.assertEqual(self.ready(minimized=False), ["show", "front"])

    def test_left_minimized_when_it_starts_minimized(self) -> None:
        self.assertEqual(self.ready(minimized=True), ["show", "minimize"])

    def test_behind_the_others_when_thats_what_you_picked(self) -> None:   # (the console's `front off`)
        self.assertEqual(self.ready(minimized=False, front_on_open=False), ["behind"])
        self.assertEqual(self.ready(minimized=False, front_on_open=False, always_on_top=True), ["show", "front"], "always on top wins")
        self.assertEqual(self.ready(minimized=True, front_on_open=False), ["show", "minimize"])

    def with_game(self, states, level="a level", **cfg):
        """Opened with Geometry Dash running, and what's known of it being each of `states` in
        turn: a % (read), "menu" (from its memory), "looked" (its screen was read, with no % on
        it), None (nothing read: minimized, say), "searching" (its memory is), or a level's key
        with a % ("id:7", 60). Gives what was done to the window."""
        import memory_reader
        from screen_reader import ScreenReading

        web_ui, app, done = make_app()
        calls: list = []
        try:
            app.window = MagicMock()
            app.window.show.side_effect = lambda: calls.append("show")
            app.cfg.update({"watch_enabled": True, "mute_at_percent": 50.0, "level_overall_mute": True, **cfg})
            app._active_level_key = level
            app._ui_ready, app._show_on_ready, app._minimize_on_ready = False, True, False
            app.watcher = MagicMock(in_level=None, memory_status=None)
            left, self.steps = list(states), 0

            def step(_s=0):
                self.steps += 1
                now = left.pop(0) if len(left) > 1 else left[0]
                if isinstance(now, tuple):
                    app._active_level_key, now = now
                percent = float(now) if isinstance(now, (int, float)) else None
                app.watcher.in_level = False if now == "menu" else None
                app.watcher.memory_status = ("unavailable", memory_reader.WAITING_FOR_WINDOW) if now == "searching" else None
                app._latest_reading = None if now is None else ScreenReading(
                    percent=percent, raw_text="", should_mute=False, is_playing=percent is not None, status_text="", preview_image=None,
                    consecutive_missed_reads=5 if now in ("looked", "searching") else 0)
                if percent is not None:
                    app._last_percent_seen_at, app._last_percent_value = web_ui.time.monotonic(), percent

            step()
            with patch.object(app, "_game_running", return_value=True), patch.object(app, "_own_window", return_value=77), \
                    patch.object(app, "_place_window", lambda h, after: calls.append(after) or True), \
                    patch.object(web_ui.ctypes, "windll") as windll, \
                    patch.object(app, "_bring_to_front", lambda: calls.append("front") or True), \
                    patch.object(web_ui.threading, "Thread") as thread, patch.object(web_ui.time, "sleep", step), \
                    patch.object(web_ui.opening, "report") as report, patch.object(app, "FRONT_WAIT_S", 0.5), \
                    patch.object(app, "FRONT_LOOK_S", 0.05), patch.object(app, "FRONT_LEVEL_WAIT_S", 0.05), patch.object(app, "FRONT_BLIP_S", 0.02):
                app.ui_ready()
                report.assert_called_once_with("window", behind=True)   # the launcher leaves it there too
                windll.user32.ShowWindow.assert_called_once_with(77, 8)   # (shown without the focus)
                thread.call_args.kwargs["target"]()
        finally:
            app.window = None
            done()
        return calls

    BEHIND = 1
    IN_FRONT = [BEHIND, "front"]

    def test_past_the_mute_percent_it_stays_behind_the_game(self) -> None:
        self.assertEqual(self.with_game([None, None, 73, 80, 0]), [self.BEHIND])
        self.assertEqual(self.with_game([50, 0]), [self.BEHIND])                   # (right at it, too)
        self.assertEqual(self.with_game([*["searching"] * 40, 73]), [self.BEHIND])   # (the game's memory took a while)

    def test_in_front_with_the_game_open_but_not_past_it(self) -> None:
        for states in ([12], ["menu"], [None, None, 12], [100], [None], ["searching", "menu"], ["searching"]):   # (the last: it can't be read at all)
            self.assertEqual(self.with_game(states), self.IN_FRONT, states)

    def test_no_waiting_in_the_menus_where_there_is_no_percent_to_read(self) -> None:
        self.assertEqual(self.with_game(["looked"]), self.IN_FRONT)   # (reading the screen, as most do: it waited 8 seconds)
        self.assertEqual(self.steps, 1)
        self.assertEqual(self.with_game([12, 73], watch_enabled=False), self.IN_FRONT)   # paused: there's never one
        self.assertEqual(self.steps, 1)

    def test_a_percent_hard_to_read_for_a_moment_still_counts(self) -> None:
        self.assertEqual(self.with_game([73, "looked"], always_on_top=True), [self.BEHIND, -1])
        web_ui, app, done = make_app()
        try:
            app.watcher = MagicMock(in_level=None, memory_status=None)
            app._latest_reading = MagicMock(percent=None, consecutive_missed_reads=9)
            app._last_percent_seen_at, app._last_percent_value = web_ui.time.monotonic(), 73.0
            with patch.object(app, "_game_running", return_value=True):
                self.assertEqual(app._where_you_are(), (True, 73.0))
                app._last_percent_seen_at -= app.FRONT_BLIP_S
                self.assertEqual(app._where_you_are(), (True, None))
        finally:
            done()

    LEVELS = {"level_profiles": {"id:7": {"name": "Seven", "enabled": True, "mute_at_percent": 30.0},
                                 "id:8": {"name": "Eight", "enabled": True, "mute_at_percent": 90.0},
                                 "id:9": {"name": "Nine", "enabled": False, "mute_at_percent": 5.0}}}

    def test_the_levels_own_percent_counts(self) -> None:
        for own_only in (True, False):
            cfg = {**self.LEVELS, "level_overall_mute": not own_only}
            with self.subTest(own_only=own_only):
                # (GD Quiet puts the level's own % in place as it finds the level.)
                self.assertEqual(self.with_game([("id:7", 40), 0], mute_at_percent=30.0, level="", **cfg), [self.BEHIND])
                self.assertEqual(self.with_game([("id:8", 73)], mute_at_percent=90.0, level="", **cfg), self.IN_FRONT)
                # Which level it is isn't known yet: below every level's own %, it doesn't matter...
                self.assertEqual(self.with_game([20], level="", **cfg), self.IN_FRONT)
                self.assertEqual(self.steps, 1)
                # ...otherwise its name is waited for.
                self.assertEqual(self.with_game([60, 60, ("id:7", 60), 0], mute_at_percent=30.0, level="", **cfg), [self.BEHIND])
        # Never found: by the overall %, if that's used on every level; otherwise nothing mutes there.
        self.assertEqual(self.with_game([60], level="", **self.LEVELS), [self.BEHIND])
        self.assertEqual(self.with_game([60], level="", **{**self.LEVELS, "level_overall_mute": False}), self.IN_FRONT)

    def test_always_on_top_comes_back_after_the_run(self) -> None:
        for after in (0, "menu", "looked"):
            self.assertEqual(self.with_game([73, 80, 81, after], always_on_top=True), [self.BEHIND, -1], after)

    def test_never_another_window_of_gd_quiets(self) -> None:
        """The heart rate widget's (hidden), the mini window's and the dimmer's titles start like
        its own: one of those was put in front instead, and GD Quiet's stayed behind."""
        web_ui, app, done = make_app()
        try:
            there = {11: ("GD Quiet heart rate widget", "WindowsForms10.Window.8.app"), 12: ("GD Quiet mini", "WindowsForms10.Window.8.app"),
                     13: ("GD Quiet dim", "GDQuietDim"), 14: ("GD Quiet", "Static"), 15: (app.WINDOW_TITLE, "WindowsForms10.Window.8.app")}

            class User32:
                def GetWindowThreadProcessId(self, _hwnd, pid):
                    pid._obj.value = os.getpid()

                def InternalGetWindowText(self, hwnd, buf, _n):
                    buf.value = there[hwnd][0]

                def GetClassNameW(self, hwnd, buf, n):
                    buf.value = there[hwnd][1][:n - 1]

                def EnumWindows(self, each, _l):
                    for hwnd in there:
                        if not each(hwnd, 0):
                            break

            with patch.object(web_ui.ctypes, "windll", MagicMock(user32=User32())):
                self.assertEqual(app._own_window(), 15)
                there[15] = (app.STARTING_TITLE, there[15][1])
                self.assertEqual(app._own_window(), 15)   # (as it opens)
                del there[15]
                self.assertEqual(app._own_window(), 0)
        finally:
            done()

    def test_held_in_front_only_for_a_moment(self) -> None:
        web_ui, app, done = make_app()
        try:
            for iconic, on_top, want in ((False, False, [-1, -2]), (False, True, [-1]), (True, False, [])):
                placed: list[int] = []
                user32 = MagicMock()
                user32.IsIconic.return_value = iconic
                app.cfg["always_on_top"] = on_top
                with patch.object(web_ui.ctypes, "windll", MagicMock(user32=user32)), patch.object(app, "_own_window", return_value=77), \
                        patch.object(app, "_place_window", lambda h, after: placed.append(after) or True), \
                        patch.object(web_ui.threading, "Timer") as timer:
                    self.assertEqual(app._bring_to_front(), not iconic)
                    if not iconic:
                        self.assertEqual(timer.call_args.args[0], app.FRONT_S)
                        timer.call_args.args[1](*timer.call_args.kwargs["args"])
                self.assertEqual(placed, want)
        finally:
            done()


class PageFlagsTests(unittest.TestCase):
    """What the window's browser is started with (its environment: a restart hands it on)."""

    def test_things_keep_still_only_when_you_turned_that_off(self) -> None:
        self.assertEqual(web_ui.page_flags("", True), " ".join(web_ui.PAGE_FLAGS))
        self.assertEqual(web_ui.page_flags("", False), " ".join([*web_ui.PAGE_FLAGS, web_ui.KEEP_STILL_FLAG]))

    def test_after_a_restart_its_the_setting_of_now(self) -> None:
        moving, still = web_ui.page_flags("", True), web_ui.page_flags("", False)
        self.assertEqual(web_ui.page_flags(moving, False), still, "turned off, then restarted")
        self.assertEqual(web_ui.page_flags(still, True), moving)
        self.assertEqual(web_ui.page_flags(still, False), still, "not longer and longer")

    def test_what_was_set_on_this_pc_stays(self) -> None:
        self.assertEqual(web_ui.page_flags("--disable-gpu  --lang=es", True), " ".join(["--disable-gpu", "--lang=es", *web_ui.PAGE_FLAGS]))


class StartupOrderTests(unittest.TestCase):
    def test_a_reading_as_soon_as_the_watcher_starts_is_handled(self) -> None:
        """The watcher (and the OBS overlay) started before the run tracker and its
        fields existed: 5.4.0 logged "no attribute '_last_menu_at'" and restarted it."""
        import web_ui

        errors: list[BaseException] = []

        def watcher(**kw):
            def start() -> None:
                try:
                    kw["on_reading"](reading(12.5, False))
                except BaseException as exc:   # noqa: BLE001  (the test reports it)
                    errors.append(exc)
            return MagicMock(start=start, in_level=None)

        with (
            patch.object(web_ui, "load_config", return_value=dict(config.DEFAULT_CONFIG)),
            patch.object(web_ui, "save_config"),
            patch.object(web_ui, "list_mute_targets", return_value=[]),
            patch.object(web_ui, "list_open_window_processes", return_value=[]),
            patch.object(web_ui, "ScreenPercentWatcher", side_effect=watcher),
            patch.object(web_ui.DiscordAuth, "load"),
            patch.object(window_audio, "_default_output_device", return_value=None),
            patch.object(window_audio, "_output_device_by_id", return_value=None),
            patch.object(window_audio.OutputDeviceMuteController, "restore_from_marker", return_value=False),
        ):
            app = web_ui.GDQuietWebApp()
            app._cleanup_sync()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
