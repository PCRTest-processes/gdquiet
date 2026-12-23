"""The Dim other screens add-on: while GD Quiet mutes (or for your whole time in a level), your
other monitors go dark, so nothing there pulls your eye; they come back when it ends.

The monitor Geometry Dash is on (the one in front when it starts) stays as it is. The dark is a
see-through black window over each other monitor that clicks go straight through, on its own
thread with its own Windows message loop."""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Any

from addon_kit import cfg
from diagnostics import log

WHEN = ("muted", "level")
WS_POPUP = 0x80000000
WS_EX = 0x00080000 | 0x00000020 | 0x00000008 | 0x00000080 | 0x08000000   # layered, click-through, on top, no taskbar, no focus
LWA_ALPHA = 0x2
SW_SHOWNOACTIVATE = 4
WM_CLOSE, WM_DESTROY, WM_QUIT = 0x0010, 0x0002, 0x0012
MONITOR_DEFAULTTONEAREST = 2
CLASS_NAME = "GDQuietDimmer"


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


def monitors() -> list[tuple[int, tuple[int, int, int, int]]]:
    """[(handle, (left, top, right, bottom))] of every monitor."""
    out: list[tuple[int, tuple[int, int, int, int]]] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), wintypes.LPARAM)

    def each(hmon: Any, _hdc: Any, rect: Any, _lp: Any) -> bool:
        r = rect.contents
        out.append((int(hmon or 0), (r.left, r.top, r.right, r.bottom)))
        return True

    ctypes.windll.user32.EnumDisplayMonitors(None, None, proc(each), 0)
    return out


def others(rects: list[tuple[int, tuple[int, int, int, int]]], keep: int) -> list[tuple[int, int, int, int]]:
    """The monitors to dim: all but `keep` (Geometry Dash's)."""
    return [r for h, r in rects if h != keep]


class _Session:
    """One time the screens are dimmed: its own thread, ended once (so a quick mute and unmute
    can't leave a dark window behind, whichever thread gets going first)."""

    def __init__(self) -> None:
        self.cancelled = False
        self.thread_id = 0

    def end(self) -> None:
        self.cancelled = True
        if self.thread_id:   # (its message loop is waiting: wake it to see it's over)
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)


# The window class's callback: made once and kept for as long as GD Quiet runs (the class is
# registered once, and keeps pointing at it: a callback made again for each dim was freed
# while the class still used it).
_WNDPROC_T = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_registered: list[Any] = []


def _wndproc(hwnd: Any, msg: int, wp: Any, lp: Any) -> int:
    u32 = ctypes.windll.user32
    if msg == WM_DESTROY:
        return 0
    return u32.DefWindowProcW(hwnd, msg, wp, lp)


_WNDPROC = _WNDPROC_T(_wndproc)


def _register_class() -> Any:
    """Registers the dark window's class (once), and gives the module handle."""
    u32, k32, g32 = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.gdi32
    u32.DefWindowProcW.restype = ctypes.c_ssize_t
    u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    hinst = k32.GetModuleHandleW(None)
    if not _registered:

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", _WNDPROC_T), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
                        ("lpszClassName", wintypes.LPCWSTR)]

        wc = WNDCLASSW(0, _WNDPROC, 0, 0, hinst, None, None, g32.CreateSolidBrush(0), None, CLASS_NAME)
        u32.RegisterClassW(ctypes.byref(wc))
        _registered.append(wc)
    return hinst


class Dimmer:
    PAGE_METHODS = ("state", "dim_test")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.dimmed = False
        self._session: _Session | None = None
        self._lock = threading.Lock()
        self.message = ""
        self._timer: threading.Timer | None = None

    def _settings(self) -> tuple[bool, str, int]:
        c = cfg(self.app, "dim_on", "dim_when", "dim_amount")
        when = c["dim_when"] if c["dim_when"] in WHEN else "muted"
        amount = int(max(10, min(95, int(c["dim_amount"] or 70))))
        return bool(c["dim_on"]), when, amount

    # ---- the dark windows ----

    def _run(self, session: "_Session", rects: list[tuple[int, int, int, int]], alpha: int) -> None:
        """One dim: its windows, and a message loop until hide() ends it (session.cancelled, or
        WM_QUIT to this thread)."""
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        session.thread_id = k32.GetCurrentThreadId()
        if session.cancelled:   # (hidden again before this thread got going)
            return
        hinst = _register_class()
        u32.CreateWindowExW.restype = wintypes.HWND
        windows = []
        for left, top, right, bottom in rects:
            hwnd = u32.CreateWindowExW(WS_EX, CLASS_NAME, "GD Quiet dim", WS_POPUP, left, top, right - left, bottom - top,
                                       None, None, hinst, None)
            if hwnd:
                u32.SetLayeredWindowAttributes(hwnd, 0, alpha, LWA_ALPHA)
                u32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                windows.append(hwnd)
        msg = wintypes.MSG()
        while not session.cancelled and u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))
        for hwnd in windows:
            u32.DestroyWindow(hwnd)

    def show(self) -> None:
        with self._lock:
            if self._session is not None:
                return
            _on, _when, amount = self._settings()
            try:
                u32 = ctypes.windll.user32
                keep = int(u32.MonitorFromWindow(u32.GetForegroundWindow(), MONITOR_DEFAULTTONEAREST) or 0)
                rects = others(monitors(), keep)
            except Exception as exc:
                self.message = f"Couldn't find your monitors: {exc}"
                return
            if not rects:
                self.message = "There's only one monitor: nothing to dim."
                return
            self._session = session = _Session()
            self.dimmed = True
            self.message = ""
            log().info("Dim other screens: %d monitor(s) dimmed", len(rects))
            threading.Thread(target=self._run, args=(session, rects, int(255 * amount / 100)), daemon=True, name="GDQuiet-Dim").start()

    def hide(self) -> None:
        with self._lock:
            session, self._session = self._session, None
            self.dimmed = False
        if session is not None:
            session.end()

    # ---- when ----

    def on_mute(self, muted: bool) -> None:
        on, when, _a = self._settings()
        if on and when == "muted" and muted:
            self.show()
        elif not muted and when == "muted":
            self.hide()

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        on, when, _a = self._settings()
        if when != "level":
            return
        if event == "level_starts" and on:
            self.show()
        elif event in ("level_ends", "game_closes"):
            self.hide()

    def tick(self) -> None:
        on, _w, _a = self._settings()
        if not on and self.dimmed:
            self.hide()

    def dim_test(self) -> dict[str, Any]:
        """The tab's "Try it": the other screens dark for 3 seconds."""
        self.show()
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(3.0, self.hide)
        self._timer.daemon = True
        self._timer.start()
        return self.state()

    def state(self) -> dict[str, Any]:
        try:
            count = len(monitors())
        except Exception:
            count = 0
        return {"monitors": count, "dimmed": self.dimmed, "message": self.message}

    def close(self) -> None:
        self.hide()


DEFAULTS: dict[str, Any] = {"dim_on": False, "dim_when": "muted", "dim_amount": 70}
CHOICES = {"dim_when": WHEN}
PROFILE_KEYS = ("dim_on",)


def make(app: Any) -> Dimmer:
    return Dimmer(app)
