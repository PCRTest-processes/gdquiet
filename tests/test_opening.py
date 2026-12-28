"""The one window while GD Quiet opens: what GD Quiet says it's loading (app/opening.py) reaching the
launcher (app/launcher.py), and the window itself, for real, on a desktop nobody sees."""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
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
        self.assertEqual({"start", *L.STEP_TEXT}, set(L.OPENING_STEPS))   # ("start": only "Opening GD Quiet")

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
            self.assertEqual(L.say("Downloading: {0} of {1}", "1.0 MB", "2.0 MB"), "Descargando: 1.0 MB de 2.0 MB")


class PaceTests(unittest.TestCase):
    """Settings > Preloading changed: the bar fits the next opening too, not only the ones after it."""

    USUAL = {"start": 0.49, "settings": 0.33, "window": 1.24, "tabs": 0.12, "addons": 0.63}

    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)

    def part_of_the_bar(self, *steps: str) -> float:
        plan = L.make_plan(L.read_opening_times(self.folder), update=False)
        return sum(plan[s][1] - plan[s][0] for s in steps)

    def test_the_tabs_get_their_part_from_the_first_time_on(self) -> None:
        L.save_opening_times(self.folder, self.USUAL)
        self.assertLess(self.part_of_the_bar("tabs"), 0.1)
        O.preload_changed("all", "full", 2, self.folder)
        times = L.read_opening_times(self.folder)
        self.assertEqual({k: times[k] for k in ("start", "settings", "window")}, {k: self.USUAL[k] for k in ("start", "settings", "window")})
        self.assertGreater(self.part_of_the_bar("tabs"), 0.4)
        few = times["addons"]
        # What it really took is learned from then on; each choice keeps its own.
        L.save_opening_times(self.folder, {**self.USUAL, "tabs": 4.0, "addons": 0.2})
        learned = L.read_opening_times(self.folder)
        self.assertGreater(learned["tabs"], times["tabs"])
        O.preload_changed("full", "all", 2, self.folder)
        self.assertEqual(L.read_opening_times(self.folder), self.USUAL)
        O.preload_changed("all", "full", 2, self.folder)
        self.assertEqual(L.read_opening_times(self.folder), learned)
        O.preload_changed("full", "full", 2, self.folder)
        self.assertEqual(L.read_opening_times(self.folder), learned)
        self.assertGreater(O.guess("full", 1.24, 27)["addons"], 4 * few)
        self.assertGreater(O.guess("full", 5.0, 2)["tabs"], O.guess("full", 1.24, 2)["tabs"], "a slower PC takes longer")

    def test_what_isnt_loaded_gets_next_to_nothing(self) -> None:
        for choice, steps in (("off", ("tabs", "addons")), ("tabs", ("addons",))):
            with self.subTest(choice=choice):
                L.save_opening_times(self.folder, self.USUAL)
                O.preload_changed("all", choice, 5, self.folder)
                self.assertLess(self.part_of_the_bar(*steps), 0.1)
                O.preload_changed(choice, "all", 5, self.folder)
                self.assertGreater(self.part_of_the_bar("addons"), 0.15)

    def test_missing_or_damaged_files(self) -> None:
        O.preload_changed("all", "full", 2, self.folder / "not there")
        self.assertFalse((self.folder / "not there").exists())
        for text in (None, "{", "[1]", '{"tabs": "x", "window": true, "addons": -4}'):
            with self.subTest(text=text):
                for name in (O.TIMES_FILE, O.CHOICE_TIMES_FILE):
                    (self.folder / name).unlink(missing_ok=True)
                    if text is not None:
                        (self.folder / name).write_text(text, encoding="utf-8")
                O.preload_changed("all", "full", 2, self.folder)
                self.assertGreater(L.read_opening_times(self.folder)["tabs"], 1.5)
                self.assertEqual(sorted(p.name for p in self.folder.iterdir()), sorted([O.TIMES_FILE, O.CHOICE_TIMES_FILE]))

    def test_only_the_real_gd_quiet_writes_it_where_its_launcher_looks(self) -> None:
        self.assertEqual(O.TIMES_FILE, L.OPENING_TIMES_FILE)
        self.assertEqual(O.USUAL_WINDOW_S, L.OPENING_STEPS["window"])
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.folder)}):
            base = L.data_dir()
            base.mkdir(parents=True, exist_ok=True)
            O.preload_changed("all", "full", 2)
            self.assertEqual(list(base.iterdir()), [])
            with patch.object(sys, "frozen", True, create=True):
                O.preload_changed("all", "full", 2)
            self.assertIn("tabs", json.loads((base / L.OPENING_TIMES_FILE).read_text(encoding="utf-8")))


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


