"""The Level details add-on: each saved level's creator, song, length and object count on the
Levels tab, looked up by its ID on Geometry Dash's level server (the same lookup GD Quiet
uses for difficulty: only the level ID is sent), once per level, kept on this PC."""

from __future__ import annotations

import threading
import time
import urllib.parse
import urllib.request
from typing import Any

from diagnostics import log
from addon_kit import cfg, data_file, load_json, save_json

GD_SERVER = "https://www.boomlings.com/database/getGJLevels21.php"
GD_SECRET = "Wmfd2893gb7"
LENGTHS = {0: "Tiny", 1: "Short", 2: "Medium", 3: "Long", 4: "XL", 5: "Platformer"}
OFFICIAL_SONGS = ("Stereo Madness", "Back On Track", "Polargeist", "Dry Out", "Base After Base", "Cant Let Go", "Jumper",
                  "Time Machine", "Cycles", "xStep", "Clutterfunk", "Theory of Everything", "Electroman Adventures",
                  "Clubstep", "Electrodynamix", "Hexagon Force", "Blast Processing", "Theory of Everything 2",
                  "Geometrical Dominator", "Deadlocked", "Fingerdash", "Dash")
GAP_S = 2.5            # between two lookups (the server is shared by everyone)
MAX_PER_RUN = 60
RETRY_S = 900.0       # a lookup that failed (no internet) is tried again after this long


def _fields(part: str, sep: str = ":") -> dict[str, str]:
    bits = part.split(sep)
    return {bits[i]: bits[i + 1] for i in range(0, len(bits) - 1, 2)}


def parse_details(text: str) -> dict[str, Any] | None:
    """The server's answer -> {"creator", "song", "length", "objects"} for the first level."""
    sections = str(text or "").split("#")
    if not sections or sections[0] in ("", "-1"):
        return None
    level = _fields(sections[0].split("|", 1)[0])
    if not level.get("1"):
        return None
    creators = {}
    if len(sections) > 1:
        for row in sections[1].split("|"):
            bits = row.split(":")
            if len(bits) >= 2:
                creators[bits[0]] = bits[1]
    song = ""
    custom = level.get("35") or "0"
    if custom not in ("", "0") and len(sections) > 2:
        for row in sections[2].split("~:~"):
            s = _fields(row, "~|~")
            if s.get("1") == custom:
                song = f"{s.get('2') or 'Song'}" + (f" by {s['4']}" if s.get("4") else "")
                break
        song = song or f"Song {custom}"
    elif custom in ("", "0"):
        try:
            song = OFFICIAL_SONGS[int(level.get("12") or 0)]
        except (ValueError, IndexError):
            song = ""
    try:
        length = LENGTHS.get(int(level.get("15") or 0), "")
    except ValueError:
        length = ""
    try:
        objects = int(level.get("45") or 0)
    except ValueError:
        objects = 0
    return {"creator": creators.get(level.get("6") or "", ""), "song": song, "length": length, "objects": objects}


class LevelInfo:
    PAGE_METHODS = ("level_details",)

    def __init__(self, app: Any) -> None:
        self.app = app
        self.path = data_file(app, "levelinfo")
        self.cache: dict[str, Any] = load_json(self.path, {})
        self._wanted: list[str] = []
        self._lock = threading.Lock()
        self._busy = False
        self._asked = 0
        self._not_before: dict[str, float] = {}   # IDs the server doesn't have (not again), or that failed

    def level_details(self, ids: Any) -> dict[str, Any]:
        """What's known for these level IDs ({id: details}); the rest are looked up in the
        background (the page asks again)."""
        if not cfg(self.app, "lab_levelinfo_on")["lab_levelinfo_on"]:
            return {"on": False, "details": {}}
        ids = [str(i) for i in (ids if isinstance(ids, list) else []) if str(i).isdigit()][:400]
        with self._lock:
            now = time.monotonic()
            missing = [i for i in ids if i not in self.cache and i not in self._wanted and now >= self._not_before.get(i, 0.0)]
            self._wanted.extend(missing)
            start = bool(self._wanted) and not self._busy and self._asked < MAX_PER_RUN
            if start:
                self._busy = True
        if start:
            threading.Thread(target=self._fetch_all, daemon=True, name="GDQuiet-LevelInfo").start()
        return {"on": True, "details": {i: self.cache[i] for i in ids if i in self.cache}}

    def _fetch_all(self) -> None:
        try:
            while self._asked < MAX_PER_RUN:
                with self._lock:
                    if not self._wanted:
                        return
                    level_id = self._wanted.pop(0)
                self._asked += 1
                try:
                    details = self._fetch(level_id)
                    again = float("inf")   # (deleted, or not a real ID: asking again used up every lookup)
                except Exception as exc:
                    log().info("Level details: %s couldn't be looked up: %s", level_id, exc)
                    details, again = None, time.monotonic() + RETRY_S
                with self._lock:
                    if details is None:
                        self._not_before[level_id] = again
                if details is not None:
                    with self._lock:
                        self.cache[level_id] = details
                        save_json(self.path, self.cache)
                time.sleep(GAP_S)
        finally:
            self._busy = False

    @staticmethod
    def _fetch(level_id: str) -> dict[str, Any] | None:
        """The level's details, or None if the server doesn't have it. Raises if it can't be asked."""
        import os

        if os.environ.get("GDQUIET_NO_DOWNLOADS"):
            return None
        data = urllib.parse.urlencode({"str": level_id, "type": "0", "secret": GD_SECRET, "gameVersion": "22",
                                       "binaryVersion": "42"}).encode()
        req = urllib.request.Request(GD_SERVER, data=data, headers={"User-Agent": "", "Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return parse_details(resp.read().decode("utf-8", "replace"))


DEFAULTS: dict[str, Any] = {"lab_levelinfo_on": False}


def make(app: Any) -> LevelInfo:
    return LevelInfo(app)
