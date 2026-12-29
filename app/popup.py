"""GD Quiet's own small message window: a break reminder, your note for the level, a warm-up step...

Windows keeps its notifications away from a full-screen game, and the OBS overlay is only on the
stream: whoever plays never saw those messages. This is a plain window of GD Quiet's. It's never
drawn into the game, never takes the focus, a click or a key, and goes away by itself.

Where it goes is place(): on the screen and the spot the player picked (Where, from Settings >
Messages), or else on the screen Geometry Dash is on, beside the game's window or in its corner.
Over the game only when it's told it may: app_popup.py decides that.

PopupWindow is used from one thread, which also has to pump() it. Sizes are for 100% scaling, and
the screens are looked at per monitor, so it's sharp on each."""

from __future__ import annotations

import contextlib
import ctypes
import functools
import logging
import math
import os
import struct
import sys
import time
import zlib
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable, Iterator, NamedTuple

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

SIZES = (75, 200)      # how small and big it can be made, in %


class Where(NamedTuple):
    """What the player picked. `screen`: one of monitors()' ids ("": the one Geometry Dash is on).
    `at`: how far to the right and down it is, 0 to 1 each (None: the usual corner). `size`: 1 is the usual."""
    screen: str = ""
    at: tuple[float, float] | None = None
    size: float = 1.0


def where(cfg: dict[str, Any]) -> Where:
    """Where, from the settings (GD Quiet's, or its file as the Watcher reads it: anything can be in there)."""
    def number(value: Any, low: float, high: float) -> float | None:
        good = isinstance(value, (int, float)) and not isinstance(value, bool) and value == value
        return min(high, max(low, float(value))) if good else None

    screen, at, size = cfg.get("popup_screen"), cfg.get("popup_at"), number(cfg.get("popup_size"), *SIZES)
    spot = [number(v, 0.0, 1.0) for v in at] if isinstance(at, (list, tuple)) and len(at) == 2 else [None, None]
    return Where(screen if isinstance(screen, str) else "", None if spot[0] is None or spot[1] is None else (spot[0], spot[1]), (size or 100.0) / 100)


def meets(a: Rect, b: Rect) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def place(screens: list[tuple[Rect, float]], game: Rect | None, over: bool, measure: Callable[[float], tuple[int, int]],
          picked: tuple[Rect, float] | None = None, at: tuple[float, float] | None = None, size: float = 1.0) -> Spot | None:
    """The spot for it, or None if there's only room over the game and it may not go there.

    `screens`: each one's rectangle without the taskbar and its scaling, the main one first. `game`:
    the game's window (None: not open, or minimized). `measure(scaling)` gives its width and height.
    `picked`: the screen the player picked (None: the game's own), and `at` and `size` as in Where."""
    if not screens:
        return None

    def corner(inside: Rect, scale: float, right: bool) -> Spot:
        w, h = measure(scale * size)
        edge = round(EDGE * scale)
        return (inside[2] - edge - w if right else inside[0] + edge, inside[3] - edge - h, w, h, scale * size)

    def clear(spot: Spot) -> bool:
        return game is None or not meets((spot[0], spot[1], spot[0] + spot[2], spot[1] + spot[3]), game)

    if game is None:
        home = picked or screens[0]
        return corner(*home, True) if at is None else exactly(*home, at, measure, size)
    middle = (game[0] + game[2]) / 2, (game[1] + game[3]) / 2

    def away(s: Rect) -> float:
        return ((s[0] + s[2]) / 2 - middle[0]) ** 2 + ((s[1] + s[3]) / 2 - middle[1]) ** 2

    def shared(s: Rect) -> int:
        return max(0, min(s[2], game[2]) - max(s[0], game[0])) * max(0, min(s[3], game[3]) - max(s[1], game[1]))

    # The game's own screen: the one with the most of it.
    s, k = picked or max(screens, key=lambda one: (shared(one[0]), -away(one[0])))
    if at is not None:
        spot = exactly(s, k, at, measure, size)
        return spot if over or clear(spot) else None
    if not meets(s, game):   # (another screen: in the corner nearest to the game)
        return corner(s, k, right=middle[0] > (s[0] + s[2]) / 2)
    for right in (True, False):   # (a game in a window: beside it)
        spot = corner(s, k, right)
        if clear(spot):
            return spot
    # Bottom left: what's there has been played already, and the ground is under it.
    return corner(game, k, False) if over else None


