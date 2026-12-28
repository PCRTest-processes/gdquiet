from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import mss
import psutil
from PIL import Image, ImageChops, ImageFilter, ImageOps
import winrt.windows.graphics.imaging as wgi
import winrt.windows.media.ocr as wmo
import winrt.windows.storage.streams as wss

import percent_ink

from level_text import (  # noqa: F401  (moved to level_text.py; screen_reader.X still works)
    LevelNameTracker,
    OcrLine,
    extract_level_name_from_label_text,
    format_level_label,
    level_ids_look_alike,
    level_label_candidates,
    level_name_similarity,
    normalize_level_name,
    parse_percent_from_text,
    percent_decimal_places,
    pick_level_name,
    same_level_label,
    split_level_id,
)
from percent_ink import Row, Tint
from percent_state import (  # noqa: F401  (moved to percent_state.py; screen_reader.X still works)
    PercentStateDebouncer,
)

user32 = ctypes.windll.user32
try:
    dwmapi = ctypes.windll.dwmapi
except OSError:
    dwmapi = None

DWMWA_CLOAKED = 14
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

# Maps white-ish HUD score (0..255) to dark ink (0..255, inverted for OCR).
# Threshold at 110 to catch subtly tinted or off-white HUD text.
_WHITE_LUT = [255 if v < 110 else max(0, 255 - int((v - 110) * 2.2)) for v in range(256)]
_LUMA_LUT = [255 if v < 165 else max(0, 255 - int((v - 165) * 2.8)) for v in range(256)]
_DARK_INK_MASK = [255 if v < 245 else 0 for v in range(256)]

# Default box for the Eclipse level-name label: the left 30% of the game window.
DEFAULT_LEVEL_LABEL_REGION: dict[str, Any] = {"kind": "window_rel", "rx": 0.0, "ry": 0.0, "rw": 0.30, "rh": 1.0}


_WINDOW_CACHE_LOCK = threading.Lock()
_WINDOW_CACHE: dict[str, tuple[int, float]] = {}
_WINDOW_CACHE_TTL_S = 5.0


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


def get_virtual_screen_bounds() -> tuple[int, int, int, int]:
    left = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
    top = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
    width = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    height = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    return left, top, max(1, width), max(1, height)


def _is_cloaked(hwnd: int) -> bool:
    if dwmapi is None:
        return False
    cloaked = wintypes.DWORD(0)
    res = dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd),
        wintypes.DWORD(DWMWA_CLOAKED),
        ctypes.byref(cloaked),
        ctypes.sizeof(cloaked),
    )
    return res == 0 and cloaked.value != 0


def clear_window_cache() -> None:
    with _WINDOW_CACHE_LOCK:
        _WINDOW_CACHE.clear()


def _get_window_client_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if not hwnd or not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return None
    if _is_cloaked(hwnd):
        return None

    cr = RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(cr)):
        return None
    w = int(cr.right - cr.left)
    h = int(cr.bottom - cr.top)
    if w < 120 or h < 120:
        return None

    pt = POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return (int(pt.x), int(pt.y), w, h)


def _window_belongs_to_process(hwnd: int, target_lower: str) -> bool:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return False
    try:
        return psutil.Process(int(pid.value)).name().lower() == target_lower
    except Exception:
        return False


_GA_ROOT = 2
user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND


def region_shows_process(rect: dict[str, int], process_name: str) -> bool:
    """True when the window actually visible at the region is the target process.

    Screen capture reads whatever is on top, so if another window covers the
    game we'd OCR that window instead (e.g. a video title becoming a "level").
    Samples a few points so a small overlay doesn't count as covering it.
    """
    target = (process_name or "").strip().lower()
    if not target:
        return False
    left, top = int(rect["left"]), int(rect["top"])
    width, height = max(1, int(rect["width"])), max(1, int(rect["height"]))
    points = [
        (left + width // 2, top + height // 2),
        (left + width // 4, top + height // 2),
        (left + (3 * width) // 4, top + height // 2),
    ]
    hits = 0
    for x, y in points:
        try:
            hwnd = user32.WindowFromPoint(POINT(x, y))
            root = user32.GetAncestor(hwnd, _GA_ROOT) if hwnd else 0
            if root and _window_belongs_to_process(root, target):
                hits += 1
        except Exception:
            return True  # Can't tell; don't block scanning.
    return hits * 2 > len(points)


def point_shows_process(x: int, y: int, process_name: str, cache: dict[int, bool] | None = None) -> bool:
    """True when the window visible at screen point (x, y) belongs to `process_name`."""
    target = (process_name or "").strip().lower()
    try:
        hwnd = user32.WindowFromPoint(POINT(int(x), int(y)))
        root = user32.GetAncestor(hwnd, _GA_ROOT) if hwnd else 0
    except Exception:
        return True  # can't tell; don't drop the line
    if not root:
        return False
    key = int(root)
    if cache is not None and key in cache:
        return cache[key]
    result = _window_belongs_to_process(root, target)
    if cache is not None:
        cache[key] = result
    return result


def level_label_scan_area(
    region: dict[str, Any] | None, target_process: str
) -> tuple[dict[str, int] | None, float | None]:
    """Screen area to OCR for the level label, plus the preferred line centre (area y).

    With no custom box: the left 30% of the game window, top-most label wins.
    With a custom box: the box is a hint, not a crop. Eclipse's label stack moves
    up and down between levels (different labels show), and "{levelName}
    ({levelID})" can be wider than the box, so we scan a tall band around the
    box from its left edge, at least 35% of the window wide, and prefer the
    label line closest to the middle of the box.
    """
    custom = isinstance(region, dict) and bool(region.get("kind"))
    reg = region if custom and isinstance(region, dict) else DEFAULT_LEVEL_LABEL_REGION
    resolved = compute_region_rect(reg, target_process)
    if resolved is None or resolved[0] is None:
        return None, None
    rect = resolved[0]
    if not custom:
        return rect, None
    win = find_window_client_rect(target_process)
    if win is None:
        return rect, rect["height"] / 2.0
    wx, wy, ww, wh = win
    left = max(wx, min(rect["left"], wx + ww - 24))
    right = min(wx + ww, max(rect["left"] + rect["width"], left + int(ww * 0.35)))
    # The stack only shifts by a label or two between levels, so scan a band
    # around the box (about 28% of the window height above and below it)
    # instead of the whole window height: same result, roughly half the OCR work.
    center = rect["top"] + rect["height"] / 2.0
    half = max(150, int(wh * 0.28))
    top = int(max(wy, min(wy + wh - 2 * half, center - half)))
    bottom = int(min(wy + wh, top + 2 * half))
    area = {"left": left, "top": top, "width": max(24, right - left), "height": max(18, bottom - top)}
    prefer_y = center - top
    return area, prefer_y


def read_level_label_lines(
    sct: Any, ocr: "WinRtPercentOcr", area: dict[str, int], process_name: str
) -> tuple[list[OcrLine], Image.Image]:
    """OCR the area and drop lines that aren't drawn by the game (e.g. the
    taskbar's weather text or another window on top). Coordinates are area-relative."""
    shot = sct.grab(area)
    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    big, scale = prepare_label_image(img)
    lines = ocr.recognize_line_boxes(big, scale=scale)
    cache: dict[int, bool] = {}
    kept = [
        line
        for line in lines
        if point_shows_process(area["left"] + int(line.x) + 3, area["top"] + int(line.cy), process_name, cache)
    ]
    return kept, img


def find_window_client_rect(process_name: str) -> tuple[int, int, int, int] | None:
    target = (process_name or "").strip().lower()
    if not target:
        return None

    now = time.monotonic()
    with _WINDOW_CACHE_LOCK:
        cached = _WINDOW_CACHE.get(target)
    if cached is not None:
        cached_hwnd, cached_at = cached
        if (now - cached_at) < _WINDOW_CACHE_TTL_S and _window_belongs_to_process(cached_hwnd, target):
            rect = _get_window_client_rect(cached_hwnd)
            if rect is not None:
                return rect

    matching_pids: set[int] = set()
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            if (proc.info.get("name") or "").lower() == target:
                matching_pids.add(int(proc.info["pid"]))
        except Exception:
            continue

    if not matching_pids:
        with _WINDOW_CACHE_LOCK:
            _WINDOW_CACHE.pop(target, None)
        return None

    best_rect: tuple[int, int, int, int] | None = None
    best_hwnd = 0
    best_area = 0

    def callback(hwnd: int, _lparam: int) -> bool:
        nonlocal best_rect, best_hwnd, best_area
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) not in matching_pids:
            return True

        rect = _get_window_client_rect(hwnd)
        if rect is None:
            return True

        area = rect[2] * rect[3]
        if area > best_area:
            best_area = area
            best_hwnd = hwnd
            best_rect = rect
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    with _WINDOW_CACHE_LOCK:
        if best_hwnd:
            _WINDOW_CACHE[target] = (best_hwnd, time.monotonic())
        else:
            _WINDOW_CACHE.pop(target, None)
    return best_rect


def compute_region_rect(
    region: dict[str, Any],
    target_process: str,
) -> tuple[dict[str, int] | None, str] | None:
    """Resolve a saved region ("window_rel" or "screen") to an mss monitor dict.

    Returns None when the region dict is not a recognised kind.
    """
    try:
        return _region_rect(region, target_process)
    except (KeyError, TypeError, ValueError, OverflowError):
        # A damaged region (hand-edited, or synced from another PC): read the usual
        # spot instead. It raised here, and the watcher restarted every second.
        return None


def _region_rect(region: dict[str, Any], target_process: str) -> tuple[dict[str, int] | None, str] | None:
    kind = region.get("kind")
    if kind == "window_rel":
        proc = str(region.get("process") or target_process or "geometrydash.exe")
        rect = find_window_client_rect(proc)
        if rect is None:
            return None, f"Waiting for {proc} window..."
        wx, wy, ww, wh = rect
        left = wx + int(round(float(region["rx"]) * ww))
        top = wy + int(round(float(region["ry"]) * wh))
        width = max(24, int(round(float(region["rw"]) * ww)))
        height = max(18, int(round(float(region["rh"]) * wh)))
        return {"left": left, "top": top, "width": width, "height": height}, proc

    if kind == "screen":
        left = int(region.get("left", 0))
        top = int(region.get("top", 0))
        width = max(24, int(region.get("width", 200)))
        height = max(18, int(region.get("height", 80)))
        return {"left": left, "top": top, "width": width, "height": height}, "Custom screen region"

    return None


def compute_capture_rect(
    watch_mode: str,
    target_process: str,
    custom_region: dict[str, Any] | None,
) -> tuple[dict[str, int] | None, str]:
    """Return (mss monitor dict, human status label) for the current watch target."""
    if watch_mode == "custom_region" and isinstance(custom_region, dict):
        result = compute_region_rect(custom_region, target_process)
        if result is not None:
            return result

    proc = (target_process or "geometrydash.exe").strip()
    rect = find_window_client_rect(proc)
    if rect is None:
        return None, f"Waiting for {proc} window..."

    wx, wy, ww, wh = rect
    # Scan the top 12% of the game window (wider than 10% to avoid clipping large % text).
    left = wx
    top = wy
    width = max(80, ww)
    height = max(24, int(wh * 0.12))
    return {"left": left, "top": top, "width": width, "height": height}, proc


def _extract_ink(img: Image.Image, luma_fallback: bool = False) -> Image.Image:
    rgb = img if img.mode == "RGB" else img.convert("RGB")
    if luma_fallback:
        return rgb.convert("L").point(_LUMA_LUT)
    r, g, b = rgb.split()
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    sat = ImageChops.subtract(mx, mn)
    return ImageChops.subtract(mn, sat).point(_WHITE_LUT)


def _prepare_ocr_gray(
    img: Image.Image,
    luma_fallback: bool = False,
) -> tuple[Image.Image | None, tuple[int, int, int, int] | None]:
    """Extract high-contrast ink crop padded for WinRT OCR, skipping blank frames."""
    if img.width < 4 or img.height < 4:
        return None, None
    ink = _extract_ink(img, luma_fallback=luma_fallback)
    lowest = ink.getextrema()[0]   # a grayscale image: (min, max)
    if isinstance(lowest, (int, float)) and lowest >= 245:
        return None, None
    bbox = ink.point(_DARK_INK_MASK).getbbox()
    if bbox is None:
        return None, None

    # Pad around the foreground ink so short strings like "8%" keep line context.
    # Use generous left padding (80px) to avoid clipping leading digits (e.g. "26%" -> "6%").
    return _enlarge_ink(ink, (bbox[0] - 80, bbox[1] - 20, bbox[2] + 60, bbox[3] + 20)), bbox


OCR_LARGEST = 10000     # Windows OCR refuses a picture with a longer side than this


def _enlarge_ink(ink: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
    """That part of the ink, as big as Windows OCR likes it, with paper around it."""
    cropped = ink.crop((max(0, box[0]), max(0, box[1]), min(ink.width, box[2]), min(ink.height, box[3])))
    scale = 3 if cropped.height < 80 else (2 if cropped.height < 150 else 1)
    while scale > 1 and cropped.width * scale + 48 > OCR_LARGEST:    # a very wide screen
        scale -= 1
    if scale > 1:
        cropped = cropped.resize((cropped.width * scale, cropped.height * scale), Image.Resampling.BILINEAR)
    return ImageOps.expand(cropped, border=24, fill=255)


def preprocess_for_ocr(img: Image.Image, luma_fallback: bool = False) -> Image.Image:
    gray, _bbox = _prepare_ocr_gray(img, luma_fallback=luma_fallback)
    if gray is None:
        return Image.new("RGBA", (64, 64), (255, 255, 255, 255))
    return gray.convert("RGBA")


def prepare_label_image(img: Image.Image) -> tuple[Image.Image, float]:
    """Sharpen and upscale the label crop for OCR. Eclipse labels are small and
    semi-transparent; Windows OCR reads them far more reliably this way.
    Returns (image, scale)."""
    scale = 3 if img.height <= 240 else 2
    sharp = img.filter(ImageFilter.UnsharpMask(radius=2, percent=150, threshold=3))
    big = sharp.resize((img.width * scale, img.height * scale), Image.Resampling.LANCZOS)
    return big, float(scale)


class MemoryLevelLabel(str):
    """A level label read from game memory. It compares like the plain label
    ("Clubstep (14)") but also carries the exact name and ID, so a name such as
    "Bloodbath (2019)" is never taken apart as if it ended in a level ID."""

    level_name: str
    level_id: str | None
    stars: int | None
    difficulty: str | None
    local: bool   # your own or an editor level: not uploaded, so it has no level ID

    def __new__(
        cls, text: str, level_name: str, level_id: str | None,
        stars: int | None = None, difficulty: str | None = None, local: bool = False,
    ) -> "MemoryLevelLabel":
        obj = super().__new__(cls, text)
        obj.level_name = level_name
        obj.level_id = level_id
        obj.stars = stars
        obj.difficulty = difficulty
        obj.local = local
        return obj

    @property
    def key(self) -> tuple[str, int | None, str | None]:
        """Changes when anything about the level read changes (not just its text)."""
        return str(self), self.stars, self.difficulty


def memory_level_label(
    name: str, level_id: int, use_name: bool, use_id: bool,
    stars: int | None = None, difficulty: str | None = None,
) -> MemoryLevelLabel | None:
    """The level label GD Quiet uses, built from what memory reading may read."""
    name = (name or "").strip()
    if use_id and level_id > 0:
        shown = name if use_name and name else f"Level {level_id}"
        return MemoryLevelLabel(f"{shown} ({level_id})", shown, str(level_id), stars, difficulty)
    if use_name and name:
        return MemoryLevelLabel(name, name, None, stars, difficulty, local=level_id <= 0)
    return None


# How often game memory is read, by the speed settings on the Game memory tab.
# "normal" uses the scan interval while playing. "fast" was every 4 ms: far more often
# than GD draws a frame, so it only cost CPU.
MEMORY_READ_WAIT_S = {"fast": 0.01, "normal": 0.02, "saver": 0.05}
MEMORY_LEVEL_WAIT_S = {"fast": 0.25, "normal": 0.5, "saver": 1.0}


# One way of telling the text from the background: False for white text, True for anything
# bright, or a colour of its own.
Look = bool | Tint


class WinRtPercentOcr:
    """Thread-affine Windows.Media.Ocr recognizer for fast in-memory crops."""

    # Readings in a row with the same decimals before that format is trusted,
    # and readings in a row without decimals before it's dropped again (the
    # player switched decimals off).
    DECIMALS_LEARN_AFTER = 5
    DECIMALS_FORGET_AFTER = 8

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._engine = wmo.OcrEngine.try_create_from_user_profile_languages()
        self.decimal_places: int | None = None
        self._seen_places: int | None = None
        self._seen_streak = 0
        self._no_decimal_streak = 0
        # Shape matcher for GD's % font (font_reader.FontPercentReader), set by
        # the watcher once the game is found. None = OCR only.
        self.font: Any = None
        self.last_source = "ocr"
        # The colour the % was last seen in (None: white or bright), and the rows of the
        # picture it was in: (top, bottom, the picture's height, when).
        self._tint: Tint | None = None
        self._row: tuple[int, int, int, float] | None = None
        self._box_is_text = False
        self._quick_reads = 0
        self._unknown_reads = 0

    def _note_decimals(self, text: str) -> None:
        """Learn how many decimals the game shows from successful readings."""
        places = percent_decimal_places(text)
        if places is None:
            return
        if places == 0:
            self._seen_streak = 0
            self._no_decimal_streak += 1
            if self._no_decimal_streak >= self.DECIMALS_FORGET_AFTER:
                self.decimal_places = None
            return
        self._no_decimal_streak = 0
        if places == self._seen_places:
            self._seen_streak += 1
        else:
            self._seen_places = places
            self._seen_streak = 1
        if self._seen_streak >= self.DECIMALS_LEARN_AFTER:
            self.decimal_places = places

    def available(self) -> bool:
        return self._engine is not None

    def _recognize(self, img: Image.Image) -> Any:
        """Windows OCR's result for a picture (grey, or anything as RGBA); None without an engine."""
        if self._engine is None:
            return None
        if img.mode not in ("L", "RGBA"):
            img = img.convert("RGBA")
        if max(img.size) > OCR_LARGEST:
            img = img.crop((0, 0, min(img.width, OCR_LARGEST), min(img.height, OCR_LARGEST)))
        dw = wss.DataWriter()
        dw.write_bytes(img.tobytes())
        kind = wgi.BitmapPixelFormat.GRAY8 if img.mode == "L" else wgi.BitmapPixelFormat.RGBA8
        bitmap = wgi.SoftwareBitmap.create_copy_from_buffer(dw.detach_buffer(), kind, img.width, img.height)
        return self._loop.run_until_complete(self._engine.recognize_async(bitmap))

    def recognize_gray(self, gray_img: Image.Image) -> str:
        return self.recognize_text(gray_img if gray_img.mode == "L" else gray_img.convert("L"))

    def recognize_text(self, img: Image.Image) -> str:
        return str(getattr(self._recognize(img), "text", "") or "").strip()

    def recognize_lines(self, rgba_img: Image.Image) -> str:
        """Like recognize_text, but keeps each OCR line on its own line.

        OcrResult.text joins every line with spaces, which merges stacked labels
        (e.g. "FPS: 240" and the level name) into one string.
        """
        return "\n".join(line.text for line in self.recognize_line_boxes(rgba_img))

    def recognize_line_boxes(self, rgba_img: Image.Image, scale: float = 1.0) -> list[OcrLine]:
        """OCR lines with the position of each line's first word, divided by `scale`."""
        res = self._recognize(rgba_img if rgba_img.mode == "RGBA" else rgba_img.convert("RGBA"))
        out: list[OcrLine] = []
        for line in getattr(res, "lines", None) or []:
            text = str(getattr(line, "text", "") or "").strip()
            if not text:
                continue
            x = y = h = w = 0.0
            try:
                rects = [word.bounding_rect for word in line.words]
                first = rects[0]
                right = max(float(r.x) + float(r.width) for r in rects)
                x, y, h = float(first.x) / scale, float(first.y) / scale, float(first.height) / scale
                w = right / scale - x
            except Exception:
                pass
            out.append(OcrLine(text, x, y, h, w))
        return out

    # A reading is trusted for learning the on-screen font when it continues
    # smoothly from the last one: GD's % only creeps up between frames.
    LEARN_MAX_STEP = 1.5

    # A % this far from the last one, or below it, is looked at once more before it's believed.
    LIKELY_MAX_STEP = 5.0
    MAX_STRIPS = 3          # numbers handed to Windows OCR on their own in one read (about 5 ms each)
    QUICK_COLOURS_EVERY = 3  # in the menus: every how many reads the colours are looked through
    UNKNOWN_FONT_AFTER = 5  # reads of a number in an unknown font before the game's others are loaded
    ROW_KEPT_S = 3.0        # how long the place the % was last in is looked at on its own

    def _ink(self, captured: Image.Image, look: "Look") -> Image.Image:
        if isinstance(look, Tint):
            return percent_ink.ink(captured, look)
        return _extract_ink(captured, luma_fallback=look)

    def _read_with_font(
        self, ink: Image.Image, last_percent: float | None, spare: bool = False
    ) -> tuple[float, str, tuple[int, int, int, int]] | None:
        if self.font is None:
            return None
        try:
            found = self.font.read_spare(ink) if spare else self.font.read(ink)
        except Exception:
            return None
        if found is None:
            return None
        text, bbox = found
        pct = parse_percent_from_text(text, last_percent=last_percent)
        if pct is None:
            return None
        self._note_decimals(text)
        return pct, text, bbox

    def _learn_font(
        self, captured: Image.Image, pct: float, last_percent: float | None, prefer_luma: "Look"
    ) -> None:
        """Teach the shape matcher this frame's characters if the OCR reading is safe."""
        places = self.decimal_places
        if places is None and self._no_decimal_streak >= self.DECIMALS_LEARN_AFTER:
            places = 0      # whole numbers, read a few times in a row
        if self.font is None or last_percent is None or places is None:
            return
        if not (0.0 <= pct - last_percent <= self.LEARN_MAX_STEP):
            return
        text = f"{pct:.{places}f}%"
        try:
            self.font.learn(self._ink(captured, prefer_luma), text)
        except Exception:
            pass

    def _likely(self, pct: float, last_percent: float | None) -> bool:
        """The % only creeps up: one that goes down or jumps is a respawn, or a misread."""
        return last_percent is None or -0.01 <= pct - last_percent <= self.LIKELY_MAX_STEP

    def read_percent_with_meta(
        self,
        captured: Image.Image,
        last_percent: float | None = None,
        prefer_luma: bool = False,
        quick: bool = False,
    ) -> tuple[float | None, str, tuple[int, int, int, int] | None, bool]:
        """(the %, the text read, where it is, whether the bright-text look found it).

        `quick` (nothing seen for a while: the menus): one OCR pass with `prefer_luma`'s
        preprocessing only. A read that finds nothing otherwise costs two or three passes
        (about 150 ms here), several times a second for as long as you're in the menus;
        the caller alternates `prefer_luma`, so both are still tried every other frame."""
        now = time.monotonic()
        row = self._row
        if row is not None and row[2] == captured.height and now - row[3] < self.ROW_KEPT_S and not quick:
            # Where the % was a moment ago: nothing above or below it can get in the way.
            found = self._read_in(captured.crop((0, row[0], captured.width, row[1])), last_percent, prefer_luma, False)
            if found[0] is not None and self._likely(found[0], last_percent):
                pct, text, box, look = found
                if box is not None:
                    box = (box[0], box[1] + row[0], box[2], box[3] + row[0])
                return self._found(captured, pct, text, box, look, prefer_luma)
            pct, text, box, look = self._read_in(captured, last_percent, prefer_luma, quick, again=True)
            if pct is None and found[0] is not None:
                pct, text, _box, look = found
                box = None if _box is None else (_box[0], _box[1] + row[0], _box[2], _box[3] + row[0])
        else:
            pct, text, box, look = self._read_in(captured, last_percent, prefer_luma, quick)
        if pct is None:
            return None, text, None, prefer_luma
        return self._found(captured, pct, text, box, look, prefer_luma)

    def _found(
        self, captured: Image.Image, pct: float, text: str, box: tuple[int, int, int, int] | None,
        look: "Look", prefer_luma: bool,
    ) -> tuple[float, str, tuple[int, int, int, int] | None, bool]:
        """Remember what the % looked like and where it was, for the next read."""
        self._tint = look if isinstance(look, Tint) else None
        if box is not None and self._box_is_text:
            room = max(4, (box[3] - box[1]) // 3)
            self._row = (max(0, box[1] - room), min(captured.height, box[3] + room), captured.height, time.monotonic())
        return pct, text, box, prefer_luma if isinstance(look, Tint) else look

    def _read_in(
        self, captured: Image.Image, last_percent: float | None, prefer_luma: bool, quick: bool, again: bool = False
    ) -> tuple[float | None, str, tuple[int, int, int, int] | None, "Look"]:
        # `again`: the same picture's row with the % in it was just read in every way there is.
        # The shapes first, in the colour the % had last. Cheap, and they are sure or say nothing.
        self.last_source = "font"
        self._box_is_text = True
        looks: list[Look] = [prefer_luma]
        if self._tint is not None:
            looks.insert(0, self._tint)
        rows: list[tuple[Row, Look, Image.Image]] = []
        for look in looks:
            ink = self._ink(captured, look)
            by_shape = self._read_with_font(ink, last_percent)
            if by_shape is not None:
                self._unknown_reads = 0
                return *by_shape, look
            rows.extend((row, look, ink) for row in percent_ink.number_rows(ink))
        self._quick_reads = self._quick_reads + 1 if quick else 0
        if not again and (not quick or self._quick_reads % self.QUICK_COLOURS_EVERY == 1):
            for tint in percent_ink.tints(captured):
                ink = self._ink(captured, tint)
                by_shape = self._read_with_font(ink, last_percent)
                if by_shape is not None:
                    self._unknown_reads = 0
                    return *by_shape, tint
                rows.extend((row, tint, ink) for row in percent_ink.number_rows(ink))
        rows.sort(key=lambda r: r[0].score, reverse=True)
        del rows[1 if quick else self.MAX_STRIPS:]
        if rows and self.font is not None and not again:
            if not quick:
                # A number none of the known shapes fit, a few reads in a row: another of the game's fonts?
                self._unknown_reads += 1
                if self._unknown_reads >= self.UNKNOWN_FONT_AFTER:
                    self.font.want_spare()
            for _row, look, ink in rows:
                by_shape = self._read_with_font(ink, last_percent, spare=True)
                if by_shape is not None:
                    self._unknown_reads = 0
                    return *by_shape, look

        # Then Windows OCR: the likeliest numbers on their own, then the whole picture.
        self.last_source = "ocr"
        first_text = ""
        unlikely: tuple[float, str, tuple[int, int, int, int] | None, Look] | None = None
        for row, look, ink in rows:
            text = self.recognize_gray(percent_ink.strip(ink, row))
            read = percent_ink.number_from_strip(text, row)
            if read is None:
                continue
            shown, sure = read
            pct = float(shown[:-1])
            if self._likely(pct, last_percent) and (sure or last_percent is not None):
                return self._from_ocr(captured, pct, shown, last_percent, look, row.box)
            if sure and unlikely is None:
                unlikely = (pct, shown, row.box, look)
        for use_luma in (prefer_luma,) if quick else (prefer_luma, not prefer_luma):
            gray, box = _prepare_ocr_gray(captured, luma_fallback=use_luma)
            if gray is None:
                continue
            text = self.recognize_gray(gray)
            first_text = first_text or text
            read_pct = parse_percent_from_text(text, last_percent=last_percent, decimal_places=self.decimal_places)
            if read_pct is None:
                continue
            if self._likely(read_pct, last_percent):
                self._box_is_text = False       # everything bright, not just the %
                return self._from_ocr(captured, read_pct, text, last_percent, use_luma, box)
            if unlikely is None:
                self._box_is_text = False
                unlikely = (read_pct, text, box, use_luma)
        if unlikely is None:
            return None, first_text, None, prefer_luma
        pct, text, box, look = unlikely
        return self._from_ocr(captured, pct, text, last_percent, look, box)

    def _from_ocr(
        self, captured: Image.Image, pct: float, text: str, last_percent: float | None, look: "Look",
        box: tuple[int, int, int, int] | None,
    ) -> tuple[float, str, tuple[int, int, int, int] | None, "Look"]:
        self._note_decimals(text)
        self._learn_font(captured, pct, last_percent, look)
        return pct, text, box, look

    def read_percent(
        self,
        captured: Image.Image,
        last_percent: float | None = None,
    ) -> tuple[float | None, str]:
        pct, text, _bbox, _used_luma = self.read_percent_with_meta(captured, last_percent=last_percent)
        return pct, text

    def close(self) -> None:
        try:
            self._loop.close()
        except Exception:
            pass


@dataclass
class ScreenReading:
    percent: float | None
    raw_text: str
    should_mute: bool
    is_playing: bool
    status_text: str
    preview_image: Image.Image | None
    scan_ms: float = 0.0
    level_name_candidate: str | None = None
    level_detection_error: str | None = None
    consecutive_missed_reads: int = 0
    level_label_raw: str | None = None
    # The % has stopped moving (you died or paused): from the debouncer.
    stalled: bool = False
    # ...for longer than a respawn takes: a pause, not a death.
    paused: bool = False
    # Past the mute %, waiting for the next reading to agree before muting.
    confirming_mute: bool = False


class ScreenTestSession:
    """Tracks a timed dry-run test window showing percentages seen on screen."""

    def __init__(self, duration_s: float = 30.0) -> None:
        self.duration_s = float(duration_s)
        self.active = False
        self.completed = False
        self.start_time = 0.0
        self.total_frames = 0
        self.valid_reads = 0
        self.peak_percent: float | None = None
        self.last_percent: float | None = None
        self.samples: list[tuple[float, float | None]] = []
        self.milestones: list[str] = []
        self._last_milestone_pct: float | None = None

    def start(self, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        self.active = True
        self.completed = False
        self.start_time = ts
        self.total_frames = 0
        self.valid_reads = 0
        self.peak_percent = None
        self.last_percent = None
        self.samples = []
        self.milestones = []
        self._last_milestone_pct = None

    def stop(self) -> None:
        if self.active:
            self.active = False
            self.completed = True

    def elapsed_seconds(self, now: float | None = None) -> float:
        if not self.active and not self.completed:
            return 0.0
        ts = time.monotonic() if now is None else now
        return max(0.0, min(self.duration_s, ts - self.start_time))

    def remaining_seconds(self, now: float | None = None) -> float:
        if not self.active:
            return 0.0
        return max(0.0, self.duration_s - self.elapsed_seconds(now))

    def record(self, percent: float | None, now: float | None = None) -> bool:
        """Record a reading; returns True if the session just finished its duration."""
        if not self.active:
            return False
        ts = time.monotonic() if now is None else now
        elapsed = ts - self.start_time
        if elapsed >= self.duration_s:
            self.active = False
            self.completed = True
            return True

        self.total_frames += 1
        self.samples.append((elapsed, percent))
        if percent is not None:
            self.valid_reads += 1
            self.last_percent = percent
            if self.peak_percent is None or percent > self.peak_percent:
                self.peak_percent = percent

            should_log = (
                self._last_milestone_pct is None
                or abs(percent - self._last_milestone_pct) >= 1.5
                or (percent == 0.0 and self._last_milestone_pct > 1.0)
            )
            if should_log:
                self._last_milestone_pct = percent
                self.milestones.append(f"[{elapsed:4.1f}s]  {percent:.2f}%")
        return False

    def summary(self) -> tuple[bool, str, str]:
        if self.valid_reads >= 3 and self.peak_percent is not None:
            return (
                True,
                f"Passed — GD Quiet can see your screen! (Peak: {self.peak_percent:.2f}%)",
                f"Captured {self.valid_reads} valid percentage readings across {self.total_frames} checks.",
            )
        if self.valid_reads > 0 and self.peak_percent is not None:
            return (
                False,
                f"Low detections ({self.valid_reads} read(s), peak {self.peak_percent:.2f}%)",
                "Try Windowed or Borderless mode in GD, or use Pick Screen Region in Screen Capture.",
            )
        return (
            False,
            "No percentage detected during test",
            "Check that GD is in Borderless/Windowed mode with 'Show Percentage' ON, or pick the % box manually.",
        )


@dataclass
class LevelLabelProbe:
    """Result of a one-off "Test detection" scan of the level-label box."""

    name: str | None
    raw_text: str
    image: Image.Image | None
    problem: str = ""


def _crop_around(img: Image.Image, lines: list[OcrLine], prefer_y: float | None) -> Image.Image:
    """Trim a tall scan strip to the band around the picked label for the Test preview."""
    if img.height <= 200:
        return img
    candidates = level_label_candidates(lines, max(10.0, img.width * 0.02))
    if candidates:
        line = (
            min(candidates, key=lambda c: abs(c[1].cy - prefer_y))[1] if prefer_y is not None else candidates[0][1]
        )
        center = line.cy
    else:
        center = prefer_y if prefer_y is not None else img.height / 2.0
    half = 90
    top = int(max(0, min(img.height - 2 * half, center - half)))
    return img.crop((0, top, img.width, min(img.height, top + 2 * half)))


def find_level_label_box(
    target_process: str, scans: int = 4
) -> tuple[dict[str, Any] | None, str, str]:
    """Find the Eclipse level label on screen and return a box around it.

    Scans the left 45% of the game window a few times, takes the level label
    seen most often (labels with a level ID win over plain text), and returns
    (window-relative region, label text, problem). The region is None when
    nothing was found; `problem` then says why.
    """
    win = find_window_client_rect(target_process)
    if win is None:
        return None, "", f"Geometry Dash ({target_process}) isn't open, or its window can't be found."
    wx, wy, ww, wh = win
    area = {"left": wx, "top": wy, "width": max(80, int(ww * 0.45)), "height": max(80, wh)}
    if not region_shows_process(area, target_process):
        return None, "", "Another window is covering Geometry Dash. Bring the game to the front and try again."
    ocr = WinRtPercentOcr()
    found: list[tuple[str, OcrLine]] = []
    try:
        if not ocr.available():
            return None, "", "Windows OCR isn't available. Install an OCR language pack in Windows settings."
        with mss.MSS() as sct:
            for i in range(max(1, scans)):
                lines, img = read_level_label_lines(sct, ocr, area, target_process)
                candidates = level_label_candidates(lines, max(10.0, img.width * 0.02))
                with_id = [c for c in candidates if split_level_id(c[0])[1]]
                found.extend(with_id or candidates)
                if i + 1 < scans:
                    time.sleep(0.2)
    finally:
        ocr.close()
    if not found:
        return None, "", (
            "Couldn't find a level label. Start playing a level (not paused) with the Eclipse "
            "{levelName} ({levelID}) label showing, then try again."
        )
    best_label = max(found, key=lambda c: sum(same_level_label(c[0], o[0]) for o in found))[0]
    matching = sorted((ln for lbl, ln in found if same_level_label(lbl, best_label)), key=lambda ln: ln.cy)
    line = matching[len(matching) // 2]
    pad_x, pad_y = 8.0, max(6.0, line.h * 0.5)
    left = max(0.0, line.x - pad_x)
    top = max(0.0, line.y - pad_y)
    width = min(ww - left, max(line.w + 80.0, 160.0))
    height = min(wh - top, line.h + 2 * pad_y)
    region = {
        "kind": "window_rel",
        "rx": round(left / ww, 5),
        "ry": round(top / wh, 5),
        "rw": round(width / ww, 5),
        "rh": round(height / wh, 5),
    }
    return region, best_label, ""


def probe_level_label(region: dict[str, Any] | None, target_process: str, scans: int = 3) -> LevelLabelProbe:
    """Scan the label box a few times right now and report what was read.

    Runs on the calling thread with its own OCR engine. The name is the read
    that agrees with the most other reads, so one bad frame doesn't decide it.
    """
    ocr = WinRtPercentOcr()
    try:
        if not ocr.available():
            return LevelLabelProbe(None, "", None, "Windows OCR isn't available. Install an OCR language pack in Windows settings.")
        area, prefer_y = level_label_scan_area(region, target_process)
        if area is None:
            return LevelLabelProbe(None, "", None, f"Geometry Dash ({target_process}) isn't open, or its window can't be found.")
        covered = not region_shows_process(area, target_process)
        names: list[str] = []
        raws: list[str] = []
        image: Image.Image | None = None
        with mss.MSS() as sct:
            for i in range(max(1, scans)):
                lines, img = read_level_label_lines(sct, ocr, area, target_process)
                if image is None:
                    image = _crop_around(img, lines, prefer_y)
                raws.append(" | ".join(line.text for line in lines))
                name = pick_level_name(lines, align_tolerance=max(10.0, img.width * 0.02), prefer_y=prefer_y)
                if name:
                    names.append(name)
                if i + 1 < scans:
                    time.sleep(0.15)
        raw = next((r for r in raws if r), "")
        if covered:
            return LevelLabelProbe(
                None,
                raw,
                image,
                "Another window is covering Geometry Dash where the label is. Bring the game to the front "
                "(or move the other window), then test again. Levels aren't read while the game is covered.",
            )
        if not names:
            problem = (
                "Text was found, but none of it looks like a level name."
                if raw
                else "No text found in the box. Make sure the {levelName} label is showing and the box covers it."
            )
            return LevelLabelProbe(None, raw, image, problem)
        best = max(names, key=lambda n: sum(level_name_similarity(n, other) >= LevelNameTracker.SIMILAR for other in names))
        return LevelLabelProbe(best, raw, image)
    finally:
        ocr.close()


def _gd_version(cfg: dict[str, Any]) -> str:
    """The Geometry Dash version picked for memory reading ("auto" if unknown)."""
    from memory_reader import GD_VERSIONS

    version = str(cfg.get("memory_gd_version") or "auto")
    return version if version in GD_VERSIONS else "auto"


class ScreenPercentWatcher:
    """Background loop capturing the GD window or screen region and running Windows OCR."""

    def __init__(
        self,
        get_settings: Callable[[], dict[str, Any]],
        on_reading: Callable[[ScreenReading], None],
        on_level_result: Callable[[str | None, str | None, str | None, str], None] | None = None,
    ) -> None:
        """`on_level_result(candidate, raw_text, error, status)` is called from the level-label
        thread after every scan. Without it, results ride along on the next ScreenReading."""
        self._get_settings = get_settings
        self._on_reading = on_reading
        self._on_level_result = on_level_result
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._debouncer = PercentStateDebouncer()
        self._level_name_tracker = LevelNameTracker()
        self._memory: Any = None
        self._level_memory: Any = None
        # The level last read from game memory (a memory_reader.LevelInfo with GD's
        # own stats) and the label it was posted under; None in menus.
        self.memory_level_info: Any = None
        self.memory_level_label: str | None = None
        # Start positions (the Start positions tab, beta): read once per level from game
        # memory, unpacked on their own thread. (name, level ID, LevelStartPositions).
        self.start_positions: Any = None
        self.start_positions_status = "off"   # off | waiting | reading | not_found | ok
        # Platformer tab: whether the level being played is a platformer level, read from
        # its data in memory once per level: ((name, level ID), True/False), or None.
        self.level_platformer: tuple[tuple[str, int], bool] | None = None
        self.platformer_checkpoints: int | None = None   # (experimental: see read_checkpoints)
        self._pm_ident: tuple[str, int] | None = None
        self._pm_tries = 0
        self._pm_next_at = 0.0
        self._pm_busy = False
        self._sp_ident: tuple[str, int] | None = None
        self._sp_tries = 0
        self._sp_next_at = 0.0
        self._sp_done = False
        self._sp_busy = False
        # Set by "Search again": each thread rebuilds its reader on its next read.
        self._rescan_memory = False
        self._rescan_level_memory = False
        self._level_lock = threading.Lock()
        self._level_pending_candidate: str | None = None
        self._level_pending_raw: str | None = None
        self._level_pending_error: str | None = None
        self._level_thread: threading.Thread | None = None
        # When the whole capture was last read after the narrow band around the %
        # missed (see _scan_image).
        self._full_scan_at = 0.0
        self._hit_at = 0.0   # when _scan_image last found a %
        self._quick_luma = False   # the preprocessing the next quick (menu) read uses

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._level_thread = threading.Thread(target=self._level_loop, daemon=True)
        self._level_thread.start()

    def stop(self) -> None:
        self._stop.set()

    FULL_SCAN_RECENT_S = 2.0   # a % seen this recently: the whole capture is read every frame
    FULL_SCAN_EVERY_S = 1.0    # otherwise at most this often
    FULL_SCAN_IDLE_EVERY_S = 3.0   # ...and after LONG_IDLE_AFTER_S in the menus, this often

    # Never spend more than about half the time reading the screen: after each read,
    # wait at least as long as it took (up to MAX_BUSY_WAIT_S). Slow PCs then read a
    # little less often instead of keeping a CPU core busy and lagging the game.
    MAX_BUSY_WAIT_S = 0.25
    # No % for this long (in the menus): read the screen at most every LONG_IDLE_WAIT_S.
    LONG_IDLE_AFTER_S = 10.0
    LONG_IDLE_WAIT_S = 0.5

    def _scan_image(
        self,
        ocr: WinRtPercentOcr,
        img: Image.Image,
        *,
        auto_roi: bool,
        last_x_frac: float | None,
        prefer_luma: bool,
    ) -> tuple[float | None, str, float | None, bool]:
        last_pct = self._debouncer.last_percent
        now = time.monotonic()
        seen_at = max(self._debouncer.last_seen_at, self._hit_at)
        recently_seen = seen_at > 0 and now - seen_at < self.FULL_SCAN_RECENT_S
        # In the menus (no % for LONG_IDLE_AFTER_S): one OCR pass a read, alternating the
        # preprocessing. Not sooner: mid-run the % can be hard to read for a few seconds,
        # and that's when every pass is needed.
        quick = now - seen_at >= self.LONG_IDLE_AFTER_S
        if quick:
            self._quick_luma = not self._quick_luma
            prefer_luma = self._quick_luma
        if auto_roi and img.width >= 700:
            band_w = max(480, int(img.width * 0.48))
            center_frac = 0.50 if last_x_frac is None else last_x_frac
            x0 = max(0, min(img.width - band_w, int(center_frac * img.width) - (band_w // 2)))
            x1 = min(img.width, x0 + band_w)
            roi = img.crop((x0, 0, x1, img.height))
            pct, raw_text, bbox, used_luma = ocr.read_percent_with_meta(
                roi,
                last_percent=last_pct,
                prefer_luma=prefer_luma,
                quick=quick,
            )
            if pct is not None and bbox is not None:
                self._hit_at = time.monotonic()
                hit_frac = (x0 + (bbox[0] + bbox[2]) * 0.5) / img.width
                return pct, raw_text, hit_frac, used_luma
            if x0 == 0 and x1 == img.width:
                return None, raw_text, last_x_frac, prefer_luma
            # The band missed. Reading the whole capture as well doubles the OCR, so
            # in the menus (no % seen for a while) do it at most once a second.
            every = self.FULL_SCAN_EVERY_S if now - seen_at < self.LONG_IDLE_AFTER_S else self.FULL_SCAN_IDLE_EVERY_S
            if not recently_seen and now - self._full_scan_at < every:
                return None, raw_text, last_x_frac, prefer_luma
            self._full_scan_at = now

        pct, raw_text, bbox, used_luma = ocr.read_percent_with_meta(
            img,
            last_percent=last_pct,
            prefer_luma=prefer_luma,
            quick=quick,
        )
        if pct is not None and bbox is not None:
            self._hit_at = time.monotonic()
            hit_frac = ((bbox[0] + bbox[2]) * 0.5) / max(1, img.width)
            return pct, raw_text, hit_frac, used_luma
        return None, raw_text, last_x_frac, prefer_luma

    @staticmethod
    def _scan_level_label(
        sct: Any,
        ocr: WinRtPercentOcr,
        region: dict[str, Any] | None,
        target_process: str,
    ) -> tuple[str | None, str | None, str]:
        """OCR the Eclipse level-name label.

        Returns (level label or None, raw OCR text or None, status) where status is
        "ok", "no_window" (game not found) or "covered" (another window is on top
        of the label area, so its text must not be read as a level name).
        """
        area, prefer_y = level_label_scan_area(region, target_process)
        if area is None:
            return None, None, "no_window"
        if not region_shows_process(area, target_process):
            return None, None, "covered"
        lines, img = read_level_label_lines(sct, ocr, area, target_process)
        raw = "\n".join(line.text for line in lines)
        tolerance = max(10.0, img.width * 0.02)
        return pick_level_name(lines, align_tolerance=tolerance, prefer_y=prefer_y), raw, "ok"

    def _post_level_result(
        self, candidate: str | None, raw: str | None, error: str | None, status: str = "ok"
    ) -> None:
        if self._on_level_result is not None:
            try:
                self._on_level_result(candidate, raw, error, status)
            except Exception as exc:
                try:
                    from diagnostics import log

                    log().error("Handling a level reading failed: %s", exc, exc_info=True)
                except Exception:
                    pass
            return
        with self._level_lock:
            if candidate:
                self._level_pending_candidate = candidate
            if raw is not None:
                self._level_pending_raw = raw
            self._level_pending_error = error

    def _take_level_result(self) -> tuple[str | None, str | None, str | None]:
        with self._level_lock:
            result = (self._level_pending_candidate, self._level_pending_raw, self._level_pending_error)
            self._level_pending_candidate = None
            self._level_pending_raw = None
            self._level_pending_error = None
        return result

    def _memory_reader(self, cfg: dict[str, Any], target_process: str) -> Any:
        """The % memory reader, when the warning was accepted and % reading is on.
        (Its own GameLevelReader: the level thread uses another one.)"""
        if not (cfg.get("memory_reading_accepted", False) and cfg.get("memory_read_percent", False)):
            if self._memory is not None:
                self._memory.close()
                self._memory = None
            return None
        version = _gd_version(cfg)
        if self._rescan_memory and self._memory is not None:
            self._rescan_memory = False
            self._memory.close()
            self._memory = None
        if self._memory is None or self._memory.process_name != (target_process or "").lower() or getattr(
            self._memory, "version", "auto"
        ) != version:
            if self._memory is not None:
                self._memory.close()
            try:
                from memory_reader import GameLevelReader

                self._memory = GameLevelReader(target_process, version=version)
            except Exception:
                self._memory = None
        return self._memory

    @property
    def memory_status(self) -> tuple[str, str] | None:
        memory = self._memory
        return (memory.status, memory.message) if memory is not None else None

    def request_memory_rescan(self) -> None:
        """"Search again": find everything in Geometry Dash's memory from scratch."""
        try:
            from memory_reader import forget_found_layouts

            forget_found_layouts()
        except Exception:
            pass
        self._rescan_memory = self._rescan_level_memory = True

    def memory_report(self) -> list[str]:
        """What each memory reader found, for the "Copy memory report" button."""
        lines = []
        for title, reader in (("% reader", self._memory), ("Level reader", self._level_memory)):
            if reader is None:
                lines.append(f"{title}: off")
                continue
            layout = getattr(reader, "layout", None)

            def off(value: Any, plus: bool = True) -> str:
                if not isinstance(value, int):
                    return "—"   # not found (yet)
                return ("+" if plus else "") + hex(value)

            label = getattr(reader, "_label", None)
            lines += [
                f"{title}: {getattr(reader, 'status', '?')} - {getattr(reader, 'message', '')}",
                f"  process {getattr(reader, 'process_name', '?')}, picked version {getattr(reader, 'version', '?')}, "
                f"{getattr(reader, 'bits', None) or '?'}-bit, layout {layout}",
                f"  in level: {getattr(reader, 'in_level', None)}",
                "  found: GameManager static " + off(getattr(reader, "_gm_static", None), plus=False)
                + ", PlayLayer " + off(getattr(reader, "_play_off", None))
                + ", level " + off(getattr(reader, "_level_off", None))
                + ", name " + off(getattr(reader, "_name_off", None))
                + ", ID " + off(getattr(reader, "_id_off", None))
                + ", difficulty " + off(getattr(reader, "_meta_off", None))
                + ", face " + off(getattr(reader, "_face_off", None))
                + ", stats " + off(getattr(reader, "_stats_off", None))
                + ", objects " + off(getattr(reader, "_data_off", None))
                + ", % label " + (f"+{hex(label[0])}/+{hex(label[1])}" if isinstance(label, tuple) else "—"),
            ]
        info = self.memory_level_info
        if info is not None:
            lines.append(f"Last level read: {info}")
        return lines

    @property
    def in_level(self) -> bool | None:
        """From game memory: True in a level, False in the menus, None if unknown."""
        for reader in (self._memory, self._level_memory):
            value = getattr(reader, "in_level", None)
            if isinstance(value, bool):
                return value
        return None

    @property
    def memory_bits(self) -> int | None:
        """32 or 64 for the Geometry Dash being read from memory, if known."""
        for reader in (self._memory, self._level_memory):
            bits = getattr(reader, "bits", None)
            if bits:
                return int(bits)
        return None

    @property
    def level_memory_status(self) -> tuple[str, str] | None:
        memory = self._level_memory
        return (memory.status, memory.message) if memory is not None else None

    def _level_memory_reader(self, cfg: dict[str, Any], target_process: str) -> Any:
        """The level memory reader, when the warning was accepted and level ID or name reading is on."""
        wanted = cfg.get("memory_reading_accepted", False) and (
            cfg.get("memory_read_level_id", False) or cfg.get("memory_read_level_name", False)
        )
        if not wanted:
            if self._level_memory is not None:
                self._level_memory.close()
                self._level_memory = None
            return None
        version = _gd_version(cfg)
        if self._rescan_level_memory and self._level_memory is not None:
            self._rescan_level_memory = False
            self._level_memory.close()
            self._level_memory = None
        if self._level_memory is None or self._level_memory.process_name != (target_process or "").lower() or getattr(
            self._level_memory, "version", "auto"
        ) != version:
            if self._level_memory is not None:
                self._level_memory.close()
            try:
                from memory_reader import GameLevelReader

                self._level_memory = GameLevelReader(target_process, version=version)
            except Exception:
                self._level_memory = None
        return self._level_memory

    def _read_level_from_memory(self, cfg: dict[str, Any], target_process: str) -> tuple[bool, str | None]:
        """(used, label). used=False means memory can't answer: read the Eclipse label instead.
        label is "{name} ({id})", the name or ID alone, or None in menus."""
        reader = self._level_memory_reader(cfg, target_process)
        if reader is None:
            self._forget_platformer()
            return False, None
        try:
            info = reader.read()
        except Exception:
            info = None
            reader_failed = True
        else:
            reader_failed = False
        stuck = getattr(self, "_level_stuck", None)
        if stuck is None:
            from diagnostics import StuckWatch

            stuck = self._level_stuck = StuckWatch("Level detection (game memory)")
        # Waiting with the game open (not in the menus, not closed): written in the log after 30 s.
        stuck.update(info is None and not reader_failed and reader.status == "unavailable" and getattr(reader, "_pid", None) is not None,
                     getattr(reader, "message", ""))
        if info is None:
            self.memory_level_info = self.memory_level_label = None
            self._forget_platformer()   # (menus, the game closed, or memory not answering)
            if not reader_failed and reader.status == "menu":
                self._sp_ident, self._sp_done = None, False   # left the level: read it again next time
                if self.start_positions_status != "off":
                    self.start_positions_status = "waiting"
            return (not reader_failed and reader.status == "menu"), None
        with_difficulty = bool(cfg.get("memory_read_difficulty", True))
        label = memory_level_label(
            info.name, info.level_id,
            bool(cfg.get("memory_read_level_name", False)), bool(cfg.get("memory_read_level_id", False)),
            getattr(info, "stars", None) if with_difficulty else None,
            getattr(info, "difficulty", None) if with_difficulty else None,
        )
        if label is not None and getattr(info, "level_id", 1) == 0:
            label.local = True
        self.memory_level_info = info
        self.memory_level_label = str(label) if label else None
        self._maybe_read_start_positions(cfg, reader, info)
        self._maybe_read_platformer(cfg, reader, info)
        return True, label

    SP_RETRY_S = 2.0   # the level's objects not found yet (still loading): look again after this
    SP_TRIES = 4

    def _maybe_read_start_positions(self, cfg: dict[str, Any], reader: Any, info: Any) -> None:
        """Read the start positions of the level being played, once per level (when
        "Read start positions" is on). The read is one copy of a few MB; unpacking and
        going through the objects happens on its own thread."""
        if not cfg.get("startpos_read", False):
            self.start_positions_status = "off"
            self._sp_ident, self._sp_done = None, False
            return
        ident = (str(getattr(info, "name", "") or ""), int(getattr(info, "level_id", 0) or 0))
        if ident != self._sp_ident:
            self._sp_ident, self._sp_tries, self._sp_next_at, self._sp_done = ident, 0, 0.0, False
            self.start_positions_status = "reading"
        now = time.monotonic()
        if self._sp_done or self._sp_busy or self._sp_tries >= self.SP_TRIES or now < self._sp_next_at:
            return
        self._sp_tries += 1
        self._sp_next_at = now + self.SP_RETRY_S
        try:
            data = reader.read_level_data()
        except Exception:
            data = None
        if not data:
            self.start_positions_status = "not_found" if self._sp_tries >= self.SP_TRIES else "reading"
            return
        self._sp_busy = True
        threading.Thread(target=self._parse_start_positions, args=(ident, data), daemon=True,
                         name="start positions").start()

    def _forget_platformer(self) -> None:
        self._pm_ident, self.level_platformer, self.platformer_checkpoints = None, None, None

    def _maybe_read_platformer(self, cfg: dict[str, Any], reader: Any, info: Any) -> None:
        """Platformer tab (when it's on): is this level a platformer level (once per level),
        and how many checkpoints has the run reached (each time, for "after a checkpoint")."""
        if not cfg.get("platformer_enabled", False):
            self._forget_platformer()
            return
        ident = (str(getattr(info, "name", "") or ""), int(getattr(info, "level_id", 0) or 0))
        if ident != self._pm_ident:
            self._pm_ident, self._pm_tries, self._pm_next_at = ident, 0, 0.0
            self.level_platformer, self.platformer_checkpoints = None, None
        known = self.level_platformer
        if known is not None and known[0] == ident:
            if known[1] and cfg.get("platformer_mode") == "checkpoints":
                try:
                    self.platformer_checkpoints = reader.read_checkpoints()
                except Exception:
                    self.platformer_checkpoints = None
            return
        now = time.monotonic()
        if self._pm_busy or self._pm_tries >= self.SP_TRIES or now < self._pm_next_at:
            return
        self._pm_tries += 1
        self._pm_next_at = now + self.SP_RETRY_S
        try:
            data = reader.read_level_data()
        except Exception:
            data = None
        if not data:
            return
        self._pm_busy = True
        threading.Thread(target=self._parse_platformer, args=(ident, data), daemon=True, name="platformer").start()

    def _parse_platformer(self, ident: tuple[str, int], data: bytes) -> None:
        try:
            from start_positions import decode_level_data, is_platformer

            text = decode_level_data(data)
            found = is_platformer(text) if text else None
        except Exception:
            found = None
        finally:
            self._pm_busy = False
        if found is not None and ident == self._pm_ident:
            self.level_platformer = (ident, found)

    def _parse_start_positions(self, ident: tuple[str, int], data: bytes) -> None:
        try:
            from start_positions import decode_level_data, parse_level

            text = decode_level_data(data)
            # (time.sleep(0) between chunks: the % reading never waits on a big level.)
            found = parse_level(text, pause=lambda: time.sleep(0)) if text else None
        except Exception:
            found = None
        finally:
            self._sp_busy = False
        if ident != self._sp_ident:
            return   # left that level meanwhile
        if found is None or not found.objects:
            self.start_positions_status = "not_found" if self._sp_tries >= self.SP_TRIES else "reading"
            return
        self._sp_done = True
        self.start_positions = (ident[0], ident[1], found)
        self.start_positions_status = "ok"

    def _update_mute_state(
        self, pct: float | None, threshold: float, unmute_at_100: bool, left_level: bool,
        unmute_on_death: bool = False, mute_until: float | None = None, unmute_on_pause: bool | None = None,
        confirm_mute: bool = False,
    ) -> tuple[bool, bool]:
        """(should_mute, is_playing) for this frame.

        A missing % normally holds the mute for a moment (it can go unreadable
        mid-run). When game memory shows you've left the level there's nothing
        to wait for, so audio comes back straight away.
        """
        if pct is None and left_level:
            self._debouncer.reset()
            return False, False
        return self._debouncer.update(
            pct, threshold=threshold, unmute_at_100=unmute_at_100, unmute_on_death=unmute_on_death,
            mute_until=mute_until, unmute_on_pause=unmute_on_pause, confirm_mute=confirm_mute,
        )

    # Mid-level, once the label has been read: the level can't change until you leave it
    # (through a menu or the end screen, where the % isn't showing), so read it less often.
    PLAYING_LABEL_WAIT_S = 3.0

    def _level_scan_wait(self, last_label_at: float) -> float:
        """Scan every second while a label or a % has been seen recently; otherwise
        (no Eclipse label set up, or sitting in menus) back off to every 5 seconds.
        While playing a level whose label was just read, every PLAYING_LABEL_WAIT_S
        (each scan is ~100 ms of OCR: every second was ~10% of a core all level)."""
        now = time.monotonic()
        recently_labelled = now - last_label_at < 30.0
        seen_at = self._debouncer.last_seen_at
        recently_playing = seen_at > 0 and now - seen_at < 5.0
        if seen_at > 0 and now - seen_at < 1.0 and now - last_label_at < 2.0:
            return self.PLAYING_LABEL_WAIT_S
        return 1.0 if recently_labelled or recently_playing else 5.0

    def _level_loop(self) -> None:
        self._run_guarded(self._level_loop_once, "level reader", unmute=False)

    def _level_loop_once(self) -> None:
        """Reads the Eclipse level label about once a second on its own thread.

        It has its own OCR engine and screen grabber so the ~100 ms label scan
        never delays the percentage loop (and therefore never delays a mute).
        It runs whenever the level-label feature is on, even while % watching /
        muting is paused, so level profiles keep loading.
        """
        ocr = WinRtPercentOcr()
        last_label_at = 0.0
        last_memory_label: Any = None  # the last label read from memory (with stars and difficulty)
        try:
            with mss.MSS() as sct:
                while not self._stop.is_set():
                    cfg = self._get_settings()
                    if not cfg.get("level_label_enabled", False):
                        self._level_name_tracker.reset()
                        last_memory_label = None
                        self._forget_platformer()
                        self._level_memory_reader({}, "")
                        self._stop.wait(0.5)
                        continue
                    target_process = str(cfg.get("target_process") or "geometrydash.exe")
                    # Level ID / name from game memory overrule the Eclipse label when on.
                    used, label = self._read_level_from_memory(cfg, target_process)
                    if used:
                        self._level_name_tracker.reset()
                        # Compare stars and difficulty too: they can show up a read later than the name.
                        label_key = getattr(label, "key", label)
                        fresh = label if label and label_key != last_memory_label else None
                        if label:
                            last_label_at = time.monotonic()
                            last_memory_label = label_key
                        # "memory": exact, not OCR, so the app can auto-add it even without an ID.
                        self._post_level_result(fresh, f"memory: {label or '(not in a level)'}", None, "memory")
                        self._stop.wait(MEMORY_LEVEL_WAIT_S.get(str(cfg.get("memory_level_speed") or "normal"), 0.5))
                        continue
                    last_memory_label = None
                    if self._level_memory is not None and not cfg.get("memory_screen_fallback", True):
                        # Memory can't be read and screen reading is off as a backup.
                        self._post_level_result(None, None, None, "no_window")
                        self._stop.wait(1.0)
                        continue
                    if not ocr.available():
                        self._stop.wait(0.5)
                        continue
                    try:
                        title, raw, status = self._scan_level_label(
                            sct, ocr, cfg.get("level_label_region"), target_process
                        )
                    except Exception as exc:
                        self._post_level_result(None, None, str(exc), "error")
                    else:
                        if status == "no_window":
                            # Game window closed: re-arm so reopening the level reloads its profile.
                            self._level_name_tracker.reset()
                            self._post_level_result(None, None, None, status)
                        elif status == "covered":
                            # Don't feed the tracker; whatever is on top isn't the game.
                            self._post_level_result(None, None, None, status)
                        else:
                            if title:
                                last_label_at = time.monotonic()
                            self._post_level_result(self._level_name_tracker.update(title), raw, None, status)
                    self._stop.wait(self._level_scan_wait(last_label_at))
        finally:
            ocr.close()

    def _run(self) -> None:
        """Run the % loop, restarting it after an unexpected error.

        Without this, one exception (a failed config save, an OCR or capture
        error) would end the thread for good: watching would silently stop and
        audio could stay muted until GD Quiet was restarted.
        """
        self._run_guarded(self._run_loop, "screen watcher", unmute=True)

    def _run_guarded(self, loop: Callable[[], None], name: str, unmute: bool) -> None:
        while not self._stop.is_set():
            try:
                loop()
            except Exception as exc:
                try:
                    from diagnostics import log

                    log().error("The %s hit an error and is restarting: %s", name, exc, exc_info=True)
                except Exception:
                    pass
                if unmute:
                    self._debouncer.reset()
                    try:
                        self._on_reading(
                            ScreenReading(
                                percent=None,
                                raw_text="",
                                should_mute=False,
                                is_playing=False,
                                status_text=f"Screen watcher error, restarting: {exc}",
                                preview_image=None,
                            )
                        )
                    except Exception:
                        pass
                self._stop.wait(1.0)
            else:
                return

    def _run_loop(self) -> None:
        ocr = WinRtPercentOcr()
        try:
            with mss.MSS() as sct:
                last_preview_at = 0.0
                last_x_frac: float | None = None
                prefer_luma = False
                last_target_key: tuple[str, str] | None = None
                consecutive_missed_reads = 0
                last_good_rect: dict[str, int] | None = None
                last_good_rect_at = 0.0
                font_checked_at = 0.0

                while not self._stop.is_set():
                    cfg = self._get_settings()
                    enabled = bool(cfg.get("watch_enabled", True))
                    threshold = float(cfg.get("mute_at_percent", 50.0))
                    unmute_100 = bool(cfg.get("unmute_at_100", True))
                    unmute_death = bool(cfg.get("unmute_on_death", True))
                    unmute_pause = bool(cfg.get("unmute_on_pause", True))
                    zone_end = cfg.get("mute_zone_end")
                    zone_end = float(zone_end) if isinstance(zone_end, (int, float)) else None
                    zone_txt = f"{threshold:.0f}%" if zone_end is None else f"{threshold:.0f}-{zone_end:g}%"
                    watch_mode = str(cfg.get("watch_mode") or "auto_window")
                    target_process = str(cfg.get("target_process") or "geometrydash.exe")
                    self._debouncer.missing_timeout_s = max(
                        0.05, min(5.0, float(cfg.get("missing_timeout_s", 0.35)))
                    )
                    play_wait_s = max(0.005, min(0.5, float(cfg.get("scan_interval_playing_ms", 15)) / 1000.0))
                    idle_wait_s = max(0.01, min(1.0, float(cfg.get("scan_interval_idle_ms", 45)) / 1000.0))
                    preview_interval_s = max(0.05, min(2.0, float(cfg.get("preview_interval_ms", 250)) / 1000.0))
                    target_key = (watch_mode, target_process)
                    if target_key != last_target_key:
                        last_target_key = target_key
                        last_x_frac = None
                        ocr.font = None  # different game/window: relearn its font
                    # Load GD's own font for shape matching once the game is running
                    # (re-checked every 30 s until its folder is found).
                    now_font = time.monotonic()
                    if now_font - font_checked_at >= 30.0 and (ocr.font is None or not ocr.font.seeds):
                        font_checked_at = now_font
                        try:
                            from font_reader import reader_for_process

                            fresh = reader_for_process(target_process)
                            if ocr.font is not None:
                                fresh.learned = ocr.font.learned  # keep what was learned on screen
                            ocr.font = fresh
                        except Exception:
                            pass

                    if not enabled:
                        last_x_frac = None
                        last_good_rect = None
                        self._debouncer.reset()
                        self._on_reading(
                            ScreenReading(
                                percent=None,
                                raw_text="",
                                should_mute=False,
                                is_playing=False,
                                status_text="Screen watcher paused",
                                preview_image=None,
                            )
                        )
                        self._stop.wait(0.25)
                        continue

                    # % from game memory: no screen capture or OCR at all while it works.
                    memory = self._memory_reader(cfg, target_process)
                    if memory is not None:
                        frame_t0 = time.perf_counter()
                        try:
                            pct = memory.read_percent()
                        except Exception:
                            pct = None
                        if memory.status in ("ok", "menu"):
                            scan_ms = (time.perf_counter() - frame_t0) * 1000.0
                            should_mute, is_playing = self._update_mute_state(
                                pct, threshold, unmute_100,
                                left_level=memory.in_level is False and bool(cfg.get("memory_instant_unmute", True)),
                                unmute_on_death=unmute_death, unmute_on_pause=unmute_pause,
                                mute_until=zone_end,
                            )
                            consecutive_missed_reads = 0
                            level_name_candidate, level_label_raw, level_detection_error = self._take_level_result()
                            active_word = "DUCKED" if cfg.get("audio_mode") == "duck" else "MUTED"
                            state = active_word if should_mute else "UNMUTED"
                            if pct is not None:
                                status = f"Reading game memory • {pct:.2f}% (threshold {zone_txt}) • {state}"
                            else:
                                status = f"Reading game memory • not in a level • {state}"
                            self._on_reading(
                                ScreenReading(
                                    percent=pct,
                                    raw_text=f"memory: {pct:g}%" if pct is not None else "memory: (not in a level)",
                                    should_mute=should_mute,
                                    is_playing=is_playing,
                                    status_text=status,
                                    preview_image=None,
                                    scan_ms=scan_ms,
                                    level_name_candidate=level_name_candidate,
                                    level_detection_error=level_detection_error,
                                    consecutive_missed_reads=consecutive_missed_reads,
                                    level_label_raw=level_label_raw,
                                    stalled=self._debouncer.stalled,
                                    paused=self._debouncer.paused_at(),
                                )
                            )
                            memory_wait = MEMORY_READ_WAIT_S.get(str(cfg.get("memory_read_speed") or "normal"), play_wait_s)
                            self._stop.wait(memory_wait if is_playing else idle_wait_s)
                            continue
                        # Memory can't be read (GD closed or changed): read the screen meanwhile,
                        # unless that backup is turned off on the Game memory tab.
                        if not cfg.get("memory_screen_fallback", True):
                            self._debouncer.reset()
                            self._on_reading(
                                ScreenReading(
                                    percent=None,
                                    raw_text="",
                                    should_mute=False,
                                    is_playing=False,
                                    status_text=f"Game memory: {memory.message or 'unavailable'} (screen reading is off)",
                                    preview_image=None,
                                )
                            )
                            self._stop.wait(0.5)
                            continue

                    if not ocr.available():
                        last_good_rect = None
                        self._debouncer.reset()
                        self._on_reading(
                            ScreenReading(
                                percent=None,
                                raw_text="",
                                should_mute=False,
                                is_playing=False,
                                status_text="Windows OCR language pack unavailable",
                                preview_image=None,
                            )
                        )
                        self._stop.wait(1.0)
                        continue

                    rect, source_label = compute_capture_rect(
                        watch_mode=watch_mode,
                        target_process=target_process,
                        custom_region=cfg.get("custom_region"),
                    )

                    if rect is None:
                        # Grace period: reuse the last known rect briefly to avoid
                        # flickering when window lookup hiccups for a frame or two.
                        now_grace = time.monotonic()
                        if last_good_rect is not None and (now_grace - last_good_rect_at) < 2.0:
                            rect = last_good_rect
                        else:
                            last_good_rect = None
                            last_x_frac = None
                            self._debouncer.reset()
                            self._on_reading(
                                ScreenReading(
                                    percent=None,
                                    raw_text="",
                                    should_mute=False,
                                    is_playing=False,
                                    status_text=source_label,
                                    preview_image=None,
                                )
                            )
                            self._stop.wait(0.5)
                            continue

                    custom = cfg.get("custom_region")
                    tied_to_game = watch_mode != "custom_region" or (
                        isinstance(custom, dict) and custom.get("kind") == "window_rel"
                    )
                    if tied_to_game and not region_shows_process(rect, target_process):
                        # Another window is on top of the game here (alt-tabbed): reading it
                        # would read that window. A rising % in it (a download, a video) could
                        # mute your apps and record a fake run. Read as "no % visible" instead.
                        should_mute, is_playing = self._update_mute_state(
                            None, threshold, unmute_100, left_level=False,
                            unmute_on_death=unmute_death, unmute_on_pause=unmute_pause, mute_until=zone_end,
                        )
                        level_name_candidate, level_label_raw, level_detection_error = self._take_level_result()
                        self._on_reading(
                            ScreenReading(
                                percent=None,
                                raw_text="",
                                should_mute=should_mute,
                                is_playing=is_playing,
                                status_text="Geometry Dash is covered by another window: not reading the %",
                                preview_image=None,
                                level_name_candidate=level_name_candidate,
                                level_detection_error=level_detection_error,
                                level_label_raw=level_label_raw,
                            )
                        )
                        self._stop.wait(max(idle_wait_s, 0.25))
                        continue

                    frame_t0 = time.perf_counter()
                    try:
                        shot = sct.grab(rect)
                        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                        last_good_rect = dict(rect)
                        last_good_rect_at = time.monotonic()
                    except Exception as exc:
                        last_good_rect = None
                        self._debouncer.reset()
                        self._on_reading(
                            ScreenReading(
                                percent=None,
                                raw_text="",
                                should_mute=False,
                                is_playing=False,
                                status_text=f"Capture error: {exc}",
                                preview_image=None,
                            )
                        )
                        self._stop.wait(0.5)
                        continue

                    pct, raw_text, last_x_frac, prefer_luma = self._scan_image(
                        ocr,
                        img,
                        auto_roi=(watch_mode != "custom_region"),
                        last_x_frac=last_x_frac,
                        prefer_luma=prefer_luma,
                    )
                    scan_ms = (time.perf_counter() - frame_t0) * 1000.0
                    # Level reading from memory (its own thread) also knows when you're in the menus.
                    level_memory = self._level_memory
                    should_mute, is_playing = self._update_mute_state(
                        pct, threshold, unmute_100,
                        left_level=(
                            level_memory is not None and getattr(level_memory, "in_level", None) is False
                            and bool(cfg.get("memory_instant_unmute", True))
                        ),
                        unmute_on_death=unmute_death, unmute_on_pause=unmute_pause,
                        mute_until=zone_end, confirm_mute=True,   # read by OCR: a misread mustn't mute
                    )
                    consecutive_missed_reads = consecutive_missed_reads + 1 if pct is None else 0

                    now = time.monotonic()
                    level_name_candidate, level_label_raw, level_detection_error = self._take_level_result()

                    preview: Image.Image | None = None
                    if (now - last_preview_at) >= preview_interval_s:
                        last_preview_at = now
                        preview = img.copy()

                    if pct is not None:
                        active_word = "DUCKED" if cfg.get("audio_mode") == "duck" else "MUTED"
                        state = active_word if should_mute else "UNMUTED"
                        status = f"Watching {source_label} • {pct:.2f}% (threshold {zone_txt}) • {state}"
                    elif is_playing:
                        active_word = "DUCKED" if cfg.get("audio_mode") == "duck" else "MUTED"
                        state = active_word if should_mute else "UNMUTED"
                        status = f"Watching {source_label} • % unreadable, holding {state}"
                    else:
                        status = f"Watching {source_label} • no % visible (in menus or paused) • UNMUTED"

                    self._on_reading(
                        ScreenReading(
                            percent=pct,
                            raw_text=raw_text,
                            should_mute=should_mute,
                            is_playing=is_playing,
                            status_text=status,
                            preview_image=preview,
                            scan_ms=scan_ms,
                            level_name_candidate=level_name_candidate,
                            level_detection_error=level_detection_error,
                            consecutive_missed_reads=consecutive_missed_reads,
                            level_label_raw=level_label_raw,
                            stalled=self._debouncer.stalled,
                            paused=self._debouncer.paused_at(),
                            confirming_mute=self._debouncer.confirming,
                        )
                    )
                    base_wait = play_wait_s if is_playing else idle_wait_s
                    seen_at = max(self._debouncer.last_seen_at, self._hit_at)
                    if not is_playing and time.monotonic() - seen_at >= self.LONG_IDLE_AFTER_S:
                        # In the menus a while: a level starting is still seen within 0.5 s.
                        base_wait = max(base_wait, self.LONG_IDLE_WAIT_S)
                    self._stop.wait(max(base_wait, min(self.MAX_BUSY_WAIT_S, scan_ms / 1000.0)))
        finally:
            ocr.close()
