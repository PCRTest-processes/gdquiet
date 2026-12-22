"""The Mini window add-on: a small window with the live %, muted or not, your best and
attempts, for a second monitor or a corner of the screen. GD Quiet's own window (never drawn
into the game): optionally always on top, and click-through (clicks go to what's under it).

Its page is ui/addons/mini/mini.html, which asks MiniApi for what to show ten times a second."""

from __future__ import annotations

import ctypes
import threading
from pathlib import Path
from typing import Any

from diagnostics import log
from addon_kit import cfg

TITLE = "GD Quiet mini"
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
LWA_ALPHA = 0x2


class MiniApi:
    """What the mini window's page may ask for (nothing else of GD Quiet)."""

    def __init__(self, app: Any) -> None:
        self._app = app

    def get_mini(self) -> dict[str, Any]:
        app = self._app
        live = app.get_live()
        values = app._rule_values()
        with app.cfg_lock:
            theme = app.cfg.get("theme") if app.cfg.get("theme") in ("dark", "light", "system") else "dark"
            watching = bool(app.cfg.get("watch_enabled", True))
        return {"percent": live.get("percent"), "platformer": live.get("platformer"), "muted": bool(app.current_want_mute),
                "watching": watching, "level": str(values.get("level.name") or ""), "best": values.get("level.best"),
                "attempts": values.get("level.attempts"), "mute_at": app._current_mute_pct(), "theme": theme}


class Mini:
    PAGE_METHODS = ("state",)

    def __init__(self, app: Any, page: Path) -> None:
        self.app = app
        self.page = page
        self.window: Any = None
        self.message = ""
        self._lock = threading.Lock()
        self._shown_with: tuple[bool, bool] | None = None

    def state(self) -> dict[str, Any]:
        return {"open": self.window is not None, "message": self.message}

    def sync(self) -> None:
        """Open while it's on (once GD Quiet's own window is up), closed while it's off;
        reopened when "on top" or "click-through" changes."""
        c = cfg(self.app, "lab_mini_on", "lab_mini_top", "lab_mini_through")
        want = bool(c["lab_mini_on"])
        how = (bool(c["lab_mini_top"]), bool(c["lab_mini_through"]))
        with self._lock:
            if self.window is not None and (not want or how != self._shown_with):
                self._close_locked()
            if want and self.window is None and self.app._gui_up.is_set():
                self._open_locked(*how)

    def _open_locked(self, top: bool, through: bool) -> None:
        if not self.page.is_file():
            self.message = "The mini window's page is missing from the beta add-on."
            return
        try:
            import webview

            self.window = webview.create_window(TITLE, url=str(self.page), js_api=MiniApi(self.app), width=250, height=104,
                                                resizable=False, frameless=True, easy_drag=True, on_top=top,
                                                focus=False, background_color="#16171a")
            self._shown_with = (top, through)
            if self.window is not None:
                window = self.window
                window.events.closed += lambda *_a: self._closed_outside(window)
            if through and self.window is not None:
                threading.Thread(target=self._click_through, daemon=True, name="GDQuiet-Mini").start()
        except Exception as exc:
            self.window = None
            self.message = f"The mini window couldn't open: {exc}"
            log().info("Mini window: %s", exc)

    def _click_through(self) -> None:
        window = self.window
        if window is None or not window.events.shown.wait(10):
            return
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, TITLE)
        if hwnd:
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT)
            user32.SetLayeredWindowAttributes(hwnd, 0, 235, LWA_ALPHA)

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
