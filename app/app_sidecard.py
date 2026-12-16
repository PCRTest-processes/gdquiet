"""GD Quiet: what the sidebar's level card shows under its numbers, when there's room
(Settings > Sidebar > Level card shows): your latest runs, this session, quick controls,
your best over time, a goal's progress, or where you die."""

from __future__ import annotations

from typing import Any

import goals as goal_logic
from app_helpers import AppPart
from run_stats import FULL_START

SIDE_CARD_KINDS = ("runs", "session", "controls", "days", "goal", "deaths", "none")
LATEST_RUNS = 24
BEST_DAYS = 14


class SideCardMixin(AppPart):
    def get_side_card(self, key: str, kind: str) -> dict[str, Any]:
        """The card's extra part for level `key`, as `kind` (one of SIDE_CARD_KINDS)."""
        key = str(key or "")
        if not key or kind not in SIDE_CARD_KINDS:
            return {"kind": kind, "key": key}
        out: dict[str, Any] = {"kind": kind, "key": key}
        if kind == "runs":
            runs = self.run_stats.runs_of(key)[-LATEST_RUNS:]
            out["runs"] = [[round(float(r[0]), 2), round(float(r[1]), 2)] for r in runs]
        elif kind == "session":
            since = int(getattr(self, "_started_wall", 0.0) or 0.0)   # runs are kept to the second
            mine = [r for r in self.run_stats.runs_of(key) if len(r) >= 3 and since and r[2] >= since]
            from_0 = [r[1] for r in mine if r[0] <= FULL_START]
            out.update({
                "tries": len(mine),
                "best_from_0": max(from_0) if from_0 else None,
                "furthest": max((r[1] for r in mine), default=None),
                "minutes": int((mine[-1][2] - mine[0][2]) // 60) if len(mine) > 1 else 0,
            })
        elif kind == "days":
            summary = self.run_stats.summary(key) or {}
            days = [d for d in summary.get("days") or [] if d.get("best") is not None][-BEST_DAYS:]
            out["days"] = [{"day": d["day"], "best": d["best"]} for d in days]
        elif kind == "goal":
            src = self._goal_sources()
            mine = []
            for g in self._goals():
                if g.get("level") != key:
                    continue
                try:
                    p = goal_logic.progress(g, src)
                except Exception:
                    continue
                mine.append({"text": goal_logic.describe(g), "value": p.get("value"), "target": p.get("target"),
                             "fraction": p.get("fraction"), "done": bool(p.get("done"))})
            # The first one not reached yet, else the last reached.
            out["goal"] = next((g for g in mine if not g["done"]), mine[-1] if mine else None)
        elif kind == "deaths":
            d = self.get_deaths(key)
            out.update({"summary": d.get("summary"), "threshold": d.get("threshold")})
        return out

    def nudge_level_pct(self, key: str, step: Any) -> dict[str, Any]:
        """The card's quick controls: the level's mute % up or down by 1 (from its own %,
        else its category's, else the overall %)."""
        key = str(key or "")
        with self.cfg_lock:
            profile = (self.cfg.get("level_profiles") or {}).get(key)
            overall = float(self.cfg.get("mute_at_percent") or 50.0)
        if not isinstance(profile, dict):
            return self.get_state()
        row = next((r for r in self._levels_state(self._snapshot_cfg()) if r["key"] == key), None)
        base = None
        if row is not None:
            base = row["threshold"] if row["threshold"] is not None else row.get("cat_threshold")
        try:
            delta = 1.0 if float(step) > 0 else -1.0
        except (TypeError, ValueError):
            return self.get_state()
        pct = max(0.0, min(99.0, float(base if base is not None else overall) + delta))
        return self.set_level_threshold(key, pct)
