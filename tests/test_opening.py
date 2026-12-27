"""The one window while GD Quiet opens: what GD Quiet says it's loading (app/opening.py) reaching the
launcher (app/launcher.py), and the window itself, for real, on a desktop nobody sees."""

from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))
import _isolation  # noqa: E402,F401
from _helpers import on_hidden_desktop  # noqa: E402

import launcher as L  # noqa: E402
import opening as O  # noqa: E402


def windows(pid: int) -> list[tuple[int, str]]:
    """This thread's desktop: (handle, title) of the visible windows of that process."""
    user32, out = ctypes.WinDLL("user32"), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _l):
        owner, title = wintypes.DWORD(), ctypes.create_unicode_buffer(200)
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        user32.GetWindowTextW(wintypes.HWND(hwnd), title, 200)
        if owner.value == pid and title.value and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            out.append((hwnd, title.value))
        return True

    user32.EnumWindows(each, 0)
    return out


class SaidTests(unittest.TestCase):
    def setUp(self) -> None:
        self.news = L.OpeningNews(f"Local\\gdq-test-opening-{os.getpid()}-{id(self)}")
        O._open(self.news.name)
        self.addCleanup(O._open, "")

    def test_what_gd_quiet_says_reaches_the_launcher(self) -> None:
        self.assertIsNone(self.news.read())   # nothing yet
        O.report("settings", 2, 5, "Your levels")
        self.assertEqual(self.news.read(), {"step": "settings", "done": 2, "total": 5, "label": "Your levels"})
        O.report("addons", 1, 3, "Ñandú 😀 " * 40)   # (cut short, any language)
        self.assertEqual(self.news.read()["label"], ("Ñandú 😀 " * 40)[:120])
        O.report("window")
        self.assertEqual(self.news.read(), {"step": "window", "done": 0, "total": 0, "label": ""})

    def test_never_read_half_written(self) -> None:
        O.report("tabs", 1, 12, "Goals")
        magic, number, length = O.HEAD.unpack_from(O._mem, 0)
        O._mem[0:O.HEAD.size] = O.HEAD.pack(magic, number + 1, length)   # being written
        self.assertIsNone(self.news.read())
        for bad in (O.HEAD.pack(b"XXXX", 2, 5), O.HEAD.pack(magic, 2, 0), O.HEAD.pack(magic, 2, 99999)):
            O._mem[0:O.HEAD.size] = bad
            self.assertIsNone(self.news.read())

    def test_both_sides_agree(self) -> None:
        self.assertEqual((O.ENV, O.SIZE, O.MAGIC, O.HEAD.format), (L.OPENING_ENV, L.OPENING_SIZE, L.OPENING_MAGIC, L.OpeningNews.HEAD.format))
        self.assertGreaterEqual(L.LAUNCHER_VERSION, O.FIRST_LAUNCHER_WITH_A_WINDOW)
        said = set(re.findall(r'opening\.report\("(\w+)"', (ROOT / "app" / "web_ui.py").read_text(encoding="utf-8")))
        page = set(re.findall(r'say\("(\w+)"', (ROOT / "app" / "ui" / "app-preload.js").read_text(encoding="utf-8")))
        self.assertEqual((said, page), ({"settings", "window"}, {"tabs", "addons"}))
        self.assertEqual(list(L.OPENING_STEPS), ["start", "settings", "window", "tabs", "addons"])
        self.assertEqual(set(L.STEP_TEXT), set(L.OPENING_STEPS))

    def test_with_no_launcher_waiting_nothing_happens(self) -> None:
        O._open("")
        O.report("tabs", 1, 2, "x")
        self.assertIsNone(O._mem)

    def test_everything_the_window_says_is_in_every_language(self) -> None:
        source = (ROOT / "app" / "launcher.py").read_text(encoding="utf-8")
        said = set(re.findall(r'say\("([^"]+)"', source)) | set(L.STEP_TEXT.values())
        said |= set(re.findall(r'opening\.report\("\w+", \d, \d, "([^"]+)"', (ROOT / "app" / "web_ui.py").read_text(encoding="utf-8")))
        self.assertGreater(len(said), 18)
        for language, words in L.WORDS.items():
            self.assertEqual(said - set(words), set(), language)
            self.assertEqual(set(words) - said, set(), f"{language}: not said any more")
            for english, text in words.items():
                self.assertEqual(re.findall(r"\{\d\}", english), re.findall(r"\{\d\}", text), text)
        with patch.object(L, "_language", "es"):
            self.assertEqual(L.say("{0} of {1} MB", "1.0", "2.0"), "1.0 de 2.0 MB")


