"""GD Quiet's own small message window: a break reminder, your note for the level, a warm-up step...

Windows keeps its notifications away from a full-screen game, and the OBS overlay is only on the
stream: whoever plays never saw those messages. This is a plain window of GD Quiet's. It's never
drawn into the game, never takes the focus, a click or a key, and goes away by itself.

Where it goes is place(): on a screen without Geometry Dash (in the corner nearest to it), or beside
the game's window. Over the game only when it's told it may: app_popup.py decides that.

PopupWindow is used from one thread, which also has to pump() it. Sizes are for 100% scaling, and
the screens are looked at per monitor, so it's sharp on each."""

from __future__ import annotations

import contextlib
import ctypes
import functools
import logging
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable, Iterator

# (Nothing of GD Quiet's own is imported: GD Quiet Watcher shows messages with this too.)
log = functools.partial(logging.getLogger, "gdquiet")   # diagnostics.LOG_NAME's
ICON_FILE = Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent) / "assets" / "gdquiet.ico"

Rect = tuple[int, int, int, int]                    # left, top, right, bottom
Spot = tuple[int, int, int, int, float]             # x, y, width, height, the screen's scaling

WIDTH = 380            # the widest it gets
PAD, BAR, GAP, EDGE, ICON = 14, 3, 6, 24, 16
NAME, NAME_PX, TEXT_PX = "GD Quiet", 12, 15
BACK, LINE, MARK, DIM, TEXT = 0x1C1A19, 0x413A37, 0x99852A, 0xA29A98, 0xECEAE9   # (0xBBGGRR)
MAX_TEXT = 260
CLASS_NAME = "GDQuietPopup"

WS_POPUP = 0x80000000
WS_EX = 0x00080000 | 0x00000020 | 0x00000008 | 0x00000080 | 0x08000000   # layered, click-through, on top, no taskbar, no focus
DT = 0x10 | 0x800                                                        # words wrap, "&" is just a letter
WM_DESTROY, WM_PAINT, WM_ERASEBKGND = 0x0002, 0x000F, 0x0014


def seconds_for(text: str) -> float:
    """How long it stays: long enough to read, never more than 12 seconds."""
    return min(12.0, max(5.0, 2.5 + 0.06 * len(text)))


# ---- where it goes ----

def meets(a: Rect, b: Rect) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def place(screens: list[tuple[Rect, float]], game: Rect | None, over: bool, measure: Callable[[float], tuple[int, int]]) -> Spot | None:
    """The spot for it, or None if there's only room over the game and it may not go there.

    `screens`: each one's rectangle without the taskbar and its scaling, the main one first. `game`:
    the game's window (None: not open, or minimized). `measure(scaling)` gives its width and height."""
    if not screens:
        return None

    def corner(inside: Rect, scale: float, right: bool) -> Spot:
        w, h = measure(scale)
        edge = round(EDGE * scale)
        return (inside[2] - edge - w if right else inside[0] + edge, inside[3] - edge - h, w, h, scale)

    if game is None:
        return corner(*screens[0], True)
    middle = (game[0] + game[2]) / 2, (game[1] + game[3]) / 2

    def away(s: Rect) -> float:
        return ((s[0] + s[2]) / 2 - middle[0]) ** 2 + ((s[1] + s[3]) / 2 - middle[1]) ** 2

    free = [(s, k) for s, k in screens if not meets(s, game)]
    if free:
        s, k = min(free, key=lambda one: away(one[0]))
        return corner(s, k, right=middle[0] > (s[0] + s[2]) / 2)
    for s, k in screens:   # (a game in a window: beside it)
        for right in (True, False):
            spot = corner(s, k, right)
            if not meets((spot[0], spot[1], spot[0] + spot[2], spot[1] + spot[3]), game):
                return spot
    # Bottom left: what's there has been played already, and the ground is under it.
    return corner(game, min(screens, key=lambda one: away(one[0]))[1], False) if over else None


# ---- Windows ----