def exactly(inside: Rect, scale: float, at: tuple[float, float], measure: Callable[[float], tuple[int, int]], size: float) -> Spot:
    """The spot the player dragged it to, always all of it on the screen."""
    w, h = measure(scale * size)
    edge = round(EDGE * scale)
    room = max(0, inside[2] - inside[0] - 2 * edge - w), max(0, inside[3] - inside[1] - 2 * edge - h)
    return inside[0] + edge + round(at[0] * room[0]), inside[1] + edge + round(at[1] * room[1]), w, h, scale * size


# ---- its sound ----

SOUNDS = ("friends", "all", "off")   # which ones have it (Settings > Messages while you play > Sound)


def with_sound(cfg: dict[str, Any], from_friend: bool) -> bool:
    """`from_friend`: a friend's message, or a reminder of the player's own."""
    which = cfg.get("popup_sound")
    return which == "all" or which != "off" and from_friend


@functools.lru_cache(maxsize=None)
def _chime() -> Any:
    """GD Quiet's own: two soft notes, a drop and a higher one after it, as a .wav in memory."""
    rate, total = 44100, 0.42
    out = [0.0] * int(rate * total)
    for freq, start, loud in ((659.3, 0.0, 0.8), (987.8, 0.085, 1.0)):
        for i in range(int(start * rate), len(out)):
            t = i / rate - start
            swell = min(1.0, t / 0.006) * math.exp(-t * 11.0) * min(1.0, (len(out) - i) / 900)
            out[i] += loud * swell * (math.sin(2 * math.pi * freq * t) + 0.22 * math.sin(4 * math.pi * freq * t) * math.exp(-t * 14.0))
    data = b"".join(struct.pack("<h", round(32767 * 0.13 * v)) for v in out)
    wav = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(data)) + data
    return ctypes.create_string_buffer(wav, len(wav))   # (kept: Windows reads it while it plays)


def chime() -> None:
    """Play it, without waiting. Another sound of GD Quiet's that's playing isn't cut off for it."""
    if os.environ.get("GDQUIET_NO_SOUNDS"):
        return   # (the tests: no sounds on the developer's PC)
    with contextlib.suppress(OSError, AttributeError):
        play = ctypes.WinDLL("winmm").PlaySoundW
        play.argtypes, play.restype = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL
        play(ctypes.cast(_chime(), ctypes.c_void_p), None, 0x4 | 0x1 | 0x2 | 0x10)   # (from memory, in the background, never Windows' own beep instead)


# ---- Windows ----

class _RECT(ctypes.Structure):
    _fields_ = [("l", wintypes.LONG), ("t", wintypes.LONG), ("r", wintypes.LONG), ("b", wintypes.LONG)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("all", _RECT), ("work", _RECT), ("flags", wintypes.DWORD), ("name", wintypes.WCHAR * 32)]


class _DISPLAY(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("name", wintypes.WCHAR * 32), ("text", wintypes.WCHAR * 128), ("flags", wintypes.DWORD),
                ("id", wintypes.WCHAR * 128), ("key", wintypes.WCHAR * 128)]


class _PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wintypes.HDC), ("erase", wintypes.BOOL), ("paint", _RECT), ("a", wintypes.BOOL), ("b", wintypes.BOOL),
                ("c", ctypes.c_byte * 32)]


