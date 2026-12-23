"""The Daily levels add-on: Geometry Dash's daily and weekly levels right now (name, creator,
difficulty, stars, and when the next one comes), with one click to add one to your Levels.

Looked up on Geometry Dash's own server (only which level is today's is asked), at most every
half hour while its tab is open."""

from __future__ import annotations

import os
import threading
import time
import urllib.parse
import urllib.request
from typing import Any

from diagnostics import log

SERVER = "https://www.boomlings.com/database/"
SECRET = "Wmfd2893gb7"
FRESH_S = 30 * 60
RETRY_S = 5 * 60
DIFFS = {0: "Unrated", 10: "Easy", 20: "Normal", 30: "Hard", 40: "Harder", 50: "Insane"}
DEMONS = {3: "Easy Demon", 4: "Medium Demon", 0: "Hard Demon", 5: "Insane Demon", 6: "Extreme Demon"}


def _post(page: str, fields: dict[str, str]) -> str:
    data = urllib.parse.urlencode({**fields, "secret": SECRET, "gameVersion": "22", "binaryVersion": "42"}).encode()
    # (No User-Agent: Geometry Dash's server turns down ones it doesn't know.)
    req = urllib.request.Request(SERVER + page, data=data, headers={"User-Agent": "", "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.read().decode("utf-8", "replace")


def pairs(text: str) -> dict[str, str]:
    """Geometry Dash's "key:value:key:value" answer, as a dict."""
    parts = text.split(":")
    return {parts[i]: parts[i + 1] for i in range(0, len(parts) - 1, 2)}


def difficulty(level: dict[str, str]) -> str:
    try:
        if level.get("17") == "1":
            return DEMONS.get(int(level.get("43") or 0), "Demon")
        if level.get("25") == "1":
            return "Auto"
        return DIFFS.get(int(level.get("9") or 0), "Unrated")
    except ValueError:
        return "Unrated"


def parse_levels(text: str) -> list[dict[str, Any]]:
    """getGJLevels21's answer: [{"id", "name", "creator", "difficulty", "stars"}]."""
    if not text or text.startswith("-"):
        return []
    sections = text.split("#")
    creators = {}
    if len(sections) > 1:
        for row in sections[1].split("|"):
            bits = row.split(":")
            if len(bits) >= 2:
                creators[bits[0]] = bits[1]
    out = []
    for row in sections[0].split("|"):
        lv = pairs(row)
        if lv.get("1"):
            out.append({"id": lv["1"], "name": lv.get("2", ""), "creator": creators.get(lv.get("6", ""), ""),
                        "difficulty": difficulty(lv), "stars": int(lv.get("18") or 0) if (lv.get("18") or "").isdigit() else 0})
    return out


class Daily:
    PAGE_METHODS = ("state", "daily_refresh", "daily_add")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.levels: dict[str, dict[str, Any]] = {}   # "daily" / "weekly" -> level, with "left" (seconds) and "at"
        self.at = 0.0
        self.message = ""
        self._busy = False
        self._lock = threading.Lock()

    def _fetch(self) -> None:
        if os.environ.get("GDQUIET_NO_DOWNLOADS"):
            return
        found: dict[str, dict[str, Any]] = {}
        try:
            ids = {}
            for kind, weekly in (("daily", "0"), ("weekly", "1")):
                # (its number and seconds left; downloading level -1 / -2 gives the real level's ID)
                left_text = _post("getGJDailyLevel.php", {"weekly": weekly})
                left = int(left_text.split("|")[1]) if "|" in left_text and left_text.split("|")[1].isdigit() else 0
                lv = pairs(_post("downloadGJLevel22.php", {"levelID": "-1" if kind == "daily" else "-2"}).split("#")[0])
                if lv.get("1"):
                    ids[kind] = lv["1"]
                    found[kind] = {"id": lv["1"], "name": lv.get("2", ""), "left": left, "creator": "", "difficulty": difficulty(lv),
                                   "stars": int(lv.get("18") or 0) if (lv.get("18") or "").isdigit() else 0}
            if ids:
                for lv in parse_levels(_post("getGJLevels21.php", {"str": ",".join(ids.values()), "type": "10"})):
                    for kind, lid in ids.items():
                        if lid == lv["id"]:
                            found[kind].update({k: v for k, v in lv.items() if v})
        except Exception as exc:
            self.message = "Couldn't reach Geometry Dash's server."
            log().info("Daily levels: %s", exc)
            self.at = time.monotonic() - FRESH_S + RETRY_S   # (tried again in a few minutes, not on every look)
            return
        with self._lock:
            now = time.time()
            for v in found.values():
                v["at"] = now
            self.levels = found
            self.at = time.monotonic()
            self.message = "" if found else "Geometry Dash's server didn't say today's levels."

    def _refresh(self, force: bool = False) -> None:
        since = time.monotonic() - self.at if self.at else None
        stale = since is None or since >= FRESH_S or (since >= RETRY_S and any(
            v.get("left") and time.time() - v.get("at", 0) >= v["left"] for v in self.levels.values()))
        if (force or stale) and not self._busy:
            self._busy = True

            def run() -> None:
                try:
                    self._fetch()
                finally:
                    self._busy = False

            threading.Thread(target=run, daemon=True, name="GDQuiet-Daily").start()

    def daily_refresh(self) -> dict[str, Any]:
        self._refresh(force=True)
        return self.state()

    def daily_add(self, which: Any) -> dict[str, Any]:
        lv = self.levels.get(str(which or ""))
        if not lv:
            return {**self.state(), "added": ""}
        self.app.add_level(lv["name"], None, lv["id"])
        return {**self.state(), "added": lv["name"]}

    def state(self) -> dict[str, Any]:
        self._refresh()
        with self._lock:
            now = time.time()
            levels = {k: {**v, "left": max(0, int(v.get("left", 0) - (now - v.get("at", now))))} for k, v in self.levels.items()}
        return {"levels": levels, "loading": self._busy and not levels, "message": self.message}


DEFAULTS: dict[str, Any] = {}


def make(app: Any) -> Daily:
    return Daily(app)