class _RECT(ctypes.Structure):
    _fields_ = [("l", wintypes.LONG), ("t", wintypes.LONG), ("r", wintypes.LONG), ("b", wintypes.LONG)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("all", _RECT), ("work", _RECT), ("flags", wintypes.DWORD)]


class _PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wintypes.HDC), ("erase", wintypes.BOOL), ("paint", _RECT), ("a", wintypes.BOOL), ("b", wintypes.BOOL),
                ("c", ctypes.c_byte * 32)]


_WNDPROC_T = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_ENUM_T = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(_RECT), wintypes.LPARAM)


class _WNDCLASS(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("proc", _WNDPROC_T), ("a", ctypes.c_int), ("b", ctypes.c_int), ("module", wintypes.HINSTANCE),
                ("icon", wintypes.HICON), ("cursor", wintypes.HANDLE), ("brush", wintypes.HBRUSH), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]


@functools.lru_cache(maxsize=None)
def _dlls() -> tuple[Any, Any, Any]:
    """user32, gdi32 and kernel32 with the types set, on copies of this file's own (ctypes.windll's
    are shared by the whole app)."""
    u, g, k = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("kernel32")
    p, i, w = ctypes.c_void_p, ctypes.c_int, wintypes
    for fn, res, args in (
        (u.CreateWindowExW, w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, i, i, i, i, p, p, p, p]),
        (u.DefWindowProcW, ctypes.c_ssize_t, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]), (u.DestroyWindow, w.BOOL, [w.HWND]), (u.IsWindow, w.BOOL, [w.HWND]),
        (u.SetWindowPos, w.BOOL, [w.HWND, p, i, i, i, i, w.UINT]), (u.SetLayeredWindowAttributes, w.BOOL, [w.HWND, w.DWORD, w.BYTE, w.DWORD]),
        (u.PeekMessageW, w.BOOL, [p, p, w.UINT, w.UINT, w.UINT]), (u.DispatchMessageW, ctypes.c_ssize_t, [p]),
        (u.BeginPaint, w.HDC, [w.HWND, p]), (u.EndPaint, w.BOOL, [w.HWND, p]), (u.GetDC, w.HDC, [w.HWND]), (u.ReleaseDC, i, [w.HWND, w.HDC]),
        (u.DrawTextW, i, [w.HDC, w.LPCWSTR, i, p, w.UINT]), (u.FillRect, i, [w.HDC, p, w.HBRUSH]), (u.FrameRect, i, [w.HDC, p, w.HBRUSH]),
        (u.LoadImageW, w.HANDLE, [p, w.LPCWSTR, w.UINT, i, i, w.UINT]), (u.DestroyIcon, w.BOOL, [w.HICON]),
        (u.DrawIconEx, w.BOOL, [w.HDC, i, i, w.HICON, i, i, w.UINT, p, w.UINT]), (u.RegisterClassW, w.ATOM, [p]),
        (u.EnumDisplayMonitors, w.BOOL, [p, p, _ENUM_T, w.LPARAM]), (u.GetMonitorInfoW, w.BOOL, [w.HMONITOR, p]),
        (g.CreateFontW, w.HFONT, [i] * 5 + [w.DWORD] * 8 + [w.LPCWSTR]), (g.CreateSolidBrush, w.HBRUSH, [w.DWORD]), (g.SelectObject, w.HGDIOBJ, [w.HDC, w.HGDIOBJ]),
        (g.DeleteObject, w.BOOL, [w.HGDIOBJ]), (g.SetTextColor, w.DWORD, [w.HDC, w.DWORD]), (g.SetBkMode, i, [w.HDC, i]),
        (k.GetModuleHandleW, w.HMODULE, [w.LPCWSTR]),
    ):
        fn.restype, fn.argtypes = res, args
    return u, g, k