_WNDPROC_T = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_ENUM_T = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(_RECT), wintypes.LPARAM)
_WINDOWS_T = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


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
        (u.EnumDisplayDevicesW, w.BOOL, [w.LPCWSTR, w.DWORD, p, w.DWORD]),
        (u.EnumWindows, w.BOOL, [_WINDOWS_T, w.LPARAM]), (u.GetWindowThreadProcessId, w.DWORD, [w.HWND, p]), (u.IsWindowVisible, w.BOOL, [w.HWND]),
        (u.IsIconic, w.BOOL, [w.HWND]), (u.GetClientRect, w.BOOL, [w.HWND, p]), (u.ClientToScreen, w.BOOL, [w.HWND, p]),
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


class Monitor(NamedTuple):
    """A screen that's on. `id` stays the same for that screen on that port, on this PC. `work`: without the taskbar."""
    id: str
    all: Rect
    work: Rect
    scale: float
    main: bool


def _screen_id(name: str) -> str:
    """Windows' own name for the screen itself, made short ("DISPLAY1" can be another one tomorrow)."""
    one = _DISPLAY(size=ctypes.sizeof(_DISPLAY))
    found = _dlls()[0].EnumDisplayDevicesW(name, 0, ctypes.byref(one), 1)
    return f"{zlib.crc32((one.id if found and one.id else name).encode('utf-8', 'replace')):08x}"


def monitors() -> list[Monitor]:
    """Every screen, the main one first. Inside per_monitor()."""
    u = _dlls()[0]
    out: list[Monitor] = []

    def each(monitor: Any, _dc: Any, _rect: Any, _l: Any) -> bool:
        info = _MONITORINFO(size=ctypes.sizeof(_MONITORINFO))
        if u.GetMonitorInfoW(monitor, ctypes.byref(info)):
            x, y = wintypes.UINT(96), wintypes.UINT(96)
            with contextlib.suppress(AttributeError, OSError):
                ctypes.WinDLL("shcore").GetDpiForMonitor(wintypes.HMONITOR(monitor), 0, ctypes.byref(x), ctypes.byref(y))
            r, a = info.work, info.all
            out.append(Monitor(_screen_id(info.name), (a.l, a.t, a.r, a.b), (r.l, r.t, r.r, r.b), (x.value or 96) / 96, bool(info.flags & 1)))
        return True

    u.EnumDisplayMonitors(None, None, _ENUM_T(each), 0)
    return sorted(out, key=lambda m: not m.main)


def window_of(pid: int | None) -> Rect | None:
    """A program's biggest window, without its frame (None: it has none, or it's minimized). Inside
    per_monitor(). For GD Quiet Watcher: GD Quiet itself has the screen reader's."""
    if not pid:
        return None
    u = _dlls()[0]
    found: list[Rect] = []

    def each(hwnd: Any, _l: Any) -> bool:
        whose, r, at = wintypes.DWORD(), _RECT(), wintypes.POINT()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(whose))
        if (whose.value == pid and u.IsWindowVisible(hwnd) and not u.IsIconic(hwnd)
                and u.GetClientRect(hwnd, ctypes.byref(r)) and u.ClientToScreen(hwnd, ctypes.byref(at)) and r.r > 0 and r.b > 0):
            found.append((at.x, at.y, at.x + r.r, at.y + r.b))
        return True

    u.EnumWindows(_WINDOWS_T(each), 0)
    return max(found, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]), default=None)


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


def find_spot(text: str, game: Callable[[], Rect | None], over: bool, pick: Where = Where()) -> Spot | None:
    """place() with the screens as they are now. `game()` gives the game's window (asked in real pixels).
    A picked screen that's off or unplugged: the game's own, until it's back."""
    with per_monitor():
        there = monitors()
        picked = next(((m.work, m.scale) for m in there if m.id == pick.screen), None)
        return place([(m.work, m.scale) for m in there], game(), over, lambda scale: measure(text, scale), picked, pick.at, pick.size)
