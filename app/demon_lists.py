"""Where a level is on Pointercrate's and AREDL's demon lists (Levels tab, off until
turned on), from their public lists: downloaded at most once a day and kept on this PC.

Only shown, never sent anywhere: GD Quiet doesn't submit records or anything else to
either list. Nothing about the player goes with the downloads (they're the same for
everyone).

Pointercrate: GET /api/v2/demons/listed/?limit=100&after=N, 100 a page by position
(1-75 the main list, 76-150 the extended list, the rest legacy). Each demon has
"position", "name", "level_id" (the in-game ID) and "requirement" (the % a record needs).
AREDL: GET /v2/api/aredl/levels, every level in one list, each with "position",
"level_id", "status" ("MainList" or "Legacy") and "two_player" (a level's two-player
version is listed too, under the same ID: the normal one wins)."""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from diagnostics import log

POINTERCRATE_URL = "https://pointercrate.com/api/v2/demons/listed/?limit=100&after={after}"
AREDL_URL = "https://api.aredl.net/v2/api/aredl/levels"
PC_MAIN = 75
PC_EXTENDED = 150
PC_MAX_PAGES = 20            # (2,000 positions: the list has about 730)
REFRESH_S = 24 * 3600.0      # once a day
RETRY_S = 30 * 60.0          # after a failed download
TIMEOUT_S = 20.0
MAX_BYTES = 8 * 1024 * 1024
USER_AGENT = "GDQuiet (level list positions)"


class ListError(Exception):
    pass


def _fetch(url: str) -> Any:
    if os.environ.get("GDQUIET_NO_DOWNLOADS"):   # (the tests: never the real sites)
        raise ListError("downloads are off")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ListError("the list is too big")
    return json.loads(data.decode("utf-8"))


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def parse_pointercrate(demons: Any) -> dict[str, list[int | None]]:
    """{level ID: [position, requirement %]} from Pointercrate's demons."""
    out: dict[str, list[int | None]] = {}
    for d in demons if isinstance(demons, list) else []:
        if not isinstance(d, dict):
            continue
        level_id, position = _int(d.get("level_id")), _int(d.get("position"))
        if level_id is None or position is None:
            continue
        key = str(level_id)
        if key not in out or position < (out[key][0] or 10**9):
            out[key] = [position, _int(d.get("requirement"))]
    return out


def parse_aredl(levels: Any) -> dict[str, list[Any]]:
    """{level ID: [position, legacy]} from AREDL's levels (the normal, not two-player, one)."""
    out: dict[str, list[Any]] = {}
    two_player: dict[str, list[Any]] = {}
    for lv in levels if isinstance(levels, list) else []:
        if not isinstance(lv, dict):
            continue
        level_id, position = _int(lv.get("level_id")), _int(lv.get("position"))
        if level_id is None or position is None:
            continue
        # ("status": "Legacy" is what the API sends, checked live; a "legacy": true too, in case.)
        entry = [position, str(lv.get("status") or "") == "Legacy" or lv.get("legacy") is True]
        into = two_player if lv.get("two_player") else out
        key = str(level_id)
        if key not in into or position < into[key][0]:
            into[key] = entry
    for key, entry in two_player.items():
        out.setdefault(key, entry)
    return out


def download_pointercrate(fetch: Callable[[str], Any] = _fetch) -> dict[str, list[int | None]]:
    demons: list[Any] = []
    after = 0
    for _ in range(PC_MAX_PAGES):
        page = fetch(POINTERCRATE_URL.format(after=after))
        if not isinstance(page, list):
            raise ListError("Pointercrate sent something unexpected")
        demons += page
        positions = [d.get("position") for d in page if isinstance(d, dict) and _int(d.get("position"))]
        if len(page) < 100 or not positions:
            break
        after = max(positions)
    return parse_pointercrate(demons)


