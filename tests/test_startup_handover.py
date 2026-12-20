"""8.2.1: before opening its window, GD Quiet waits for the last GD Quiet's page engine
(after an update or a quick restart) to let go of its page data folder: a window opened
meanwhile stayed white and "Not responding" until it did."""

from __future__ import annotations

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
                                 "ShowWindow": lambda self, h, n: None, "SetForegroundWindow": lambda self, h: None})()
            single_instance.show_running_copy(u32)
            self.assertIn("GD Quiet (starting)", found)
        finally:
            app.window = None
            done()


class InFrontTests(unittest.TestCase):
    """GD Quiet's window comes to the front when it's ready (it opened behind the windows
    that were open before the launcher), unless it starts minimized on purpose."""

    def ready(self, minimized: bool) -> list[str]:
        web_ui, app, done = make_app()
        calls: list[str] = []
        try:
            window = MagicMock()
            window.show.side_effect = lambda: calls.append("show")
            window.minimize.side_effect = lambda: calls.append("minimize")
            app.window = window
            app._ui_ready = False
            app._show_on_ready, app._minimize_on_ready = True, minimized
            with patch.object(app, "_bring_to_front", lambda: calls.append("front") or True):
                app.ui_ready()
        finally:
            app.window = None
            done()
        return calls

    def test_brought_to_the_front_once_shown(self) -> None:
        self.assertEqual(self.ready(minimized=False), ["show", "front"])

    def test_left_minimized_when_it_starts_minimized(self) -> None:
        self.assertEqual(self.ready(minimized=True), ["show", "minimize"])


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
