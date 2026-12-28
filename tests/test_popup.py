"""Messages while you play (popup.py, app_popup.py): where they go, when they wait, and never
over a platformer level. The game, the screens and the window are stand-ins here; the real
window is only opened on a desktop nobody sees."""

from __future__ import annotations

import ctypes
import json
import os
import sys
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

MAIN, RIGHT, FAR = (0, 0, 1920, 1040), (1920, 0, 3840, 1040), (3840, 0, 5760, 1040)   # (screens, without the taskbar)
GAME = (0, 0, 1920, 1080)                                                              # (full screen on the main one)


def size(scale: float) -> tuple[int, int]:
    return round(300 * scale), round(80 * scale)


class PlaceTests(unittest.TestCase):
    def test_without_the_game_bottom_right_of_the_main_screen(self) -> None:
        self.assertEqual(popup.place([(MAIN, 1.0), (RIGHT, 1.0)], None, False, size), (1596, 936, 300, 80, 1.0))
        self.assertIsNone(popup.place([], None, True, size))

    def test_on_the_nearest_screen_without_the_game(self) -> None:
        self.assertEqual(popup.place([(MAIN, 1.0), (FAR, 1.0), (RIGHT, 1.0)], GAME, False, size), (1944, 936, 300, 80, 1.0))
        self.assertEqual(popup.place([(MAIN, 1.0), (RIGHT, 1.5)], GAME, True, size), (1956, 884, 450, 120, 1.5))   # (that screen's scaling)
        self.assertEqual(popup.place([(MAIN, 1.0), (RIGHT, 1.0)], (1920, 0, 3840, 1080), False, size), (1596, 936, 300, 80, 1.0))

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

    def test_long_enough_to_read(self) -> None:
        self.assertEqual((popup.seconds_for("Hi"), popup.seconds_for("x" * 100), popup.seconds_for("x" * 260)), (5.0, 8.5, 12.0))
        with popup.per_monitor():
            self.assertTrue(popup.screens())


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
                  patch.object(popup, "measure", side_effect=lambda _text, scale: size(scale)), patch.object(popup, "screens", side_effect=lambda: self.screens)):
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

    def test_on_another_screen_right_away_and_it_stays(self) -> None:
        self.screens = [(MAIN, 1.0), (RIGHT, 1.0)]
        self.app.tell_player("Time for a break")
        self.assertEqual(self.step(), ["Time for a break"])
        self.assertEqual(some(self.window.rect)[0], 1944)
        self.step()
        self.assertTrue(self.window.hwnd)                        # (still in a level: it isn't over the game)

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
