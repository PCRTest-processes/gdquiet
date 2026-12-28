"""The Mini window add-on: a small window with the live %, muted or not, your best and
attempts, for a second monitor or a corner of the screen. GD Quiet's own window (never drawn
into the game): optionally always on top, and click-through (clicks go to what's under it).

A full-screen Geometry Dash is "always on top" itself, and goes over it each time it's clicked: it's
put back on top every couple of seconds. Not in platformer levels, where it goes behind the game (on
another screen it stays): the program list for Pemonlist, TPL and AREDL's platformer records doesn't
allow "any visual overlaying software". GD Quiet can't always tell that a level is one, but it never
shows a %: over the game it only stays while there's a %, or in the menus.

Its page is ui/addons/mini/mini.html, which asks MiniApi for what to show ten times a second."""

from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

from diagnostics import log
from addon_kit import cfg, data_file, load_json, save_json

TITLE = "GD Quiet mini"
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
LWA_ALPHA = 0x2


def own_window() -> int:
    """The mini window (this GD Quiet's own), or 0."""
    u32 = ctypes.WinDLL("user32")
    u32.FindWindowExW.restype = wintypes.HWND
    u32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    hwnd = None
    while hwnd := u32.FindWindowExW(None, hwnd, None, TITLE):
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        if pid.value == os.getpid():
            return int(hwnd)
    return 0


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    r = wintypes.RECT()
    ok = hwnd and ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom) if ok else None


def place(hwnd: int, after: int, at: tuple[int, int], how: int) -> None:
    """Windows' SetWindowPos, without changing its size."""
    set_pos = ctypes.WinDLL("user32").SetWindowPos
    set_pos.argtypes = [wintypes.HWND, ctypes.c_void_p] + [ctypes.c_int] * 4 + [wintypes.UINT]
    set_pos(hwnd, ctypes.c_void_p(after), at[0], at[1], 0, 0, how)


class MiniApi:
    """What the mini window's page may ask for (nothing else of GD Quiet)."""

    WORDS = ("Watching", "Muted", "Paused", "Not in a level", "Best {0}%", "{0} att")

    def __init__(self, app: Any) -> None:
        self._app = app
        self._words: tuple[Any, dict[str, str]] = (None, {})

    def _in_language(self) -> dict[str, str]:
        """Its few words in the app's language (GD Quiet 8.8.5 and up)."""
        lang = self._app.cfg.get("language")
        if self._words[0] != lang:
            say = getattr(self._app, "in_language", None)
            self._words = (lang, {w: say(w) for w in self.WORDS} if callable(say) else {})
        return self._words[1]

    def get_mini(self) -> dict[str, Any]:
        app = self._app
        live = app.get_live()
        values = app._rule_values()
        with app.cfg_lock:
            theme = app.cfg.get("theme") if app.cfg.get("theme") in ("dark", "light", "system") else "dark"
            watching = bool(app.cfg.get("watch_enabled", True))
        return {"percent": live.get("percent"), "platformer": live.get("platformer"), "muted": bool(app.current_want_mute),
                "watching": watching, "level": str(values.get("level.name") or ""), "best": values.get("level.best"),
                "attempts": values.get("level.attempts"), "mute_at": app._current_mute_pct(), "theme": theme, "words": self._in_language()}


