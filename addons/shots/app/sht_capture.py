"""The Best screenshots add-on: a picture of Geometry Dash's window each time you get a new best
(and when you beat a level), saved in Pictures\\GD Quiet with the level and the % in its name.
Only the game's window is captured, and nothing is sent anywhere."""

from __future__ import annotations

import ctypes
import os
import re
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

from addon_kit import Worker, cfg
from diagnostics import log

KEEP = 6


def folder() -> Path:
    base = Path(os.environ.get("USERPROFILE") or Path.home()) / "Pictures"
    return base / "GD Quiet"


def file_name(level: str, pct: Any, when: float) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", level or "Geometry Dash").strip(" .")[:60] or "Geometry Dash"
    stamp = time.strftime("%Y-%m-%d %H.%M.%S", time.localtime(when))
    p = f" {pct:g}%" if isinstance(pct, (int, float)) else ""
    return f"{clean}{p} {stamp}.png"


def window_rect(hwnd: Any) -> Any:
    """A window's place on screen in real pixels: read per-monitor DPI aware (GD Quiet itself is
    only system aware, and a window on a monitor scaled differently came back scaled), without
    its drop shadow (DWM's frame bounds)."""
    u32 = ctypes.windll.user32
    old = None
    try:
        old = u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))   # (per monitor, v2)
    except (AttributeError, OSError):
        pass
    try:
        r = wintypes.RECT()
        try:
            if ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) == 0:   # (extended frame bounds)
                return r
        except (AttributeError, OSError):
            pass
        return r if u32.GetWindowRect(hwnd, ctypes.byref(r)) else None
    finally:
        if old:
            u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))


def game_window(process: str) -> tuple[int, int, int, int] | None:
    """The screen rectangle of the biggest visible window of `process` (Geometry Dash)."""
    import psutil

    u32 = ctypes.windll.user32
    found: list[tuple[int, tuple[int, int, int, int]]] = []
    proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd: Any, _lp: Any) -> bool:
        if not u32.IsWindowVisible(hwnd) or u32.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            if psutil.Process(pid.value).name().lower() != process:
                return True
        except Exception:
            return True
        r = window_rect(hwnd)
        if r is not None and r.right - r.left > 100 and r.bottom - r.top > 100:
            found.append(((r.right - r.left) * (r.bottom - r.top), (r.left, r.top, r.right, r.bottom)))
        return True

    u32.EnumWindows(proc_t(each), 0)
    return max(found)[1] if found else None


class Shots:
    PAGE_METHODS = ("state", "shots_open")

    def __init__(self, app: Any, worker: Worker) -> None:
        self.app = app
        self.worker = worker
        self.saved: list[str] = []
        self.message = ""

    def _level(self) -> str:
        try:
            return str(self.app._rule_values().get("level.name") or "")
        except Exception:
            return ""

    def capture(self, pct: Any) -> Path | None:
        target = str(cfg(self.app, "target_process")["target_process"] or "geometrydash.exe").lower()
        rect = game_window(target)
        if rect is None:
            self.message = "Geometry Dash's window wasn't found."
            return None
        try:
            from PIL import ImageGrab   # (packed with the app: addon_kit imports it)

            image = ImageGrab.grab(bbox=rect, all_screens=True)
            out = folder()
            out.mkdir(parents=True, exist_ok=True)
            path = out / file_name(self._level(), pct, time.time())
            image.save(path, "PNG")
        except Exception as exc:
            self.message = f"Couldn't save the picture: {exc}"
            log().info("Best screenshots: %s", exc)
            return None
        self.saved = ([path.name] + self.saved)[:KEEP]
        self.message = ""
        return path

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        c = cfg(self.app, "sht_on", "sht_complete")
        if not c["sht_on"]:
            return
        if event == "new_best" or (event == "level_complete" and c["sht_complete"] and params.get("full") is not False):
            pct = params.get("percent")
            self.worker.put(lambda: self.capture(pct))

    def shots_open(self) -> dict[str, Any]:
        out = folder()
        try:
            out.mkdir(parents=True, exist_ok=True)
            os.startfile(str(out))   # noqa: S606  (the page's "Open the folder")
        except Exception as exc:
            self.message = f"Couldn't open the folder: {exc}"
        return self.state()

    def state(self) -> dict[str, Any]:
        return {"folder": str(folder()), "saved": self.saved, "message": self.message}

    def close(self) -> None:
        self.worker.stop()


DEFAULTS: dict[str, Any] = {"sht_on": False, "sht_complete": True}
PROFILE_KEYS = ("sht_on",)


def make(app: Any) -> Shots:
    return Shots(app, Worker("GDQuiet-Shots"))