@contextlib.contextmanager
def per_monitor() -> Iterator[None]:
    """Real pixels on every screen, for what's done in here: GD Quiet itself only goes by the main
    screen's scaling (older Windows without this: that's what's used here too)."""
    old = None
    try:
        set_to = ctypes.WinDLL("user32").SetThreadDpiAwarenessContext
        set_to.restype, set_to.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        old = set_to(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        set_to = None
    try:
        yield
    finally:
        if set_to is not None and old:
            set_to(ctypes.c_void_p(old))


def screens() -> list[tuple[Rect, float]]:
    """Every screen without its taskbar, and its scaling: the main one first. Inside per_monitor()."""
    u = _dlls()[0]
    out: list[tuple[bool, Rect, float]] = []

    def each(monitor: Any, _dc: Any, _rect: Any, _l: Any) -> bool:
        info = _MONITORINFO(size=ctypes.sizeof(_MONITORINFO))
        if u.GetMonitorInfoW(monitor, ctypes.byref(info)):
            x, y = wintypes.UINT(96), wintypes.UINT(96)
            with contextlib.suppress(AttributeError, OSError):
                ctypes.WinDLL("shcore").GetDpiForMonitor(wintypes.HMONITOR(monitor), 0, ctypes.byref(x), ctypes.byref(y))
            r = info.work
            out.append((not info.flags & 1, (r.l, r.t, r.r, r.b), (x.value or 96) / 96))
        return True

    u.EnumDisplayMonitors(None, None, _ENUM_T(each), 0)
    return [(rect, scale) for _other, rect, scale in sorted(out, key=lambda s: s[0])]


@contextlib.contextmanager
def _fonts(scale: float) -> Iterator[tuple[Any, Any]]:
    """(the name's, the message's)."""
    g = _dlls()[1]
    made = [g.CreateFontW(-round(px * scale), 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI") for px, weight in ((NAME_PX, 600), (TEXT_PX, 400))]
    try:
        yield made[0], made[1]
    finally:
        for font in made:
            g.DeleteObject(font)


def _wrapped(dc: Any, font: Any, text: str, width: int) -> tuple[int, int]:
    """(width, height) of `text` in lines of at most `width`."""
    u, g, _k = _dlls()
    old = g.SelectObject(dc, font)
    r = _RECT(0, 0, width, 0)
    u.DrawTextW(dc, text, -1, ctypes.byref(r), DT | 0x400)   # (only measured)
    g.SelectObject(dc, old)
    return r.r, r.b


def measure(text: str, scale: float) -> tuple[int, int]:
    """Its width and height for `text`."""
    u = _dlls()[0]
    dc = u.GetDC(None)
    try:
        with _fonts(scale) as (name, font):
            side = round((BAR + 2 * PAD) * scale)
            w, h = _wrapped(dc, font, text, round(WIDTH * scale) - side)
            nw, nh = _wrapped(dc, name, NAME, round(WIDTH * scale))
            top = max(nh, round(ICON * scale))
            return max(w, nw + round((ICON + GAP) * scale)) + side, h + top + round((GAP + 2 * PAD - 4) * scale)
    finally:
        u.ReleaseDC(None, dc)


def draw(dc: Any, text: str, w: int, h: int, scale: float) -> None:
    """The message as it looks: flat, a thin line around it, a bar in GD Quiet's colour at the side."""
    u, g, _k = _dlls()

    def px(n: float) -> int:
        return round(n * scale)

    def fill(rect: tuple[int, int, int, int], colour: int, frame: bool = False) -> None:
        brush = g.CreateSolidBrush(colour)
        (u.FrameRect if frame else u.FillRect)(dc, ctypes.byref(_RECT(*rect)), brush)
        g.DeleteObject(brush)

    fill((0, 0, w, h), BACK)
    fill((0, 0, w, h), LINE, frame=True)
    fill((0, 0, px(BAR), h), MARK)
    left, top = px(BAR + PAD), px(PAD - 2)
    icon = u.LoadImageW(None, str(ICON_FILE), 1, px(ICON), px(ICON), 0x10)
    if icon:
        u.DrawIconEx(dc, left, top, icon, px(ICON), px(ICON), 0, None, 3)
        u.DestroyIcon(icon)
    g.SetBkMode(dc, 1)
    with _fonts(scale) as (name, font):
        nh = _wrapped(dc, name, NAME, w)[1]
        row = max(nh, px(ICON))
        for what, f, colour, rect in ((NAME, name, DIM, (left + (px(ICON + GAP) if icon else 0), top + (row - nh) // 2, w, h)),
                                      (text, font, TEXT, (left, top + row + px(GAP), w - px(PAD), h))):
            old = g.SelectObject(dc, f)
            g.SetTextColor(dc, colour)
            u.DrawTextW(dc, what, -1, ctypes.byref(_RECT(*rect)), DT)
            g.SelectObject(dc, old)


_said: dict[int, tuple[str, int, int, float]] = {}   # window -> what's drawn in it


def _wndproc(hwnd: Any, msg: int, wp: Any, lp: Any) -> int:
    u = _dlls()[0]
    if msg == WM_PAINT and hwnd in _said:
        ps = _PAINTSTRUCT()
        dc = u.BeginPaint(hwnd, ctypes.byref(ps))
        try:
            draw(dc, *_said[hwnd])
        except Exception as exc:   # (never out of a window's own function)
            log().info("Message window: couldn't draw: %s", exc)
        u.EndPaint(hwnd, ctypes.byref(ps))
        return 0
    if msg == WM_ERASEBKGND:
        return 1
    if msg == WM_DESTROY:
        _said.pop(hwnd, None)
        return 0
    return u.DefWindowProcW(hwnd, msg, wp, lp)


_PROC = _WNDPROC_T(_wndproc)   # (kept for as long as GD Quiet runs: Windows keeps pointing at it)


@functools.lru_cache(maxsize=None)
def _registered() -> Any:
    u, _g, k = _dlls()
    module = k.GetModuleHandleW(None)
    kept = _WNDCLASS(proc=_PROC, module=module, name=CLASS_NAME)
    u.RegisterClassW(ctypes.byref(kept))
    return module


class PopupWindow:
    """One message at a time. `rect` is where it is while it's up."""

    def __init__(self) -> None:
        self.hwnd = 0
        self.rect: Rect | None = None
        self._until = 0.0

    def open(self, text: str, spot: Spot, seconds: float | None = None) -> bool:
        self.close()
        x, y, w, h, scale = spot
        u = _dlls()[0]
        with per_monitor():
            hwnd = u.CreateWindowExW(WS_EX, CLASS_NAME, "GD Quiet message", WS_POPUP, x, y, w, h, None, None, _registered(), None)
            if not hwnd:
                return False
            self.hwnd, self.rect = int(hwnd), (x, y, x + w, y + h)
            _said[self.hwnd] = (text, w, h, scale)
            u.SetLayeredWindowAttributes(hwnd, 0, 255, 2)
            # On top each time it's shown: a full-screen game is "always on top" itself. Never in front.
            u.SetWindowPos(hwnd, ctypes.c_void_p(-1), x, y, w, h, 0x10 | 0x40)
        self._until = time.monotonic() + (seconds_for(text) if seconds is None else seconds)
        self.pump()
        return True

    def pump(self) -> None:
        """Its share of the thread: drawn, and gone once its time is over."""
        u = _dlls()[0]
        msg = wintypes.MSG()
        while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            u.DispatchMessageW(ctypes.byref(msg))
        if self.hwnd and time.monotonic() >= self._until:
            self.close()

    def close(self) -> None:
        hwnd, self.hwnd, self.rect = self.hwnd, 0, None
        if hwnd:
            _dlls()[0].DestroyWindow(hwnd)


def find_spot(text: str, game: Callable[[], Rect | None], over: bool) -> Spot | None:
    """place() with the screens as they are now. `game()` gives the game's window (asked in real pixels)."""
    with per_monitor():
        return place(screens(), game(), over, lambda scale: measure(text, scale))
