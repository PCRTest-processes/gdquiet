"""The Goals tab: targets with progress from your runs, an alert when one is reached,
and the "I reach a goal" trigger for rules.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import time
from typing import Any

import goals as goal_logic
from app_helpers import AppPart
from diagnostics import log


class GoalsMixin(AppPart):
    """Goals. Part of GDQuietWebApp (web_ui.py)."""

    def _goal_sources(self) -> goal_logic.Sources:
        def best(key: str) -> float:
            from_runs = self.run_stats.best_from_0(key) or 0.0
            return max(from_runs, self._saved_best(key)) if key else 0.0

        def streak(key: str, a: float, b: float, with_full: bool, after: float) -> int:
            return int(self.run_stats.section(key, a, b, with_full, after=after)["best_streak"])

        return goal_logic.Sources(best=best, runs_on=self.run_stats.runs_on, streak=streak,
                                  today=lambda: time.strftime("%Y-%m-%d"))

    def _goals(self) -> list[dict[str, Any]]:
        with self.cfg_lock:
            return goal_logic.clean_goals(self.cfg.get("goals"))

    def _goals_check(self, level: str | None = None) -> None:
        """After a run: goals reached just now get an alert and run "I reach a goal" rules."""
        goals = self._goals()
        if not goals:
            return
        try:
            updated, reached = goal_logic.check(goals, self._goal_sources(), time.time(), only_level=level)
        except Exception as exc:
            log().warning("Goals: check failed: %s", exc)
            return
        if not reached:
            return
        with self.cfg_lock:
            current = goal_logic.clean_goals(self.cfg.get("goals"))
            by_id = {g["id"]: g for g in updated}
            # Goals added or removed meanwhile (from the page) are kept as they are now.
            self.cfg["goals"] = [by_id.get(g["id"], g) for g in current]
        self._save_cfg()
        for g in reached:
            text = goal_logic.describe(g)
            daily = g["kind"] == "runs"
            self._announce(f"Daily goal done: {text}" if daily else f"Goal reached: {text}", sound=True)
            self._notify("goal", "Goal reached", "Daily goal done: {0}" if daily else "Goal reached: {0}", text)
            self._rules_event("goal_reached")
            self._discord_goal_reached(g)   # (set with /goal: the bot DMs you)

    def _goals_add_days(self, days: set[str]) -> None:
        """Runs from days gone by were added (GD Quiet Watcher): daily goals met on them."""
        src = self._goal_sources()
        with self.cfg_lock:
            goals = goal_logic.clean_goals(self.cfg.get("goals"))
            updated = goal_logic.add_days(goals, src, days)
            if updated == goals:
                return
            self.cfg["goals"] = updated
        self._save_cfg()

    def get_goals(self) -> dict[str, Any]:
        src = self._goal_sources()
        rows = []
        for g in self._goals():
            try:
                p = goal_logic.progress(g, src)
            except Exception:
                continue
            rows.append({**g, **p, "text": goal_logic.describe(g)})
        levels = self._practice_levels()
        return {"goals": rows, "levels": [{"key": lv["key"], "name": lv["name"]} for lv in levels],
                "sections": self._practice_sections(), "max": goal_logic.MAX_GOALS,
                "playing": self._active_level_key if self._active_level_key and self._in_level_now() else ""}

    def add_goal(self, raw: Any) -> dict[str, Any]:
        goals = self._goals()
        if len(goals) >= goal_logic.MAX_GOALS:
            return {"ok": False, "error": f"You can have up to {goal_logic.MAX_GOALS} goals. Remove one first.", **self.get_goals()}
        try:
            goal = goal_logic.make_goal(raw, level_name=self._level_name)
        except goal_logic.GoalError as exc:
            return {"ok": False, "error": str(exc), **self.get_goals()}
        with self.cfg_lock:
            self.cfg["goals"] = goal_logic.clean_goals(self.cfg.get("goals")) + [goal]
        self._save_cfg()
        self._goals_check(goal.get("level") or None)   # already reached: say so now
        return {"ok": True, **self.get_goals()}

    def remove_goal(self, goal_id: str) -> dict[str, Any]:
        with self.cfg_lock:
            self.cfg["goals"] = [g for g in goal_logic.clean_goals(self.cfg.get("goals")) if g["id"] != goal_id]
        self._save_cfg()
        return {"ok": True, **self.get_goals()}

    def clear_done_goals(self) -> dict[str, Any]:
        with self.cfg_lock:
            self.cfg["goals"] = [g for g in goal_logic.clean_goals(self.cfg.get("goals"))
                                 if g["kind"] == "runs" or not g.get("done_at")]
        self._save_cfg()
        return {"ok": True, **self.get_goals()}