class Mini:
    PAGE_METHODS = ("state",)
    NO_PERCENT_S = 4.0   # the game in front this long without a %: its menus, or a platformer level

    def __init__(self, app: Any, page: Path) -> None:
        self.app = app
        self.page = page
        self.window: Any = None
        self.message = ""
        self._lock = threading.Lock()
        self._shown_with: tuple[bool, bool] | None = None
        self.path = data_file(app, "mini")
        at = load_json(self.path, {})
        self._at: tuple[int, int] | None = (at["x"], at["y"]) if all(type(at.get(k)) is int for k in ("x", "y")) else None
        self._settled = False   # (it's where it was left: from now on, where it is is remembered)

    def state(self) -> dict[str, Any]:
        return {"open": self.window is not None, "message": self.message}

    def sync(self) -> None:
        """Open while it's on (once GD Quiet's own window is up), closed while it's off;
        reopened when "on top" or "click-through" changes. A new window comes to the front, and
        Geometry Dash in full screen minimizes then: it waits until the game isn't in front."""
        c = cfg(self.app, "lab_mini_on", "lab_mini_top", "lab_mini_through")
        want = bool(c["lab_mini_on"])
        how = (bool(c["lab_mini_top"]), bool(c["lab_mini_through"]))
        with self._lock:
            if self.window is not None and (not want or how != self._shown_with):
                self._close_locked()
            if want and self.window is None and self.app._gui_up.is_set() and not self.app._game_in_front():
                self._open_locked(*how)

    def _open_locked(self, top: bool, through: bool) -> None:
        if not self.page.is_file():
            self.message = "The mini window's page is missing from the add-on."
            return
        try:
            import webview

            # (Its page as it is, not where it is: GD Quiet's window only opens pages of its own folder.)
            before = ctypes.windll.user32.GetForegroundWindow()
            self.window = webview.create_window(TITLE, html=self.page.read_text(encoding="utf-8"), js_api=MiniApi(self.app), width=250, height=104,
                                                resizable=False, frameless=True, easy_drag=True, on_top=top,
                                                focus=False, background_color="#16171a")
            self._shown_with = (top, through)
            self._settled = False
            self.message = ""
            if self.window is not None:
                window = self.window
                window.events.closed += lambda *_a: self._closed_outside(window)
                threading.Thread(target=self._settle, args=(window, through, before), daemon=True, name="GDQuiet-Mini").start()
        except Exception as exc:
            self.window = None
            self.message = f"The mini window couldn't open: {exc}"
            log().info("Mini window: %s", exc)

    def _settle(self, window: Any, through: bool, before: int) -> None:
        """Once it's up: the window that was in front is again, and it's back where you left it (if that
        screen is still there), click-through if you want that."""
        if not window.events.shown.wait(10):
            return
        user32 = ctypes.windll.user32
        hwnd = own_window()
        if not hwnd or self.window is not window:
            return
        time.sleep(0.2)   # (its page takes the keyboard just after it's shown)
        if before and user32.GetForegroundWindow() == hwnd:
            user32.SetForegroundWindow(before)
        if self._at is not None and user32.MonitorFromPoint(wintypes.POINT(self._at[0] + 125, self._at[1] + 52), 0):
            place(hwnd, 0, self._at, 0x1 | 0x4 | 0x10)   # (as big as it is, not in front)
        if through:
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT)
            user32.SetLayeredWindowAttributes(hwnd, 0, 235, LWA_ALPHA)
        self._settled = True

    def _closed_outside(self, window: Any) -> None:
        """Closed by you (Alt+F4, the taskbar), not by GD Quiet: the setting goes off with it,
        so the tab says so and turning it on opens it again."""
        with self._lock:
            if self.window is not window:
                return   # (GD Quiet closed it itself)
            self.window = None
        with self.app.cfg_lock:
            self.app.cfg["lab_mini_on"] = False
        self.app._save_cfg()

    def _close_locked(self) -> None:
        window, self.window = self.window, None
        if window is not None:
            try:
                window.destroy()
            except Exception:
                pass

    def tick(self) -> None:
        self.sync()
        self._keep_on_top()
        self._remember_place()

    def _keep_on_top(self) -> None:
        if self.window is None or self._shown_with is None or not self._shown_with[0]:
            return
        hwnd = own_window()
        if hwnd:
            after = -1 if self._may_be_over_the_game() or not self._is_over_the_game(hwnd) else ctypes.windll.user32.GetForegroundWindow() or 1
            place(hwnd, after, (0, 0), 0x1 | 0x2 | 0x10 | 0x4000)   # (where it is, as big as it is, not in front, no waiting for it)

    def _may_be_over_the_game(self) -> bool:
        app = self.app
        if not app._game_in_front() or getattr(getattr(app, "watcher", None), "in_level", None) is False:
            return True
        seen = getattr(app, "_last_percent_seen_at", None)
        return seen is not None and time.monotonic() - seen < self.NO_PERCENT_S and not app.get_live().get("platformer")

    def _is_over_the_game(self, hwnd: int) -> bool:
        from screen_reader import find_window_client_rect

        mine, game = window_rect(hwnd), find_window_client_rect(str(cfg(self.app, "target_process")["target_process"] or "geometrydash.exe"))
        return (mine is not None and game is not None and mine[0] < game[0] + game[2] and game[0] < mine[2]
                and mine[1] < game[1] + game[3] and game[1] < mine[3])

    def _remember_place(self) -> None:
        r = window_rect(own_window()) if self.window is not None and self._settled else None
        if r is None or r[0] <= -32000:   # (minimized)
            return
        if r[:2] != self._at:
            self._at = r[:2]
            save_json(self.path, {"x": r[0], "y": r[1]})

    def close(self) -> None:
        with self._lock:
            self._close_locked()


DEFAULTS: dict[str, Any] = {"lab_mini_on": False, "lab_mini_top": True, "lab_mini_through": False}
PROFILE_KEYS = ("lab_mini_on",)


def make(app: Any) -> Mini:
    import addons

    page = next((Path(e["ui"]) / "mini.html" for e in addons.loaded if e["id"] == "mini"),
                Path(__file__).resolve().parent.parent / "ui" / "mini.html")
    return Mini(app, page)
