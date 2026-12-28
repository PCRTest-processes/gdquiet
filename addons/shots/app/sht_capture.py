"""The Best screenshots add-on: a picture of Geometry Dash's window each time you get a new best
(and when you beat a level), saved in Pictures\\GD Quiet with the level and the % in its name.
Only the game's window is captured (not what's over it), and nothing is sent anywhere."""

from __future__ import annotations

import contextlib
import ctypes
import os
import re
import threading
import time
import uuid
from ctypes import wintypes
from pathlib import Path
from typing import Any, Iterator

from addon_kit import Worker, cfg
from diagnostics import log

KEEP = 6


def pictures() -> Path:
    """Windows' own Pictures folder: OneDrive keeps it somewhere else, and it can be moved."""
    try:
        which = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID("33E28130-4E1E-4676-835A-98395C3BC3BB").bytes_le)
        found = ctypes.c_void_p()
        shell32, ole32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        if shell32.SHGetKnownFolderPath(ctypes.byref(which), 0, None, ctypes.byref(found)) == 0 and found.value:
            path = ctypes.wstring_at(found.value)
            ole32.CoTaskMemFree(found)
            if path:
                return Path(path)
    except (AttributeError, OSError):
        pass
    return Path(os.environ.get("USERPROFILE") or Path.home()) / "Pictures"


def folder() -> Path:
    return pictures() / "GD Quiet"


def file_name(level: str, pct: Any, when: float) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", level or "Geometry Dash").strip(" .")[:60] or "Geometry Dash"
    stamp = time.strftime("%Y-%m-%d %H.%M.%S", time.localtime(when))
    p = f" {pct:g}%" if isinstance(pct, (int, float)) else ""
    return f"{clean}{p} {stamp}.png"


@contextlib.contextmanager
def real_pixels() -> Iterator[None]:
    """Per-monitor DPI aware in here: GD Quiet itself is only system aware, and a window on a
    monitor scaled differently came back scaled."""
    old = None
    try:
        set_to = ctypes.WinDLL("user32").SetThreadDpiAwarenessContext
        set_to.restype, set_to.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        old = set_to(ctypes.c_void_p(-4))   # (per monitor, v2)
    except (AttributeError, OSError):
        set_to = None
    try:
        yield
    finally:
        if set_to is not None and old:
            set_to(ctypes.c_void_p(old))


def inside(hwnd: Any) -> tuple[int, int, int, int] | None:
    """A window's inside, without its title bar and frame: (left, top, width, height) on the screen."""
    u32 = ctypes.windll.user32
    r, at = wintypes.RECT(), wintypes.POINT(0, 0)
    if not u32.GetClientRect(hwnd, ctypes.byref(r)) or not u32.ClientToScreen(hwnd, ctypes.byref(at)):
        return None
    return at.x, at.y, r.right, r.bottom


def shows_something(raw: bytes) -> bool:
    """Not all black (a window that couldn't be asked). Every 4th byte is no colour."""
    return any(b for i, b in enumerate(raw[::997]) if i * 997 % 4 != 3)


def grab(hwnd: Any) -> tuple[int, int, bytes] | None:
    """What a window shows, as (width, height, its raw pixels). Asked of the window itself, so nothing
    that's over it is in the picture; from the screen if it doesn't answer. (Measured: Geometry Dash
    doesn't drop a frame for it. Pillow's own grab copied every screen whole, and held up the rest
    of GD Quiet meanwhile.)"""
    u32, g32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    p, i = ctypes.c_void_p, ctypes.c_int
    u32.GetDC.restype, u32.GetDC.argtypes, u32.ReleaseDC.argtypes = p, [p], [p, p]
    u32.PrintWindow.argtypes = [p, p, wintypes.UINT]
    g32.CreateCompatibleDC.restype, g32.CreateCompatibleDC.argtypes = p, [p]
    g32.CreateCompatibleBitmap.restype, g32.CreateCompatibleBitmap.argtypes = p, [p, i, i]
    g32.SelectObject.restype, g32.SelectObject.argtypes = p, [p, p]
    g32.BitBlt.argtypes = [p, i, i, i, i, p, i, i, wintypes.DWORD]
    g32.GetDIBits.argtypes = [p, p, wintypes.UINT, wintypes.UINT, p, p, wintypes.UINT]
    g32.DeleteObject.argtypes = g32.DeleteDC.argtypes = [p]
    with real_pixels():
        where = inside(hwnd)
        if where is None or where[2] < 100 or where[3] < 100:
            return None
        left, top, w, h = where
        screen = u32.GetDC(None)
        mem = g32.CreateCompatibleDC(screen)
        bitmap = g32.CreateCompatibleBitmap(screen, w, h)
        old = g32.SelectObject(mem, bitmap)
        try:
            for from_screen in (False, True):
                if from_screen:
                    ok = g32.BitBlt(mem, 0, 0, w, h, screen, left, top, 0x00CC0020)
                else:
                    ok = u32.PrintWindow(hwnd, mem, 0x1 | 0x2)   # (its inside, as it was last drawn)
                head = (ctypes.c_uint32 * 10)(40, w, 2**32 - h, 1 | 32 << 16)   # (32 bits, top row first)
                raw = ctypes.create_string_buffer(w * h * 4)
                if ok and g32.GetDIBits(mem, bitmap, 0, h, raw, head, 0) and shows_something(raw.raw):
                    return w, h, raw.raw
            return None
        finally:
            g32.SelectObject(mem, old)
            g32.DeleteObject(bitmap)
            g32.DeleteDC(mem)
            u32.ReleaseDC(None, screen)


