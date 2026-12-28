"""Difficulty faces and coins for the Levels tab, taken from the player's own Geometry Dash.

GD Quiet doesn't ship Geometry Dash's art. They're cut from the game's
sprite sheet (Resources/GJ_GameSheet03*.png and its .plist) on this PC, the
same way the % font is read from the game folder, and kept in GD Quiet's app
data folder so they still show when the game isn't running.
"""

from __future__ import annotations

import base64
import io
import json
import os
import plistlib
import re
import threading
import time
from pathlib import Path

from PIL import Image

# Difficulty key -> GD's sprite frame (faces without the name under them).
ICON_FRAMES = {
    "unrated": "diffIcon_00_btn_001.png",
    "easy": "diffIcon_01_btn_001.png",
    "normal": "diffIcon_02_btn_001.png",
    "hard": "diffIcon_03_btn_001.png",
    "harder": "diffIcon_04_btn_001.png",
    "insane": "diffIcon_05_btn_001.png",
    "hard_demon": "diffIcon_06_btn_001.png",
    "easy_demon": "diffIcon_07_btn_001.png",
    "medium_demon": "diffIcon_08_btn_001.png",
    "insane_demon": "diffIcon_09_btn_001.png",
    "extreme_demon": "diffIcon_10_btn_001.png",
    "auto": "diffIcon_auto_btn_001.png",
}
# Coin kind -> its frame, and the colour the game gives it (a bronze one is the silver one, tinted).
COIN_FRAMES = {
    "coin_gold": ("secretCoinUI_001.png", None),
    "coin_silver": ("secretCoinUI2_001.png", None),
    "coin_bronze": ("secretCoinUI2_001.png", (255, 175, 75)),
}
ALL_KEYS = (*ICON_FRAMES, *COIN_FRAMES)
COIN_SIZE = 64
# The game's coin has a thick white and a black ring around it: shown as small as in a row of the Levels
# list, they left hardly any room for the coin. This much of its width is kept: the coin itself.
COIN_KEEP = 0.86
SHEETS = ("GJ_GameSheet03-uhd", "GJ_GameSheet03-hd", "GJ_GameSheet03")
# Kept as big as the game's own (only ever made smaller): GD Replay shows a face at 120 px, and at
# 48 px (the size until 8.7.2) it was blurry. The saved copy says its size: an older, smaller one
# is cut again, from the game folder it remembers (or Steam's), without the game having to be open.
ICON_SIZE = 160
CACHE_FILE = "difficulty_icons.json"
CACHE_VERSION = 4


def _rect(frame: dict) -> tuple[int, int, int, int, bool] | None:
    """(x, y, w, h, rotated) of a sprite frame (plist format 2 or 3)."""
    rect = frame.get("textureRect") or frame.get("frame")
    if not isinstance(rect, str):
        return None
    nums = [int(n) for n in re.findall(r"-?\d+", rect)]
    if len(nums) != 4:
        return None
    rotated = bool(frame.get("textureRotated", frame.get("rotated", False)))
    return nums[0], nums[1], nums[2], nums[3], rotated