UPDATER = L.WINDOW_TITLE


class WindowTests(unittest.TestCase):
    """The real window. Each test runs it on a desktop nobody sees."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        asset = patch.object(L, "_asset", lambda name: ROOT / "app" / "assets" / name)
        asset.start()
        self.addCleanup(asset.stop)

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
                    until = time.monotonic() + 15   # (a busy PC can take a while to have it up at all)
                    while not updater.quiet and not windows(os.getpid()) and time.monotonic() < until:
                        time.sleep(0.02)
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
            updater.plan, updater.updating = L.make_plan(updater.times, True), True
            updater._go("download")
            updater._progress(50, 100)

        def opening(_hwnd: int) -> None:
            updater.updating = False
            updater._go("start")
            updater.heard({"step": "tabs", "done": 5, "total": 12, "label": "Goals"})

        seen = self.show(updater, lambda _h: None, update, opening, lambda _h: updater._go("done"))
        self.assertEqual(seen, [UPDATER] * 4 + [[]])   # one window all along, and gone at the end
        self.assertEqual(news._mem[L.OPENING_SIZE - 1], 1)   # (GD Quiet was told it's there)

    def test_it_looks_like_the_updater_always_has(self) -> None:
        """Windows' own title bar with minimize and X, 400 x 128 inside it, in the middle of the screen
        (launcher 11 had one of its own: players wanted theirs back)."""
        updater = L.Updater(self.base, self.base / "bundled")
        found: list = []

        def look(hwnd: int) -> None:
            u32, inside, outside = ctypes.WinDLL("user32"), wintypes.RECT(), wintypes.RECT()
            u32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(inside))
            u32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(outside))
            scale = max(1.0, ctypes.WinDLL("gdi32").GetDeviceCaps(ctypes.c_void_p(u32.GetDC(None)), 88) / 96)
            found.append((u32.GetWindowLongW(wintypes.HWND(hwnd), -16) & 0xFFFFFFFF, inside.right / scale, inside.bottom / scale,
                          outside.left + round(200 * scale) - u32.GetSystemMetrics(0) // 2, bool(u32.GetClassLongPtrW(wintypes.HWND(hwnd), -34))))

        self.show(updater, lambda _h: None, look)
        style, wide, high, off_center, icon = found[0]
        self.assertEqual(style & 0x00CF0000, 0x00CA0000)   # a caption with a menu, minimize and X; not resizable, no maximize
        self.assertAlmostEqual(wide, 400, delta=1)
        self.assertAlmostEqual(high, 128, delta=1)
        self.assertLessEqual(abs(off_center), 2)
        self.assertTrue(icon)

    def test_it_is_never_empty(self) -> None:
        """Windows clears a window as it appears: what's in it is drawn right then, not a moment later."""
        updater = L.Updater(self.base, self.base / "bundled")
        found: list = []

        def look(hwnd: int) -> None:
            u32, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
            for lib, name in ((u32, "GetDC"), (gdi, "CreateCompatibleDC"), (gdi, "CreateCompatibleBitmap")):
                getattr(lib, name).restype = ctypes.c_void_p
            screen = ctypes.c_void_p(u32.GetDC(None))
            scale = max(1.0, gdi.GetDeviceCaps(screen, 88) / 96)
            dc, sheet = ctypes.c_void_p(gdi.CreateCompatibleDC(screen)), ctypes.c_void_p(gdi.CreateCompatibleBitmap(screen, 900, 300))
            gdi.SelectObject(dc, sheet)
            u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p]
            cleared = u32.SendMessageW(hwnd, 0x14, dc, None)
            found.append((cleared, *(gdi.GetPixel(dc, round(x * scale), round(y * scale)) for x, y in ((375, 84), (375, 60)))))
            gdi.DeleteDC(dc)
            gdi.DeleteObject(sheet)
            u32.ReleaseDC(None, screen)

        self.show(updater, lambda _h: None, look)
        cleared, bar, beside = found[0]
        as_windows = [int(L.COLORS[name][5:7] + L.COLORS[name][3:5] + L.COLORS[name][1:3], 16) for name in ("track", "bg")]
        self.assertEqual((cleared, bar, beside), (1, *as_windows))

    def test_opened_twice_in_a_row_this_one_comes_forward(self) -> None:
        """(A double-click on the pin.) Also minimized; closed by the player, the second goes on."""
        updater, u32 = L.Updater(self.base, self.base / "bundled"), ctypes.WinDLL("user32")
        k32 = ctypes.WinDLL("kernel32")
        k32.CreateMutexW.restype = ctypes.c_void_p
        found: list = []

        def click(hwnd: int, before: int = 0) -> None:
            if before:
                u32.ShowWindow(wintypes.HWND(hwnd), before)
            found.append((L.another_is_opening_it(), bool(u32.IsIconic(wintypes.HWND(hwnd)))))

        with patch.object(L, "LAUNCHER_MUTEX", f"Local\\gdq-test-first-{os.getpid()}"), patch.object(L, "OTHER_WAIT_S", 0.2):
            first = ctypes.c_void_p(k32.CreateMutexW(None, False, L.LAUNCHER_MUTEX))
            self.show(updater, lambda _h: None, click, lambda h: click(h, 6), lambda h: click(h, 0) if u32.ShowWindow(wintypes.HWND(h), 0) else None)
            k32.CloseHandle(first)
        self.assertEqual(found, [(True, False), (True, False), (False, False)])

    def test_what_it_says_is_the_old_ones_too(self) -> None:
        updater = L.Updater(self.base, self.base / "bundled")
        with patch.object(L, "_language", ""):
            self.assertEqual((updater.status, updater.showing_percent()), ("Checking for updates", False))   # (no % yet: nothing to measure)
            updater._go("download")
            updater._progress(int(41.3 * 1048576), int(67.7 * 1048576))
            self.assertEqual((updater.detail, updater.showing_percent()), ("Downloading: 41.3 MB of 67.7 MB", True))
            updater._unpacking()
            self.assertEqual(updater.detail, "Installing")
            for news, says in (({"step": "settings", "done": 1, "total": 5, "label": "Sound"}, "Loading your settings: Sound"), ({"step": "window"}, "Opening the window"),
                               ({"step": "tabs", "done": 6, "total": 12, "label": "Goals"}, "Getting your tabs ready: Goals")):
                updater.heard(news)
                self.assertEqual(updater.detail, says)
            updater.failed = True
            self.assertFalse(updater.showing_percent())

    def test_opened_quietly_only_an_update_shows(self) -> None:
        updater = L.Updater(self.base, self.base / "bundled", quiet=True)

        def update(_hwnd: int) -> None:
            updater.updating = True
            updater._go("install")

        def opening(_hwnd: int) -> None:
            updater.updating = False
            updater._go("start")

        self.assertEqual(self.show(updater, lambda _h: None, update, opening), [None, UPDATER, None, []])

    def test_closing_it_never_leaves_half_an_update(self) -> None:
        updater = L.Updater(self.base, self.base / "bundled")
        close = lambda hwnd: ctypes.WinDLL("user32").PostMessageW(wintypes.HWND(hwnd), 0x10, 0, 0)  # noqa: E731  (Alt+F4)

        def installing(hwnd: int) -> None:
            updater._go("install")
            close(hwnd)

        def opening(hwnd: int) -> None:
            updater._go("start")
            close(hwnd)

        self.assertEqual(self.show(updater, lambda _h: None, installing, opening), [UPDATER, UPDATER, None, []])

    def test_only_started_with_windows_does_it_open_quietly(self) -> None:
        # ("Start minimized" too, in launcher 11: right after an update nothing showed GD Quiet loading.)
        for settings in ({}, {"start_minimized": True}, {"open_minimized": True}):
            with patch.object(L, "_settings", return_value=settings):
                self.assertFalse(L.opens_quietly([]), settings)
                self.assertTrue(L.opens_quietly(["--autostart"]), settings)

    def test_start_minimized_is_kept_from_the_launcher_before(self) -> None:
        # Launcher 11 shows no loading with it on: what's picked is saved under another name.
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
            if path.name != "config.py":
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
        stop, mutex = (name.removesuffix(B._NAMES) for name in (B.STOP_EVENT, B.MUTEX))   # (the tests' names have an end of their own)
        self.assertIn(f"'{stop}'", iss)
        self.assertIn(f"CheckForMutexes('{mutex}')", iss)
        for when in ("function PrepareToInstall", "procedure CurUninstallStepChanged"):
            self.assertIn("CloseBackground()", iss[iss.index(when):][:220])
        self.assertIn(f'ValueName: "{autostart.BACKGROUND_NAME}"; Flags: uninsdeletevalue', iss)


if __name__ == "__main__":
    unittest.main()