def game_window(process: str) -> int | None:
    """The biggest visible window of `process` (Geometry Dash)."""
    import psutil

    u32 = ctypes.windll.user32
    found: list[tuple[int, int]] = []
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
        r = inside(hwnd)
        if r is not None and r[2] > 100 and r[3] > 100:
            found.append((r[2] * r[3], int(hwnd)))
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
        self._new: tuple[tuple[Any, float, Any], float] | None = None     # the newest, not sure yet, and when it was taken
        self._held_at = 0.0
        self._watching = False
        self._thread: threading.Thread | None = None

    def _level(self) -> str:
        try:
            return str(self.app._rule_values().get("level.name") or "")
        except Exception:
            return ""

    # A best is only known once the next attempt has begun: a picture taken then showed that
    # one, at 0%. So past your best, a picture is held whenever the % stands still for a moment
    # (dying stops it), and a newer one every time it's still there a bit later: Geometry Dash
    # shows whole %s, which stand still for a second while you play too. After you die it waits
    # half a second or more, so the last one is from there, and that's the one saved.

    POLL_S = 0.05
    STILL_S = 0.15        # the % hasn't moved for this long: you may have died
    HOLD_GAP_S = 0.35     # a newer picture this often while it stays
    SURE_S = 0.1          # ...held once the attempt is still the same this much later
    PAUSED_S, PAUSED_GAP_S = 15.0, 3.0   # no % takes this long: the game is paused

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
            self._seen, self._new = (run, pct, now), None   # (one taken just now may be of the next attempt)
            return
        if self._new is not None and now - self._new[1] >= self.SURE_S:
            self._held, self._new = self._new[0], None
        still = now - self._seen[2]
        if not past or pct is None or still < self.STILL_S or now - self._held_at < (self.HOLD_GAP_S if still < self.PAUSED_S else self.PAUSED_GAP_S):
            return
        self._held_at = now
        image = self._grab()
        if image is not None:
            self._new = (run, pct, image), time.monotonic()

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
            self._held = self._new = None

    def _grab(self) -> tuple[int, int, bytes] | None:
        """The game's window as it is now, or None (self.message says why)."""
        target = str(cfg(self.app, "target_process")["target_process"] or "geometrydash.exe").lower()
        hwnd = game_window(target)
        if hwnd is None:
            self.message = "Geometry Dash's window wasn't found."
            return None
        try:
            image = grab(hwnd)
        except Exception as exc:
            self.message = f"Couldn't save the picture: {exc}"
            log().info("Best screenshots: %s", exc)
            return None
        if image is None:
            self.message = "Geometry Dash's window couldn't be captured."
        return image

    def capture(self, pct: Any, image: Any = None) -> Path | None:
        """Save a picture: the one given, or the game as it is now."""
        image = self._grab() if image is None else image
        if image is None:
            return None
        try:
            from PIL import Image

            out = folder()
            out.mkdir(parents=True, exist_ok=True)
            path = out / file_name(self._level(), pct, time.time())
            w, h, raw = image
            Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", 0, 1).save(path, "PNG")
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