def _tinted(img: Image.Image, colour: tuple[int, int, int]) -> Image.Image:
    *rgb, alpha = img.split()
    return Image.merge("RGBA", [c.point([v * part // 255 for v in range(256)]) for c, part in zip(rgb, colour)] + [alpha])


def _coin_only(img: Image.Image) -> Image.Image:
    """The coin without the rings around it, its edge smooth. (No ImageDraw: older versions, which update
    packs run on, came without it.)"""
    w, h = img.size
    radius = min(w, h) * COIN_KEEP / 2
    cx, cy = (w - 1) / 2, (h - 1) / 2
    alpha = img.getchannel("A").tobytes()
    inside = bytes(
        round(alpha[y * w + x] * min(1.0, max(0.0, radius + 0.5 - ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5)))
        for y in range(h) for x in range(w)
    )
    out = img.copy()
    out.putalpha(Image.frombytes("L", (w, h), inside))
    left, top = max(0, round(w / 2 - radius)), max(0, round(h / 2 - radius))
    return out.crop((left, top, w - left, h - top))


def _data_url(img: Image.Image, size: int = ICON_SIZE) -> str:
    img = img.copy()
    img.thumbnail((size, size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def icons_from_game_folder(game_dir: Path | None) -> dict[str, str]:
    """{difficulty or coin: PNG data URL} cut from the game's sprite sheet, or {} if not found."""
    if game_dir is None:
        return {}
    resources = Path(game_dir) / "Resources"
    for sheet in SHEETS:
        plist_path, png_path = resources / f"{sheet}.plist", resources / f"{sheet}.png"
        if not (plist_path.is_file() and png_path.is_file()):
            continue
        try:
            with plist_path.open("rb") as fh:
                frames = plistlib.load(fh).get("frames") or {}
            with Image.open(png_path) as im:
                atlas = im.convert("RGBA")
        except Exception:
            continue
        icons: dict[str, str] = {}

        def cut(frame_name: str, atlas: Image.Image = atlas, frames: dict = frames) -> Image.Image | None:
            found = _rect(frames.get(frame_name) or {})
            if found is None:
                return None
            x, y, w, h, rotated = found
            # A rotated frame is stored turned 90 degrees clockwise in the sheet.
            tile = atlas.crop((x, y, x + (h if rotated else w), y + (w if rotated else h)))
            if rotated:
                tile = tile.rotate(90, expand=True)
            return tile

        for key, frame_name in ICON_FRAMES.items():
            tile = cut(frame_name)
            if tile is not None:
                icons[key] = _data_url(tile)
        for key, (frame_name, colour) in COIN_FRAMES.items():
            tile = cut(frame_name)
            if tile is not None:
                icons[key] = _data_url(_coin_only(tile if colour is None else _tinted(tile, colour)), COIN_SIZE)
        if icons:
            return icons
    return {}


def steam_game_folders() -> list[Path]:
    """Where Steam keeps Geometry Dash on this PC: its own folder and every library it lists."""
    roots = []
    for env in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(env)
        if base:
            roots.append(Path(base) / "Steam")
    libraries = list(roots)
    for root in roots:
        try:
            vdf = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', vdf):
            libraries.append(Path(m.group(1).replace("\\\\", "\\")))
    out, seen = [], set()
    for lib in libraries:
        folder = lib / "steamapps" / "common" / "Geometry Dash"
        if str(folder).lower() not in seen and (folder / "Resources").is_dir():
            seen.add(str(folder).lower())
            out.append(folder)
    return out


class DifficultyIcons:
    """Loads the faces once (from the running game, else from the saved copy)."""

    def __init__(self, cache_dir: Path) -> None:
        self._path = Path(cache_dir) / CACHE_FILE
        self._lock = threading.Lock()
        self._icons: dict[str, str] = {}
        self._loaded_cache = False
        self._stale = False          # (the saved copy is from before CACHE_VERSION: smaller faces)
        self._folder = ""            # (the game folder they were last cut from)
        # When each game folder was last cut from. Reading the sprite sheet means decoding
        # a 4096x4096 PNG (~0.4 s): with a face missing (an older GD naming it
        # differently) the page asked every 10 s, and it was decoded every time.
        self._tried: dict[str, float] = {}

    RETRY_SAME_FOLDER_S = 600.0

    def get(self, process_name: str = "geometrydash.exe") -> dict[str, str]:
        with self._lock:
            if len(self._icons) >= len(ALL_KEYS) and not self._stale:
                return dict(self._icons)
            if not self._loaded_cache:
                self._loaded_cache = True
                try:
                    saved = json.loads(self._path.read_text(encoding="utf-8"))
                    if isinstance(saved, dict) and saved.get("v") == CACHE_VERSION and isinstance(saved.get("icons"), dict):
                        self._icons = {k: v for k, v in saved["icons"].items() if k in ALL_KEYS and isinstance(v, str)}
                        self._folder = str(saved.get("folder") or "")
                    elif isinstance(saved, dict):
                        # (From before CACHE_VERSION: shown until new ones are cut, from the folder it
                        # says, if it says one.)
                        old = saved["icons"] if isinstance(saved.get("icons"), dict) else saved
                        self._icons = {k: v for k, v in old.items() if k in ALL_KEYS and isinstance(v, str)}
                        self._folder = str(saved.get("folder") or "")
                        self._stale = bool(self._icons)
                except Exception:
                    pass
                if len(self._icons) >= len(ALL_KEYS) and not self._stale:
                    return dict(self._icons)
            if not os.environ.get("GDQUIET_NO_GAME_ACCESS"):
                fresh, folder = self._cut(process_name)
                if fresh and (len(fresh) > len(self._icons) or (self._stale and len(fresh) >= len(self._icons))):
                    self._icons, self._stale, self._folder = fresh, False, str(folder)
                    try:
                        self._path.write_text(json.dumps({"v": CACHE_VERSION, "size": ICON_SIZE, "folder": self._folder, "icons": fresh}),
                                              encoding="utf-8")
                    except Exception:
                        pass
            return dict(self._icons)

    def _cut(self, process_name: str) -> tuple[dict[str, str], Path | None]:
        """The faces cut from the game folder: the running game's (then only that one: it's the game
        in use), else the one they were last cut from, else Steam's. Each folder is tried at most
        every RETRY_SAME_FOLDER_S: reading the sheet decodes a 4096x4096 PNG."""
        running = None
        try:
            from font_reader import game_folder_for_process

            running = game_folder_for_process(process_name)
        except Exception:
            pass
        folders: list[Path] = []
        if running is not None:
            folders.append(running)
        else:
            if self._folder:
                folders.append(Path(self._folder))
            try:
                folders += steam_game_folders()
            except Exception:
                pass
        now = time.monotonic()
        for folder in folders:
            key = str(folder).lower()
            if now - self._tried.get(key, -1e9) < self.RETRY_SAME_FOLDER_S:
                continue
            self._tried[key] = now
            try:
                fresh = icons_from_game_folder(folder)
            except Exception:
                fresh = {}
            if fresh:
                return fresh, folder
        return {}, None