def download_aredl(fetch: Callable[[str], Any] = _fetch) -> dict[str, list[Any]]:
    levels = fetch(AREDL_URL)
    if not isinstance(levels, list):
        raise ListError("AREDL sent something unexpected")
    return parse_aredl(levels)


def positions_for(lists: dict[str, Any], level_id: str) -> dict[str, Any] | None:
    """What the Levels tab shows for one level, or None when it's on neither list."""
    if not level_id:
        return None
    pc = (lists.get("pointercrate") or {}).get(level_id)
    aredl = (lists.get("aredl") or {}).get(level_id)
    if not pc and not aredl:
        return None
    out: dict[str, Any] = {}
    if pc:
        out["pc"] = pc[0]
        out["pc_part"] = "main" if pc[0] <= PC_MAIN else "extended" if pc[0] <= PC_EXTENDED else "legacy"
        out["pc_req"] = pc[1]
    if aredl:
        out["aredl"] = aredl[0]
        out["aredl_legacy"] = bool(aredl[1])
    return out


class DemonLists:
    """The two lists, kept in `path` and refreshed in the background when they're old."""

    def __init__(self, path: Path, fetch: Callable[[str], Any] = _fetch) -> None:
        self.path = path
        self._fetch = fetch
        self._lock = threading.Lock()
        self.data: dict[str, Any] = {"pointercrate": {}, "aredl": {}, "at": 0.0}
        self.rev = 0                # changes when the lists do (the Levels tab's cache)
        self.error = ""
        self._loaded = False
        self._busy = False
        self._tried_at = 0.0

    def _load(self) -> None:
        self._loaded = True
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(raw, dict):
            self.data = {
                "pointercrate": raw.get("pointercrate") if isinstance(raw.get("pointercrate"), dict) else {},
                "aredl": raw.get("aredl") if isinstance(raw.get("aredl"), dict) else {},
                "at": float(raw.get("at") or 0.0) if isinstance(raw.get("at"), (int, float)) else 0.0,
            }
            self.rev += 1

    def positions(self, level_id: str) -> dict[str, Any] | None:
        if not self._loaded:
            with self._lock:
                if not self._loaded:
                    self._load()
        return positions_for(self.data, level_id)

    def refresh_if_due(self, now: float | None = None) -> bool:
        """Start a background download when the lists are a day old (or after a failure,
        half an hour on). Returns True if it started one."""
        now = time.time() if now is None else now
        with self._lock:
            if not self._loaded:
                self._load()
            if self._busy:
                return False
            if now - float(self.data.get("at") or 0.0) < REFRESH_S:
                return False
            if self._tried_at and now - self._tried_at < RETRY_S:
                return False
            self._busy = True
            self._tried_at = now
        threading.Thread(target=self.refresh, daemon=True, name="GDQuiet-Lists").start()
        return True

    def refresh(self) -> None:
        """Download both lists now (one failing keeps its last copy)."""
        got: dict[str, Any] = {}
        problems = []
        for name, download in (("pointercrate", download_pointercrate), ("aredl", download_aredl)):
            try:
                got[name] = download(self._fetch)
            except Exception as exc:   # (no network, a site down or changed)
                log().warning("Demon lists: %s couldn't be downloaded: %s", name, exc)
                problems.append("Pointercrate's" if name == "pointercrate" else "AREDL's")   # (see error below)
        with self._lock:
            self._busy = False
            if got:
                data = dict(self.data)
                data.update(got)
                if not problems:
                    data["at"] = time.time()
                self.data = data
                self.rev += 1
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = self.path.with_suffix(".tmp")
                    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
                    os.replace(tmp, self.path)
                except OSError:
                    pass
            self.error = ("" if not problems else "Couldn't download the lists. Trying again later." if len(problems) > 1
                          else f"Couldn't download {problems[0]} list. Trying again later.")

    def state(self) -> dict[str, Any]:
        return {"at": float(self.data.get("at") or 0.0), "error": self.error, "busy": self._busy,
                "count": len(self.data.get("pointercrate") or {}) + len(self.data.get("aredl") or {})}
