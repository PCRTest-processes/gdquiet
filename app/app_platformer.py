"""The Platformer tab (under Levels; off until turned on there): what GD Quiet does in
platformer levels, which show a timer instead of a %, so % muting never happens in them.

  "never"        never mute in them (shown as a platformer level, not a stuck %)
  "time"         mute after some time in the level, counted by GD Quiet from when the
                 level opened (back to normal when you leave it: starting it over in
                 the level doesn't reset it, it's time in the level, not in a run)
  "checkpoints"  mute once the run has reached some checkpoints (experimental: counted
                 from game memory, see memory_reader.read_checkpoints)

Whether a level is a platformer level comes from its own data in game memory (kA22, read
by screen_reader once per level), so it needs Level ID or Level name from game memory.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import time
from typing import Any

from app_categories import effective_profile
from app_helpers import AppPart
from profiles import profile_enabled

PLATFORMER_MODES = ("never", "time", "checkpoints")


def clock_text(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


class PlatformerMixin(AppPart):
    # The platformer level being played: ((name, level ID), when it opened, most checkpoints seen).
    _plat_run: tuple[tuple[str, int], float, int] | None = None

    def _platformer_level(self) -> tuple[str, int] | None:
        """The level being played, if it's a known platformer level (and the tab is on)."""
        watcher = getattr(self, "watcher", None)
        known = getattr(watcher, "level_platformer", None)
        if not known or not known[1] or not self._in_level_now():
            return None
        # Only while that's still the level read from game memory (never an old answer).
        info = getattr(watcher, "memory_level_info", None)
        if info is None or (str(getattr(info, "name", "") or ""), int(getattr(info, "level_id", 0) or 0)) != known[0]:
            return None
        return known[0]

    def _platformer_level_ok(self) -> bool:
        """Like _level_allows_mute, without needing a %: "Only mute on demons", and with each
        level's own % (the overall % not used on every level) the level switched on."""
        with self.cfg_lock:
            levels_on = bool(self.cfg.get("level_label_enabled", False))
            if levels_on and self.cfg.get("level_demons_only", False) and self._known_non_demon():
                return False
            if not self._own_level_pct_only():
                return True
            profile = (self.cfg.get("level_profiles") or {}).get(self._active_level_key)
            profile = effective_profile(self.cfg, profile)
        return isinstance(profile, dict) and profile_enabled(profile)

    def _platformer_now(self) -> dict[str, Any] | None:
        """In a platformer level with the tab on: whether to mute, and why. Else None
        (the usual % muting goes on as before)."""
        with self.cfg_lock:
            on = bool(self.cfg.get("platformer_enabled", False))
            mode = str(self.cfg.get("platformer_mode") or "never")
            seconds = float(self.cfg.get("platformer_seconds", 60) or 60)
            need = int(self.cfg.get("platformer_checkpoints", 1) or 1)
        ident = self._platformer_level() if on else None
        if ident is None:
            self._plat_run = None
            return None
        now = time.monotonic()
        count = getattr(self.watcher, "platformer_checkpoints", None)
        run = self._plat_run
        if run is None or run[0] != ident or (isinstance(count, int) and count < run[2]):
            # A new level, or the checkpoints emptied (started over): the clock starts again.
            run = (ident, now, 0)
        if isinstance(count, int) and count > run[2]:
            run = (run[0], run[1], count)
        self._plat_run = run
        elapsed = now - run[1]
        out: dict[str, Any] = {"mode": mode if mode in PLATFORMER_MODES else "never", "elapsed": elapsed,
                               "checkpoints": count, "mute": False, "why": ""}
        if out["mode"] == "time":
            out["mute"] = elapsed >= seconds
            out["why"] = (f"Platformer level: {clock_text(seconds)} in the level" if out["mute"]
                          else "Platformer level: not long enough in the level yet")
        elif out["mode"] == "checkpoints":
            seen = count if isinstance(count, int) else run[2]   # (not known right now: the most seen this run)
            out["mute"] = seen >= need
            out["why"] = (f"Platformer level: reached {need} checkpoint{'s' if need != 1 else ''}" if out["mute"]
                          else "Platformer level: not enough checkpoints yet")
        else:
            out["why"] = "Platformer level: set to never mute"
        return out

    def _platformer_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """For the Platformer tab."""
        level_reading = bool(cfg.get("memory_reading_accepted", False)) and (
            bool(cfg.get("memory_read_level_id", False)) or bool(cfg.get("memory_read_level_name", False)))
        out: dict[str, Any] = {
            "enabled": bool(cfg.get("platformer_enabled", False)),
            "mode": cfg.get("platformer_mode") if cfg.get("platformer_mode") in PLATFORMER_MODES else "never",
            "level_reading": level_reading and bool(cfg.get("level_label_enabled", False)),
            "playing": None,
        }
        if not out["enabled"]:
            return out
        ident = self._platformer_level()
        if ident is not None:
            now = self._platformer_now() or {}
            out["playing"] = {
                "name": ident[0] or self._active_level_name,
                "elapsed": clock_text(now.get("elapsed", 0.0)),
                "checkpoints": now.get("checkpoints"),
                "muted": bool(self.current_want_mute),
            }
        else:
            watcher = getattr(self, "watcher", None)
            known = getattr(watcher, "level_platformer", None)
            out["not_platformer"] = bool(known and not known[1] and self._in_level_now())
        return out
