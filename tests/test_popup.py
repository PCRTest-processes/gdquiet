"""Messages while you play (popup.py, app_popup.py): where they go, when they wait, and never
over a platformer level. The game, the screens and the window are stand-ins here; the real
window is only opened on a desktop nobody sees."""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401
from _helpers import make_app, on_hidden_desktop, some  # noqa: E402

import app_popup  # noqa: E402
import popup  # noqa: E402

PAGE_TESTS = ROOT / "tests" / "page"
MAIN, RIGHT, FAR = (0, 0, 1920, 1040), (1920, 0, 3840, 1040), (3840, 0, 5760, 1040)   # (screens, without the taskbar)
GAME = (0, 0, 1920, 1080)                                                              # (full screen on the main one)


def size(scale: float) -> tuple[int, int]:
    return round(300 * scale), round(80 * scale)


class PlaceTests(unittest.TestCase):
    def test_without_the_game_bottom_right_of_the_main_screen(self) -> None:
        self.assertEqual(popup.place([(MAIN, 1.0), (RIGHT, 1.0)], None, False, size), (1596, 936, 300, 80, 1.0))
        self.assertIsNone(popup.place([], None, True, size))

    def test_on_the_screen_the_game_is_on_however_many_there_are(self) -> None:
        both = [(MAIN, 1.0), (RIGHT, 1.5)]
        self.assertEqual(popup.place(both, GAME, True, size), (24, 976, 300, 80, 1.0))
        self.assertIsNone(popup.place(both, GAME, False, size))                                               # (it waits, never on the other one)
        self.assertEqual(popup.place(both, (1920, 0, 3840, 1080), True, size), (1956, 924, 450, 120, 1.5))    # (that screen's scaling)
        self.assertEqual(popup.place(both, (0, 0, 1922, 1080), True, size)[4], 1.0)                           # (a little over the edge)
        self.assertEqual(popup.place(both, (2000, 100, 2800, 700), False, size), (3354, 884, 450, 120, 1.5))  # (beside a small window)

    def test_on_the_screen_that_was_picked(self) -> None:
        every = [(MAIN, 1.0), (FAR, 1.0), (RIGHT, 1.5)]
        self.assertEqual(popup.place(every, GAME, False, size, (FAR, 1.0)), (3864, 936, 300, 80, 1.0))
        self.assertEqual(popup.place(every, GAME, False, size, (RIGHT, 1.5)), (1956, 884, 450, 120, 1.5))     # (that screen's scaling)
        self.assertEqual(popup.place(every, (1920, 0, 3840, 1080), False, size, (MAIN, 1.0)), (1596, 936, 300, 80, 1.0))
        self.assertEqual(popup.place(every, None, False, size, (RIGHT, 1.5)), (3354, 884, 450, 120, 1.5))
        self.assertIsNone(popup.place(every, GAME, False, size, (MAIN, 1.0)))                                 # (the game is on it: it waits)

    def test_at_the_spot_and_size_that_were_picked(self) -> None:
        every = [(MAIN, 1.0), (RIGHT, 1.0)]
        self.assertEqual(popup.place(every, None, False, size, None, (0.0, 0.0)), (24, 24, 300, 80, 1.0))
        self.assertEqual(popup.place(every, None, False, size, None, (1.0, 1.0)), (1596, 936, 300, 80, 1.0))
        self.assertEqual(popup.place(every, GAME, False, size, (RIGHT, 1.0), (0.5, 0.0), 2.0), (2580, 24, 600, 160, 2.0))
        self.assertIsNone(popup.place(every, GAME, False, size, None, (1.0, 0.0)))                            # (over the game: only when it may)
        self.assertEqual(popup.place(every, GAME, True, size, None, (1.0, 0.0)), (1596, 24, 300, 80, 1.0))
        self.assertEqual(popup.place(every, (0, 500, 900, 1040), False, size, None, (1.0, 0.0)), (1596, 24, 300, 80, 1.0))
        self.assertEqual(popup.place([((0, 0, 200, 60), 1.0)], None, False, size, None, (1.0, 1.0)), (24, 24, 300, 80, 1.0))

    def test_the_settings_are_read_whatever_is_in_them(self) -> None:
        self.assertEqual(popup.where({}), popup.Where("", None, 1.0))
        self.assertEqual(popup.where({"popup_screen": "ab", "popup_at": [0.25, 7], "popup_size": 150}), popup.Where("ab", (0.25, 1.0), 1.5))
        for bad in ({"popup_screen": 4, "popup_at": ["x", 1], "popup_size": "big"}, {"popup_at": [1], "popup_size": None}, {"popup_at": [float("nan"), 0], "popup_size": True}):
            self.assertEqual(popup.where(bad), popup.Where(), bad)
        self.assertEqual((popup.where({"popup_size": 5}).size, popup.where({"popup_size": 9000}).size), (0.75, 2.0))

    def test_with_one_screen_beside_a_window_and_over_the_game_only_when_it_may(self) -> None:
        self.assertEqual(popup.place([(MAIN, 1.0)], (400, 100, 1200, 700), False, size), (1596, 936, 300, 80, 1.0))
        self.assertEqual(popup.place([(MAIN, 1.0)], (900, 400, 1920, 1040), False, size), (24, 936, 300, 80, 1.0))
        self.assertIsNone(popup.place([(MAIN, 1.0)], GAME, False, size))
        self.assertEqual(popup.place([(MAIN, 1.0)], GAME, True, size), (24, 976, 300, 80, 1.0))