class AskForAWindowTests(unittest.TestCase):
    """Opened by a launcher from before the loading window: the one this version brought shows it."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name).resolve()
        (self.app / "launcher").mkdir()
        (self.app / "launcher" / "GDQuiet.exe").write_bytes(b"MZ")
        self.version("11")
        self.addCleanup(O._open, "")

    def version(self, text: str) -> None:
        (self.app / "launcher" / "version.txt").write_text(text)

    def ask(self, env: dict | None = None, argv: tuple = (), minimized: bool = False) -> tuple[bool, list]:
        O._open("")
        started: list = []
        config = self.app / "config.json"
        config.write_text(json.dumps({"open_minimized": minimized}))
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GDQUIET_LAUNCHER") and k != O.ENV}
        with patch.dict(os.environ, {**clean, "_PYI_X": "1", **(env or {})}, clear=True), patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "executable", str(self.app / "GDQuietApp.exe")), patch.object(sys, "argv", ["x", *argv]), \
                patch("config.config_path", return_value=config), patch.object(O, "_swap_windows"), \
                patch.object(O.subprocess, "Popen", lambda args, **k: started.append((args, k["env"]))):
            return O.ask_for_window(), started

    def test_asked_with_where_gd_quiet_says_it(self) -> None:
        asked, started = self.ask()
        self.assertTrue(asked)
        args, env = started[0]
        self.assertEqual((args[0], args[1], args[3]), (str(self.app / "launcher" / "GDQuiet.exe"), "--opening", str(os.getpid())))
        self.assertNotIn("_PYI_X", env)
        O.report("settings", 1, 5, "Sound")
        self.assertEqual(L.OpeningNews(args[2]).read()["label"], "Sound")   # the window it starts reads it there

    def test_not_when_theres_one_already_or_nothing_should_pop_up(self) -> None:
        self.assertEqual(self.ask(env={O.LAUNCHER_VERSION_ENV: "11"}), (False, []))   # that launcher shows it itself
        self.assertEqual(self.ask(argv=("--autostart",)), (False, []))
        self.assertTrue(self.ask(minimized=True)[0])   # (opened by the player: they see it opening, then it's minimized)
        self.version("10")
        self.assertEqual(self.ask(), (False, []))
        with patch.object(sys, "frozen", False, create=True):
            self.assertFalse(O.ask_for_window())   # from the code

    def test_the_older_launchers_window_goes_and_the_new_one_isnt_fooled(self) -> None:
        def there() -> tuple[list[str], int]:
            thread_desktop = ctypes.WinDLL("user32").GetThreadDesktop
            thread_desktop.restype = ctypes.c_void_p
            here = thread_desktop(ctypes.WinDLL("kernel32").GetCurrentThreadId())

            def show() -> None:
                ctypes.WinDLL("user32").SetThreadDesktop(ctypes.c_void_p(here))
                O._close_old_window(1.0)

            thread = threading.Thread(target=show, daemon=True)
            thread.start()
            time.sleep(0.4)
            seen = [title for _hwnd, title in windows(os.getpid())]
            counted = L.app_window(os.getpid())
            own = web_ui.GDQuietWebApp._own_window(type("App", (), {"WINDOW_TITLE": "GD Quiet", "STARTING_TITLE": "GD Quiet (starting)"})())
            thread.join(3)
            return seen, counted, own

        import web_ui

        seen, counted, own = on_hidden_desktop(there)
        self.assertIn("GD Quiet", seen)   # what the older one waits for
        self.assertEqual(counted, 0)      # (a dot isn't GD Quiet's window)
        self.assertEqual(own, 0)          # (nor for GD Quiet itself: it showed the dot, and not its window)


class WindowTests(unittest.TestCase):
    """The real window. Each test runs it on a desktop nobody sees."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        for p in (patch.object(L, "_asset", lambda name: ROOT / "app" / "assets" / name), patch.object(L, "FADE_S", 0.02)):
            p.start()
            self.addCleanup(p.stop)

    def show(self, updater: L.Updater, *steps) -> list:
        """The window with `updater`, and what each step (run a moment apart) finds: its title, or None."""
        seen: list = []

        def there() -> list:
            get = ctypes.WinDLL("user32").GetThreadDesktop
            get.restype = ctypes.c_void_p
            here = get(ctypes.WinDLL("kernel32").GetCurrentThreadId())

            def drive() -> None:
                ctypes.WinDLL("user32").SetThreadDesktop(ctypes.c_void_p(here))
                try:
                    for step in steps:
                        found = [w for w in windows(os.getpid()) if w[1] != "GD Quiet"]
                        step(found[0][0] if found else 0)
                        time.sleep(0.35)
                        now = windows(os.getpid())
                        seen.append(now[0][1] if now else None)
                finally:
                    updater.finished.set()

            threading.Thread(target=drive, daemon=True).start()
            L._show_window(updater)   # (until the updater is finished)
            seen.append(windows(os.getpid()))
            return seen

        return on_hidden_desktop(there)

    def test_up_from_the_start_through_an_update_until_gd_quiet_is_open(self) -> None:
        news = L.OpeningNews(f"Local\\gdq-test-window-{os.getpid()}-{id(self)}")
        updater = L.Updater(self.base, self.base / "bundled", news=news)

        def update(_hwnd: int) -> None:
            updater.title, updater.plan, updater.updating = "Updating GD Quiet", L.make_plan(updater.times, True), True
            updater._go("download")
            updater._progress(50, 100)

        def opening(_hwnd: int) -> None:
            updater.title, updater.updating = "Starting GD Quiet", False
            updater._go("start")
            updater.heard({"step": "tabs", "done": 5, "total": 12, "label": "Goals"})

        seen = self.show(updater, lambda _h: None, update, opening, lambda _h: updater._go("done"))
        self.assertEqual(seen, ["Starting GD Quiet", "Updating GD Quiet", "Starting GD Quiet", "Starting GD Quiet", []])   # and gone at the end
        self.assertEqual(news._mem[L.OPENING_SIZE - 1], 1)   # (GD Quiet was told it's there)

    def test_opened_quietly_only_an_update_shows(self) -> None:
        updater = L.Updater(self.base, self.base / "bundled", quiet=True)

        def update(_hwnd: int) -> None:
            updater.updating = True
            updater._go("install")

        def opening(_hwnd: int) -> None:
            updater.updating = False
            updater._go("start")

        self.assertEqual(self.show(updater, lambda _h: None, update, opening), [None, "Starting GD Quiet", None, []])

    def test_closing_it_never_leaves_half_an_update(self) -> None:
        updater = L.Updater(self.base, self.base / "bundled")
        close = lambda hwnd: ctypes.WinDLL("user32").PostMessageW(wintypes.HWND(hwnd), 0x10, 0, 0)  # noqa: E731  (Alt+F4)

        def installing(hwnd: int) -> None:
            updater._go("install")
            close(hwnd)

        def opening(hwnd: int) -> None:
            updater._go("start")
            close(hwnd)

        self.assertEqual(self.show(updater, lambda _h: None, installing, opening), ["Starting GD Quiet", "Starting GD Quiet", None, []])

    def test_its_colors_follow_the_theme(self) -> None:
        for theme, light in (("dark", False), ("light", True), ("booster", False), (None, False)):
            with patch.object(L, "_settings", return_value={"theme": theme}):
                self.assertEqual(L.wants_light(), light, theme)

    def test_opens_quietly(self) -> None:
        with patch.object(L, "_settings", return_value={}):
            self.assertFalse(L.opens_quietly([]))
            self.assertTrue(L.opens_quietly(["--autostart"]))
        with patch.object(L, "_settings", return_value={"start_minimized": True}):
            self.assertTrue(L.opens_quietly([]))

    def test_start_minimized_still_shows_the_loading_when_you_open_it_yourself(self) -> None:
        # That's this launcher's own rule (above), so what's picked is saved under another name.
        import config

        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "config.json"
            with patch.object(config, "config_path", return_value=saved), patch.object(L, "settings_path", return_value=saved):
                saved.write_text(json.dumps({"start_minimized": True}), encoding="utf-8")   # (8.8.0's)
                cfg = config.load_config()
                self.assertEqual((cfg["open_minimized"], cfg["start_minimized"]), (True, False))
                self.assertFalse(L.opens_quietly([]), "in the file at once: that's what the launcher reads")
                self.assertEqual(json.loads(saved.read_text(encoding="utf-8")), cfg, "and nothing else in it is lost")
                self.assertTrue(L.opens_quietly(["--autostart"]))
                self.assertTrue(config.load_config()["open_minimized"])                      # (and it stays picked)
                saved.write_text(json.dumps({"open_minimized": False, "start_minimized": False}), encoding="utf-8")
                self.assertFalse(config.load_config()["open_minimized"])
        for path in (ROOT / "app").glob("*.py"):   # nothing else goes by the old name
            if path.name not in ("config.py", "launcher.py"):
                self.assertNotIn("start_minimized", path.read_text(encoding="utf-8"), path.name)
        self.assertNotIn("start_minimized", (ROOT / "app" / "ui" / "index.html").read_text(encoding="utf-8"))

    def test_only_the_window_for_a_gd_quiet_already_starting(self) -> None:
        shown = []
        with patch.object(L, "_show_window", lambda u: shown.append((u.finished.wait(5), u.launched))), patch.object(L, "app_window", return_value=4242), \
                patch.object(L, "bring_to_front"), patch.object(L, "remember_launcher") as noted, patch.object(L, "fetch_releases") as asked, \
                patch.object(L, "data_dir", return_value=self.base), patch.object(L, "start_app") as started:
            self.assertEqual(L.main(["--opening", f"Local\\gdq-test-only-{os.getpid()}", str(os.getpid())]), 0)
        self.assertEqual(shown, [(True, True)])
        for nothing in (noted, asked, started):   # (it's not the installed launcher, checks nothing and starts nothing)
            nothing.assert_not_called()


