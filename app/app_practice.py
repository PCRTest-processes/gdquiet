"""The Practice tab: parts of a level you practice (from start positions), and how
often you get through them, in a row and by day.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import math
import secrets
import time
from typing import Any

from app_helpers import AppPart
from screen_reader import split_level_id
from run_stats import MIN_TRIES

MAX_SECTIONS = 60


class PracticeMixin(AppPart):
    """Practice sections. Part of GDQuietWebApp (web_ui.py)."""

    def _practice_sections(self) -> list[dict[str, Any]]:
        with self.cfg_lock:
            raw = self.cfg.get("practice_sections")
        out = []
        for s in raw if isinstance(raw, list) else []:
            if (isinstance(s, dict) and isinstance(s.get("id"), str) and isinstance(s.get("level"), str)
                    and all(isinstance(s.get(k), (int, float)) and not isinstance(s.get(k), bool) for k in ("from", "to"))):
                out.append(s)
        return out[:MAX_SECTIONS]

    def _level_name(self, key: str) -> str:
        """A level's name for showing (without its ID), from the saved levels or the run stats."""
        with self.cfg_lock:
            profile = (self.cfg.get("level_profiles") or {}).get(key)
        name = str(profile.get("name") or "") if isinstance(profile, dict) else ""
        if not name:
            name = next((lv["name"] for lv in self.run_stats.levels() if lv["key"] == key), "")
        return split_level_id(name)[0] if name else key

    def _practice_levels(self) -> list[dict[str, Any]]:
        """Levels to pick from: ones with runs recorded, then saved levels."""
        counts: dict[str, int] = {}
        for s in self._practice_sections():
            counts[s["level"]] = counts.get(s["level"], 0) + 1
        rows: dict[str, dict[str, Any]] = {}
        for lv in self.run_stats.levels():
            rows[lv["key"]] = {"key": lv["key"], "name": split_level_id(lv["name"])[0] or lv["key"], "runs": lv["runs"]}
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
        for key, profile in profiles.items():
            if key not in rows and isinstance(profile, dict):
                rows[key] = {"key": key, "name": split_level_id(str(profile.get("name") or key))[0] or key, "runs": 0}
        # A level with parts always shows, even with no runs and no saved level left (it was
        # removed): its parts couldn't be seen or removed, but still counted toward the limit.
        for key in counts:
            if key not in rows:
                rows[key] = {"key": key, "name": key, "runs": 0}
        for key, row in rows.items():
            row["sections"] = counts.get(key, 0)
        return sorted(rows.values(), key=lambda r: (-(r["sections"] > 0), -(r["runs"] > 0), str(r["name"]).casefold()))

    def get_practice(self, level_key: str = "") -> dict[str, Any]:
        sections = self._practice_sections()
        levels = self._practice_levels()
        known = {lv["key"] for lv in levels}
        playing = self._active_level_key if self._active_level_key and self._in_level_now() else ""
        chosen = level_key if level_key in known else ""
        if not chosen:
            chosen = playing if playing in known else ""
        if not chosen:
            chosen = next((s["level"] for s in sections if s["level"] in known), "") or (levels[0]["key"] if levels else "")
        since = int(getattr(self, "_started_wall", 0.0) or 0.0)   # runs are kept to the second
        out_sections = []
        for s in sections:
            if s["level"] != chosen:
                continue
            stats = self.run_stats.section(chosen, float(s["from"]), float(s["to"]), bool(s.get("with_full")), since=since)
            out_sections.append({**s, **stats})
        summary = self.run_stats.summary(chosen) if chosen else None
        parts = []
        if summary:
            parts = sorted((p for p in summary["sections"] if p["rate"] is not None and p["rate"] < 0.995),
                           key=lambda p: (p["rate"], -p["tries"]))[:6]
        live = None
        if playing and playing == chosen and getattr(self.runs, "_started", False):
            live = {"start": self.runs.start, "peak": self.runs.peak}
        return {
            "levels": levels,
            "level": chosen,
            "name": self._level_name(chosen) if chosen else "",
            "sections": out_sections,
            "hardest": parts,
            "playing": playing == chosen and bool(playing),
            "live": live,
            "min_tries": MIN_TRIES,
        }

    def add_practice_section(self, level_key: str, start: Any, end: Any, with_full: Any = False) -> dict[str, Any]:
        key = str(level_key or "")
        try:
            a, b = float(start), float(end)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Type where the part starts and ends, in %."}
        if not (math.isfinite(a) and math.isfinite(b)) or not 0 <= a < b <= 100:
            return {"ok": False, "error": "The part has to start between 0 and 100% and end after it starts."}
        if b - a < 0.5:
            return {"ok": False, "error": "Make the part at least 0.5% long."}
        if not key:
            return {"ok": False, "error": "Pick a level first."}
        sections = self._practice_sections()
        if len(sections) >= MAX_SECTIONS:
            return {"ok": False, "error": f"You can have up to {MAX_SECTIONS} parts. Remove one first."}
        a, b = round(a, 2), round(b, 2)
        if any(s["level"] == key and float(s["from"]) == a and float(s["to"]) == b for s in sections):
            return {"ok": False, "error": "That part is already here."}
        sections.append({"id": secrets.token_hex(6), "level": key, "from": a, "to": b,
                         "with_full": bool(with_full is True), "created": int(time.time())})
        with self.cfg_lock:
            self.cfg["practice_sections"] = sections
        self._save_cfg()
        return {"ok": True, **self.get_practice(key)}

    def remove_practice_section(self, section_id: str) -> dict[str, Any]:
        sections = self._practice_sections()
        gone = next((s for s in sections if s["id"] == section_id), None)
        if gone is None:
            return {"ok": False, **self.get_practice()}
        with self.cfg_lock:
            self.cfg["practice_sections"] = [s for s in sections if s["id"] != section_id]
        self._save_cfg()
        return {"ok": True, **self.get_practice(gone["level"])}
