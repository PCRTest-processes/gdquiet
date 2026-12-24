"""Runs and deaths: recording each run, the best to beat, alerts, and resetting
the numbers."""

from __future__ import annotations

import time
from typing import Any

from diagnostics import log
from profiles import profile_threshold
from screen_reader import split_level_id
from window_audio import play_chime
from app_helpers import AppPart


class RunsMixin(AppPart):
    def _level_display_name(self) -> str:
        """The level's name for alerts and the overlay, without its ID."""
        return split_level_id(self._active_level_name)[0] if self._active_level_name else ""

    def _best_to_beat(self, key: str) -> float:
        """The best a run on this level has to beat: saved, or reached this session."""
        return max(self._saved_best(key), self._own_best(key), self._session_bests.get(key, 0.0))

    def _own_best(self, key: str) -> float:
        """GD Quiet's own count, while the game's best isn't being read (it's then from some
        time ago, and beating only that one isn't a new best again)."""
        status = getattr(getattr(self, "watcher", None), "memory_status", None)
        reading = isinstance(status, tuple) and status[0] in ("ok", "menu")
        with self.cfg_lock:
            profile = (self.cfg.get("level_profiles") or {}).get(key)
            if self._stats_source() == "save_file" or (self._stats_source() == "memory" and reading):
                return 0.0
        own = profile.get("best_percent") if isinstance(profile, dict) else None
        return float(own) if isinstance(own, (int, float)) else 0.0

    def _saved_best(self, key: str) -> float:
        """The level's best % as the Levels tab shows it (Settings > Best % and attempts): it
        took the higher of the game's and GD Quiet's own count, so a goal could be done
        at a best that isn't shown anywhere."""
        with self.cfg_lock:
            profile = (self.cfg.get("level_profiles") or {}).get(key)
            use_game = bool(self.cfg.get("memory_read_stats", True))
        if not isinstance(profile, dict):
            return 0.0
        return float(self._level_stats_for_display(profile, use_game)["best"])

    def _record_run(self, event: dict[str, Any]) -> None:
        """Runs by % range: a death (or a completion) on a run whose start is known."""
        key, start = event.get("level") or "", event.get("start")
        if not key or start is None:
            return
        if event["type"] == "complete":
            self.run_stats.add(key, self._active_level_name, start, 100.0, completed=True)
        elif event["type"] == "run_end" and not event.get("completed"):   # a completed run was counted at 100%
            self.run_stats.add(key, self._active_level_name, start, event.get("peak"))
        else:
            return
        self._goals_check(key)
        now = time.monotonic()
        if now - self._runs_saved_at >= 20.0:
            self._runs_saved_at = now
            self.run_stats.save()

    def _on_run_end(self, event: dict[str, Any]) -> None:
        key, peak = event.get("level") or "", float(event.get("peak") or 0.0)
        if not key or event.get("full") is not True or event.get("completed"):
            return
        self.deaths.add(key, self._active_level_name, peak)
        beats = peak > self._run_best_before + 0.005
        event["new_best"] = beats   # read by the rules ("I die N times without a new best")
        if beats:
            # Even a first best on a level: GD Quiet's own recording of it is kept, since
            # Pointercrate and AREDL take progress records and need the untouched file.
            self.obs_clipper.note_run_worth_keeping()
        if beats and self._run_best_before > 0:
            self._announce(f"New best on {self._level_display_name() or 'this level'}: {peak:g}%", sound=True)
            self._notify("best", "New best!", "New best on {0}: {1}%", self._level_display_name() or "this level", f"{peak:g}")
            self._auto_clip("best", peak, event.get("started_at"))
            self._rules_event("new_best", percent=peak)
        if beats:
            # Remember it now, so the next run (judged before the profile is saved)
            # has to beat this one and doesn't clip as a "new best" too.
            self._session_bests[key] = peak
            self._run_best_before = peak
        now = time.monotonic()
        if now - self._deaths_saved_at >= 20.0:
            self._deaths_saved_at = now
            self.deaths.save()

    def _run_allows_mute(self) -> bool:
        """With "Don't mute in practice or from a start position", only runs that
        started at the beginning of the level mute (an unknown start still does)."""
        with self.cfg_lock:
            only_full = bool(self.cfg.get("mute_only_full_runs", True))
        return not only_full or self.runs.full_run is not False

    def _announce(self, text: str, sound: bool = False) -> None:
        with self.cfg_lock:
            beep = sound and bool(self.cfg.get("alert_new_best_sound", False))
        log().info("Alert: %s", text)
        self._raise_alert(text)
        if beep:
            play_chime("best", self._custom_sound("best"))

    def _raise_alert(self, text: str) -> None:
        with self.cfg_lock:
            on = bool(self.cfg.get("alert_overlay", True))
        if on:
            self._alert = {"id": int(self._alert.get("id") or 0) + 1, "text": text}

    def get_deaths(self, key: str = "") -> dict[str, Any]:
        """"Where you die" and "Runs" for one level (the one being played if none is given)."""
        merged: dict[str, dict[str, Any]] = {}
        for lv in self.deaths.levels():
            merged[lv["key"]] = {"key": lv["key"], "name": lv["name"], "deaths": lv["deaths"], "runs": 0}
        for lv in self.run_stats.levels():
            row = merged.setdefault(lv["key"], {"key": lv["key"], "name": lv["name"], "deaths": 0, "runs": 0})
            row["runs"] = lv["runs"]
        levels = sorted(merged.values(), key=lambda r: str(r["name"]).casefold())
        chosen = key or self._active_level_key or (levels[0]["key"] if levels else "")
        summary = self.deaths.summary(chosen) if chosen else None
        with self.cfg_lock:
            profile = (self.cfg.get("level_profiles") or {}).get(chosen)
        return {
            "levels": levels,
            "key": chosen,
            "summary": summary,
            "runs": self.run_stats.summary(chosen) if chosen else None,
            "saved_level": isinstance(profile, dict),
            "threshold": profile_threshold(profile) if isinstance(profile, dict) else None,
        }

    def reset_deaths(self, key: str) -> dict[str, Any]:
        self.deaths.reset(key)
        self.deaths.save()
        return self.get_deaths(key)

    def reset_runs(self, key: str) -> dict[str, Any]:
        self.run_stats.reset(key)
        self.run_stats.save()
        return self.get_deaths(key)