class WindowTests(unittest.TestCase):
    def test_a_real_one_never_in_the_way(self) -> None:
        def work() -> tuple:
            window = popup.PopupWindow()
            self.assertTrue(window.open("Time for a break", (10, 20, 300, 80, 1.0), 0.15))
            hwnd, u32 = window.hwnd, ctypes.WinDLL("user32")
            style, rect = u32.GetWindowLongW(hwnd, -20), window.rect
            window.pump()
            up = bool(u32.IsWindow(hwnd))
            time.sleep(0.2)
            window.pump()
            return style, rect, up, bool(u32.IsWindow(hwnd)), window.hwnd, dict(popup._said)

        style, rect, up, after, hwnd, said = on_hidden_desktop(work)
        # Clicks go through it, it's never in front, not in the taskbar or Alt+Tab, and on top.
        self.assertEqual(style & popup.WS_EX, popup.WS_EX)
        self.assertEqual((rect, up), ((10, 20, 310, 100), True))
        self.assertEqual((after, hwnd, said), (False, 0, {}))   # (gone by itself)

    def test_it_draws_and_grows_with_its_text(self) -> None:
        u, g, _k = popup._dlls()
        w, h = popup.measure("Time for a break: you've been playing for 45 minutes. " * 3, 1.0)
        short = popup.measure("Hi", 1.0)
        self.assertLessEqual(w, popup.WIDTH)
        self.assertLess(short, (w, h))
        self.assertGreater(popup.measure("Hi", 2.0)[1], short[1] * 1.7)
        gdi = ctypes.WinDLL("gdi32")
        for fn in (gdi.CreateCompatibleDC, gdi.CreateCompatibleBitmap, gdi.GetStockObject):
            fn.restype = ctypes.c_void_p
        gdi.CreateCompatibleDC.argtypes, gdi.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p], [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        gdi.GetPixel.argtypes, gdi.DeleteDC.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int], [ctypes.c_void_p]
        screen = u.GetDC(None)
        dc, bitmap = gdi.CreateCompatibleDC(screen), gdi.CreateCompatibleBitmap(screen, w, h)
        old = g.SelectObject(dc, bitmap)
        popup.draw(dc, "Time for a break", w, h, 1.0)
        got = [gdi.GetPixel(dc, x, h // 2) for x in (1, w - 5, w - 1)]
        g.SelectObject(dc, old)
        g.DeleteObject(bitmap)
        gdi.DeleteDC(dc)
        u.ReleaseDC(None, screen)
        self.assertEqual(got, [popup.MARK, popup.BACK, popup.LINE])

    def test_the_window_of_a_program(self) -> None:
        def work() -> tuple:
            window = popup.PopupWindow()
            window.open("Hi", (10, 20, 300, 80, 1.0), 5)
            small = popup.PopupWindow()
            small.open("Hi", (0, 0, 30, 30, 1.0), 5)
            with popup.per_monitor():
                got = popup.window_of(os.getpid())
            window.close()
            small.close()
            with popup.per_monitor():
                return got, popup.window_of(os.getpid()), popup.window_of(None)

        self.assertEqual(on_hidden_desktop(work), ((10, 20, 310, 100), None, None))

    def test_long_enough_to_read(self) -> None:
        self.assertEqual((popup.seconds_for("Hi"), popup.seconds_for("x" * 100), popup.seconds_for("x" * 260)), (5.0, 8.5, 12.0))
        with popup.per_monitor():
            found = popup.monitors()
            self.assertEqual([m.main for m in found], [True] + [False] * (len(found) - 1))
            self.assertEqual(len({m.id for m in found}), len(found))
            self.assertEqual([m.id for m in popup.monitors()], [m.id for m in found])   # (always the same for a screen)


class Window:
    """Stands in for the window: what was said in it, and where."""

    def __init__(self) -> None:
        self.hwnd, self.rect, self.said = 0, None, []

    def open(self, text: str, spot: popup.Spot, seconds: float | None = None) -> bool:
        self.hwnd, self.rect = 1, (spot[0], spot[1], spot[0] + spot[2], spot[1] + spot[3])
        self.said.append(text)
        return True

    def pump(self) -> None:
        pass

    def close(self) -> None:
        self.hwnd, self.rect = 0, None


class MessageTests(unittest.TestCase):
    """A GD Quiet in a level, with one screen."""

    def setUp(self) -> None:
        _web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.window = Window()
        self.alerts: list[str] = []
        self.front = True
        self.game: popup.Rect | None = GAME
        env = {k: v for k, v in os.environ.items() if k != "GDQUIET_NO_POPUPS"}
        for p in (patch.dict(os.environ, env, clear=True), patch.object(self.app, "_raise_alert", side_effect=self.alerts.append),
                  patch.object(self.app, "_game_in_front", side_effect=lambda: self.front), patch.object(self.app, "_popup_game", side_effect=lambda: self.game),
                  patch.object(popup, "measure", side_effect=lambda _text, scale: size(scale)), patch.object(popup, "monitors", side_effect=lambda: [popup.Monitor(f"s{i}", r, r, k, i == 0) for i, (r, k) in enumerate(self.screens)])):
            p.start()
            self.addCleanup(p.stop)
        self.screens = [(MAIN, 1.0)]
        self.app._popup_thread = object()   # (its thread "runs": the tests go through its steps)
        self.app.watcher.in_level = True
        self.app._last_percent_seen_at = time.monotonic()

    def on(self, **settings) -> None:
        with self.app.cfg_lock:
            self.app.cfg.update(settings)

    def step(self) -> list[str]:
        self.app._popup_looked = 0.0
        self.app._popup_step(self.window)
        return self.window.said

    def test_with_one_screen_it_waits_for_the_menus(self) -> None:
        self.assertEqual(self.app.tell_player("Time for a break"), "Time for a break")
        self.assertEqual(self.alerts, ["Time for a break"])     # (the OBS overlay: right away, as before)
        self.assertEqual(self.step(), [])
        self.app.watcher.in_level = False
        self.assertEqual(self.step(), ["Time for a break"])
        self.assertEqual(self.app._popup_waiting, [])

    def test_also_shown_on_the_end_screen_and_with_another_window_in_front(self) -> None:
        self.app.tell_player("One")
        with patch.object(self.app.runs, "completed", True):
            self.assertEqual(self.step(), ["One"])
        self.window.close()
        self.app.tell_player("Two")
        self.assertEqual(self.step(), ["One"])
        self.front = False
        self.assertEqual(self.step(), ["One", "Two"])

    def test_with_two_screens_it_waits_for_the_games_own(self) -> None:
        self.screens = [(MAIN, 1.0), (RIGHT, 1.0)]
        self.app.tell_player("Time for a break")
        self.assertEqual(self.step(), [])
        self.app.watcher.in_level = False
        self.assertEqual(self.step(), ["Time for a break"])
        self.assertEqual(some(self.window.rect)[0], 24)

    def test_on_another_screen_right_away_and_it_stays(self) -> None:
        self.on(popup_screen="s1")
        self.screens = [(MAIN, 1.0), (RIGHT, 1.0)]
        self.app.tell_player("Time for a break")
        self.assertEqual(self.step(), ["Time for a break"])
        self.assertEqual(some(self.window.rect)[0], 1944)
        self.step()
        self.assertTrue(self.window.hwnd)                        # (still in a level: it isn't over the game)

    def test_a_picked_screen_that_is_unplugged(self) -> None:
        self.on(popup_screen="s1")
        self.app.tell_player("Time for a break")
        self.assertEqual(self.step(), [])                        # (the game's own again, so it waits)
        self.app.watcher.in_level = False
        self.assertEqual(self.step(), ["Time for a break"])
        view = self.app.get_popup_place()
        self.assertEqual((view["picked"], view["gone"], view["game"]), ("", "s1", "s0"))

    def test_the_tab_says_where_and_moving_it_shows_one_there(self) -> None:
        self.screens = [(MAIN, 1.0), (RIGHT, 1.5)]
        view = self.app.get_popup_place()
        self.assertEqual([(s["id"], s["main"], s["note"], s["edge"]) for s in view["screens"]], [("s0", True, (300, 80), 24), ("s1", False, (450, 120), 36)])
        self.assertEqual((view["game"], view["picked"], view["gone"], view["at"], view["size"], view["spot"]), ("s0", "", "", None, 100, (24, 976, 300, 80)))
        view = self.app.set_popup_place("s1", [1, 0], 200)
        self.assertEqual((view["picked"], view["at"], view["size"], view["spot"]), ("s1", (1.0, 0.0), 200, (2904, 36, 900, 240)))
        self.assertEqual([self.app.cfg[k] for k in ("popup_screen", "popup_at", "popup_size")], ["s1", [1.0, 0.0], 200])
        self.step()
        self.assertEqual(some(self.window.rect), (2904, 36, 3804, 276))
        self.app.set_popup_place("s1", [0, 0], 100)              # (moved again while it's up: the new one instead)
        self.step()
        self.assertEqual(some(self.window.rect)[:2], (1956, 36))
        self.assertEqual(self.app.set_popup_place(None, "x", {})["spot"], (24, 976, 300, 80))
        self.assertEqual([self.app.cfg[k] for k in ("popup_screen", "popup_at", "popup_size")], ["", [], 100])

    @unittest.skipUnless(shutil.which("node") and (PAGE_TESTS / "node_modules" / "jsdom").is_dir(), "needs Node and jsdom (npm ci --prefix tests/page)")
    def test_the_tab_on_the_page(self) -> None:
        self.app.cfg.update(first_guide_done=True, features_picked=True)   # (their windows come first)
        self.screens = [(MAIN, 1.0), (RIGHT, 1.0)]
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "data.json"
            data.write_text(json.dumps({"state": self.app.get_state(True, True), "view": self.app.get_popup_place()}, default=str), encoding="utf-8")
            out = subprocess.run(["node", str(PAGE_TESTS / "messages.mjs"), str(ROOT / "app" / "ui" / "index.html"), str(data)],
                                 cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        saw = result["saw"]
        self.assertEqual((saw["off"], saw["on"], saw["after"]), ([True, True], [False, False], [True, "settings"]), "only there while messages are on")
        self.assertEqual(saw["screens"], [["1: 1920 × 1040, Geometry Dash", True], ["2: 1920 × 1040", False]])
        self.assertEqual((saw["name"], saw["big"]), ("1 · 1920 × 1040 · Geometry Dash", "2 · 1920 × 1040"))
        self.assertEqual(saw["message"], ["GD Quiet" + self.app.POPUP_SAMPLE] * 2)
        self.assertEqual(saw["lines"], [[True, True], [False, False], [True, True]])
        self.assertEqual((saw["follow"], saw["picked"]), (True, [[False, True], False, False]))
        self.assertEqual(saw["size"], "150%")
        self.assertEqual(saw["saved"][:5], [["s1", [], 100], ["s0", [], 100], ["s0", [0, 0], 100], ["s0", [0, 0], 150], ["", [0, 0], 150]])
        self.assertEqual((saw["saved"][5][0], saw["saved"][6]), ("", ["", [], 100]))   # (the arrow key: a step to the right of where it is)
        self.assertGreater(saw["saved"][5][1][0], 0)
        step = saw["presses"][0][1][0] - saw["saved"][5][1][0]
        self.assertEqual(len(saw["presses"]), 1, "quick presses are saved together")
        self.assertAlmostEqual(saw["presses"][0][1][0], 0.2, places=2, msg=str(step))   # (four steps of 0.05, from the left)
        self.assertEqual((saw["back"][0], saw["back"][1], len(saw["back"][2])), ("100%", "2 · 1920 × 1040", 1), "the tab goes on after the slider went back")
        self.assertEqual(saw["gone"], [False, False])
        self.assertEqual(saw["kept"], ["s1", "s1", ""], "a screen that's unplugged stays picked")
        self.assertEqual(saw["says"], ["game", "game", "other", "any", "game"])

    def test_the_pick_stays_on_this_pc(self) -> None:
        import backup

        self.app.set_popup_place("s1", [0.5, 0.5], 150)
        self.assertFalse({"popup_screen", "popup_at", "popup_size"} & set(backup.cloud_settings(self.app.cfg)))

    def test_without_game_memory_the_menus_are_only_just_after_a_level(self) -> None:
        self.app.watcher.in_level = None
        self.app.tell_player("Time for a break")
        # Seconds since the last %: still in the level, long enough to be a platformer level, or too late to read it all.
        for ago in (1.0, 30.0, 11.0):
            self.app._last_percent_seen_at = time.monotonic() - ago
            self.assertEqual(self.step(), [], ago)
        self.app._last_percent_seen_at = time.monotonic() - 4.0
        self.assertEqual(self.step(), ["Time for a break"])
        self.app._last_percent_seen_at = time.monotonic() - 13.0
        self.step()
        self.assertFalse(self.window.hwnd)

    def test_over_the_game_only_when_asked_and_right_after_you_die(self) -> None:
        self.app.tell_player("Time for a break")
        self.app.runs.started_at = time.monotonic()
        self.assertEqual(self.step(), [])
        self.on(popup_over_game=True)
        self.app.runs.started_at = time.monotonic() - 5.0
        self.assertEqual(self.step(), [])                        # (mid-run)
        self.app.runs.started_at = time.monotonic()
        self.assertEqual(self.step(), ["Time for a break"])
        self.app.runs.started_at = time.monotonic() - 5.0
        self.step()
        self.assertTrue(self.window.hwnd)                        # (once it's up it stays its few seconds)

    def test_never_over_a_platformer_level(self) -> None:
        # GD Quiet doesn't know it is one (the Platformer tab is off): it shows no %.
        self.on(popup_over_game=True)
        self.app._last_percent_seen_at = time.monotonic() - 10.0
        self.app.runs.started_at = time.monotonic()
        self.app.tell_player("Time for a break")
        self.assertEqual(self.step(), [])
        # Up in the menus, then a platformer level is opened: gone at once.
        self.app.watcher.in_level = False
        self.assertEqual(self.step(), ["Time for a break"])
        self.app.watcher.in_level = True
        self.step()
        self.assertFalse(self.window.hwnd)
        self.assertEqual([m["text"] for m in self.app._popup_waiting], ["Time for a break"])   # (not read yet: again later)

    def test_taken_away_by_a_level_and_shown_again_if_there_was_no_time_to_read_it(self) -> None:
        self.app.watcher.in_level = False
        self.app.tell_player("Read already")
        self.step()
        self.app._popup_up = (self.app._popup_up[0], time.monotonic() - 4.0)
        self.app.watcher.in_level = True
        self.step()
        self.assertEqual((self.window.hwnd, self.app._popup_waiting), (0, []))
        self.app.watcher.in_level = False
        self.app.tell_player("Only about now", quick=True)
        self.step()
        self.app.watcher.in_level = True
        self.step()
        self.assertEqual((self.window.hwnd, self.app._popup_waiting), (0, []))

    def test_what_waits(self) -> None:
        for i in range(8):
            self.app.tell_player(f"Milestone {i}")
        self.app.tell_player("Break: 30 minutes", kind="break")
        self.app.tell_player("Break: 45 minutes", kind="break")
        waiting = [m["text"] for m in self.app._popup_waiting]
        self.assertEqual((len(waiting), waiting[0], waiting[-1]), (6, "Milestone 3", "Break: 45 minutes"))   # (only the newest of a kind)
        # One that's only about right now goes after a few seconds, and the thread ends with nothing left.
        self.app._popup_waiting = []
        self.app.tell_player("Your notes: the wave", quick=True)
        self.app._popup_waiting[0]["until"] = time.monotonic() - 0.1
        with patch.object(popup, "PopupWindow", return_value=self.window):
            self.app._popup_run()
        self.assertEqual((self.window.said, self.app._popup_waiting, self.app._popup_thread), ([], [], None))

    def test_the_sound(self) -> None:
        """With friends' messages and reminders (calm), with all of them, or never. "Show one now" has it unless it's off."""
        heard: list = []
        self.app.watcher.in_level = False
        with patch.object(popup, "chime", lambda: heard.append(1)):
            for which, expected in (("friends", [0, 1, 1, 0]), ("all", [1, 1, 1, 0]), ("off", [0, 0, 0, 0]), ("", [0, 1, 1, 0])):
                self.on(popup_sound=which)
                got = []
                for say in (lambda: self.app.tell_player("Break time"), lambda: self.app.tell_player("Friend: hi", calm=True), self.app.popup_test,
                            lambda: self.app.set_popup_place("", [], 100)):   # (moved: only shown where it is now)
                    self.window.close()
                    self.app._popup_waiting = []
                    heard.clear()
                    say()
                    self.step()
                    self.assertTrue(self.window.hwnd)
                    got.append(len(heard))
                self.assertEqual(got, expected, which)
        self.app.set_setting("popup_sound", "loud")
        self.assertEqual(self.app.cfg["popup_sound"], "")

    def test_the_sound_itself(self) -> None:
        import io
        import wave

        with wave.open(io.BytesIO(popup._chime().raw)) as wav:
            frames = wav.readframes(wav.getnframes())
            self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()), (1, 2, 44100))
        samples = memoryview(frames).cast("h")
        self.assertTrue(0.3 < len(samples) / 44100 < 0.6)
        self.assertTrue(2000 < max(map(abs, samples)) < 9000, "soft, and heard")
        self.assertLess(abs(samples[0]) + abs(samples[-1]), 60, "no clicks")

    def test_off_and_private(self) -> None:
        self.on(popup_on=False)
        self.app.tell_player("Time for a break")
        self.assertEqual((self.app._popup_waiting, self.alerts), ([], ["Time for a break"]))
        self.on(popup_on=True)
        self.app.tell_player("Your notes: the wave", overlay=False)
        self.assertEqual(self.alerts, ["Time for a break"])      # (never on the stream)
        self.assertEqual([m["text"] for m in self.app._popup_waiting], ["Your notes: the wave"])

    def test_in_the_apps_language(self) -> None:
        self.on(language="es")
        with patch.object(app_popup.addons, "strings", return_value={"Best on {0}: {1}%": "Récord en {0}: {1} %"}):
            self.assertEqual(self.app.tell_player("Best on {0}: {1}%", "Bloodbath", 54), "Récord en Bloodbath: 54 %")
        table = json.loads((ROOT / "languages" / "es.json").read_text(encoding="utf-8"))
        with patch.object(app_popup.languages, "load_pack", return_value={"version": "1", "strings": app_popup.languages.clean_table(table)}):
            self.app.popup_test()
        self.assertTrue(self.app._popup_waiting[-1]["text"].startswith("Así se ven los mensajes"), self.app._popup_waiting[-1])
        self.assertEqual(self.app.tell_player("a\r\nb\tc" + "x" * 400)[:6], "a b cx")
        self.assertEqual(len(self.app._popup_waiting[-1]["text"]), popup.MAX_TEXT)
        self.assertEqual(self.app.tell_player("  \n "), "")


if __name__ == "__main__":
    unittest.main()