class BackgroundClosedForUpdatesTests(unittest.TestCase):
    def test_asked_to_close_before_the_folder_is_replaced(self) -> None:
        import background as B

        names = {"MUTEX": f"Local\\gdq-upd-{os.getpid()}", "STOP_EVENT": f"Local\\gdq-upd-stop-{os.getpid()}"}
        self.assertEqual((L.BACKGROUND_MUTEX, L.BACKGROUND_STOP), (B.MUTEX, B.STOP_EVENT))   # the same ones
        with patch.object(L, "BACKGROUND_MUTEX", names["MUTEX"]), patch.object(L, "BACKGROUND_STOP", names["STOP_EVENT"]), \
                patch.multiple(B, **names), patch.object(B, "find_process", return_value=None), patch.object(B, "allowed", return_value=True), \
                patch.object(B, "gd_quiet_open", return_value=False), patch.object(B, "_step_back"):
            self.assertTrue(L.stop_background())   # not running: nothing to wait for
            thread = threading.Thread(target=B.Background("x").run, daemon=True)
            thread.start()
            end = time.monotonic() + 5
            while not B.running() and time.monotonic() < end:
                time.sleep(0.02)
            self.assertTrue(L.stop_background())
            thread.join(3)
            self.assertFalse(thread.is_alive())
        source = (ROOT / "app" / "launcher.py").read_text(encoding="utf-8")
        swap = source[source.index("def swap_in("):source.index("def seed_from_bundle(")]
        self.assertLess(swap.index("stop_background()"), swap.index("_rename_retrying(live, old)"))

    def test_setup_and_the_uninstaller_close_it_too(self) -> None:
        import autostart
        import background as B

        iss = (ROOT / "installer" / "gdquiet.iss").read_text(encoding="utf-8")
        self.assertIn(f"'{B.STOP_EVENT}'", iss)
        self.assertIn(f"CheckForMutexes('{B.MUTEX}')", iss)
        for when in ("function PrepareToInstall", "procedure CurUninstallStepChanged"):
            self.assertIn("CloseBackground()", iss[iss.index(when):][:220])
        self.assertIn(f'ValueName: "{autostart.BACKGROUND_NAME}"; Flags: uninsdeletevalue', iss)


if __name__ == "__main__":
    unittest.main()
