"""The Best screenshots add-on: a picture of Geometry Dash's window each time you get a new best
(and when you beat a level), saved in Pictures\\GD Quiet with the level and the % in its name.
Only the game's window is captured, and nothing is sent anywhere."""

from __future__ import annotations

import ctypes
import os
import re
import threading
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
        self._seen: tuple[Any, float | None, float] = (None, None, 0.0)   # the attempt and % last seen, since when
        self._held: tuple[Any, float, Any] | None = None                  # (attempt, %, picture)
        self._held_at = 0.0
        self._watching = False
        self._thread: threading.Thread | None = None

    def _level(self) -> str:
        try:
            return str(self.app._rule_values().get("level.name") or "")
        except Exception:
            return ""

    # A best is only known once the next attempt has begun: a picture taken then showed that
    # one, at 0%. So past your best, a picture is held each time the % stops for a moment
    # (dying stops it), and the one from where the run ended is saved.

    POLL_S = 0.05
    STILL_S = 0.15        # the % hasn't moved for this long: you died (or paused)
    HOLD_GAP_S = 0.4      # at most one picture this often

    def _run_now(self) -> tuple[Any, float | None, bool]:
        """(which attempt, the % now, whether it's past the level's best)."""
        runs = self.app.runs
        with self.app.reading_lock:
            reading = self.app._latest_reading
        pct = getattr(reading, "percent", None) if reading is not None else None
        if pct is None or not runs._started or runs.completed:
            return None, None, False
        pct = float(pct)
        return (runs.level, runs.started_at), pct, 0 < self.app._run_best_before < pct

    def watch_step(self, now: float) -> None:
        """One look at the run (every POLL_S while in a level)."""
        run, pct, past = self._run_now()
        if (run, pct) != self._seen[:2]:
            self._seen = (run, pct, now)
            return
        if not past or now - self._seen[2] < self.STILL_S or now - self._held_at < self.HOLD_GAP_S:
            return
        if self._held is not None and self._held[:2] == (run, pct):
            return   # (this % already)
        self._held_at = now
        image = self._grab()
        if image is not None and self._run_now()[:2] == (run, pct):   # (still there: not the next attempt)
            self._held = (run, pct, image)

    def _watch(self) -> None:
        while self._watching:
            try:
                self.watch_step(time.monotonic())
            except Exception:
                log().exception("Best screenshots: watching the run failed")
                return
            time.sleep(self.POLL_S)

    def tick(self) -> None:
        wanted = bool(cfg(self.app, "sht_on")["sht_on"]) and bool(self.app._in_level_now())
        if wanted and not (self._thread is not None and self._thread.is_alive()):
            self._watching = True
            self._thread = threading.Thread(target=self._watch, daemon=True, name="GDQuiet-ShotsWatch")
            self._thread.start()
        elif not wanted and self._watching:
            self._watching = False
            self._held = None

    def _grab(self) -> Any:
        """The game's window as it is now, or None (self.message says why)."""
        target = str(cfg(self.app, "target_process")["target_process"] or "geometrydash.exe").lower()
        rect = game_window(target)
        if rect is None:
            self.message = "Geometry Dash's window wasn't found."
            return None
        try:
            from PIL import ImageGrab   # (packed with the app: addon_kit imports it)

            return ImageGrab.grab(bbox=rect, all_screens=True)
        except Exception as exc:
            self.message = f"Couldn't save the picture: {exc}"
            log().info("Best screenshots: %s", exc)
            return None

    def capture(self, pct: Any, image: Any = None) -> Path | None:
        """Save a picture: the one given, or the game as it is now."""
        image = self._grab() if image is None else image
        if image is None:
            return None
        try:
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
        pct = params.get("percent")
        if event == "new_best":
            held, self._held = self._held, None
            if held is None or not isinstance(pct, (int, float)) or abs(held[1] - float(pct)) > 1.0:
                self.message = "Missed the last best: the run was over too quickly to take its picture."
                log().info("Best screenshots: no picture held for %s%%", pct)
                return
            self.worker.put(lambda: self.capture(pct, held[2]))
        elif event == "level_complete" and c["sht_complete"] and params.get("full") is not False:
            self.worker.put(lambda: self.capture(pct))   # (the end screen is still up)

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
        self._watching = False
        self.worker.stop()


DEFAULTS: dict[str, Any] = {"sht_on": False, "sht_complete": True}
PROFILE_KEYS = ("sht_on",)


def make(app: Any) -> Shots:
    return Shots(app, Worker("GDQuiet-Shots"))
