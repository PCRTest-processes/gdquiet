"""Saved levels: detection, per-level settings, the Levels page and sync.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import re
import time
from copy import deepcopy
from typing import Any

from app_helpers import AppPart, _finite_pct
from diagnostics import log
from memory_reader import DIFFICULTIES, DIFFICULTY_NAMES, is_demon_difficulty
from profiles import (
    MATCH_CUTOFF,
    NOT_GROUPED,
    apply_level_profile,
    build_level_profile,
    clean_level_id,
    level_key,
    is_untouched_auto_level,
    merge_duplicate_levels,
    new_auto_added_profile,
    profile_enabled,
    profile_key,
    profile_mute_until,
    profile_mutes_to_end,
    profile_threshold,
    startpos_base,
    startpos_parents,
)
from app_categories import category_settings, effective_profile, level_category
from screen_reader import find_level_label_box, format_level_label, level_name_similarity, split_level_id


class LevelsMixin(AppPart):
    """Saved levels: detection, per-level settings, the Levels page and sync. Part of GDQuietWebApp (web_ui.py)."""

    # ---- Level Profiles & Detection ----

    def save_setup(self) -> dict[str, Any]:
        self._clear_input_error()
        if self._active_level_key:
            with self.cfg_lock:
                profiles = dict(self.cfg.get("level_profiles") or {})
                existing = profiles.get(self._active_level_key)
                enabled = profile_enabled(existing) if isinstance(existing, dict) else True
                if isinstance(existing, dict) and profile_threshold(existing) is None:
                    # Saving a % on a level that had none (an auto-added level is switched
                    # off with no %) means it's meant to be used: like typing its % on the
                    # Levels tab, it's switched on. It stayed off, so the saved setup was
                    # never used and watching paused on that level.
                    enabled = True
                if isinstance(existing, dict):
                    name, level_id = str(existing.get("name") or ""), existing.get("level_id")
                else:
                    name, level_id = split_level_id(self._active_level_name)
                built = build_level_profile(name, self.cfg, enabled, level_id)
                # Keep everything else on the level (stats, its own mixer levels,
                # unmute at, favorite, grouping, difficulty...).
                merged = {**existing, **built} if isinstance(existing, dict) else built
                merged.pop("auto_added", None)   # set up by hand now
                profiles[self._active_level_key] = merged
                self.cfg["level_profiles"] = profiles
            self._save_cfg()
            self._footer_message = f"Saved profile for {self._active_level_name}."
        else:
            self._save_cfg()
            self._footer_message = "Saved current settings."
        return self.get_state()

    def find_label_box(self) -> dict[str, Any]:
        """Locate the Eclipse level label on screen and save a box around it."""
        with self.cfg_lock:
            target = str(self.cfg.get("target_process") or "geometrydash.exe")
        try:
            region, label, problem = find_level_label_box(target)
        except Exception as exc:
            region, label, problem = None, "", f"Couldn't search the screen: {exc}"
        if region is None:
            self._footer_message = problem
            log().info("Find label box: %s", problem)
            self._label_find = {"ok": False, "message": problem, "at": time.time()}
            return self.get_state()
        with self.cfg_lock:
            self.cfg["level_label_region"] = region
        self._save_cfg()
        message = f"Found your level label: {label}"
        self._footer_message = message
        self._label_find = {"ok": True, "message": message, "at": time.time()}
        log().info("Find label box: found %r, box %s", label, region)
        return self.get_state()

    def reset_level_region(self) -> dict[str, Any]:
        with self.cfg_lock:
            self.cfg["level_label_region"] = None
        self._save_cfg()
        return self.get_state()

    def _sync_active_level_threshold(self, pct: float) -> None:
        """Keep the switched-on level you're playing in step with the overall %.

        Must be called with cfg_lock held.
        """
        key = self._active_level_key
        profiles = dict(self.cfg.get("level_profiles") or {})
        profile = profiles.get(key) if key else None
        if isinstance(profile, dict) and profile_enabled(profile):
            profiles[key] = {**profile, "mute_at_percent": round(float(pct), 3)}
            self.cfg["level_profiles"] = profiles
        if self._overall_settings is not None:
            # A % you set yourself is your overall % too, once you're past this level.
            self._overall_settings["mute_at_percent"] = round(float(pct), 3)

    def _own_level_pct_only(self, cfg: dict[str, Any] | None = None) -> bool:
        """Level detection on and "Use the overall % on every level" off: only a level's
        own % mutes, and the Overview slider sets the % of the level being played."""
        cfg = self.cfg if cfg is None else cfg
        return bool(cfg.get("level_label_enabled", False)) and not bool(cfg.get("level_overall_mute", False))

    def _set_active_level_pct(self, pct: float) -> str:
        """The Overview slider with each level's own %: set the % of the level being played
        (adding it if it isn't saved) and switch it on. Returns a message if there's none.

        Must be called with cfg_lock held.
        """
        key = self._active_level_key
        if not key:
            return "Play a level to set its %: with levels on, each level has its own %."
        profiles = dict(self.cfg.get("level_profiles") or {})
        profile = profiles.get(key)
        if not isinstance(profile, dict):
            name, level_id = split_level_id(self._active_level_name)
            profile = new_auto_added_profile(name or self._active_level_name, level_id)
            if self._active_level_difficulty:
                profile["difficulty"] = self._active_level_difficulty
        profile = {**profile, "mute_at_percent": round(float(pct), 3), "enabled": True}
        until = profile_mute_until(profile)
        if until is not None and until <= pct:
            # Its "Unmute at" can't unmute below the new % (as with the % on the Levels tab).
            profile.pop("mute_until_percent", None)
            self._footer_message = f"Removed this level's \"unmute at {until:g}%\": it needs to be above the new {pct:g}%."
        profiles[key] = profile
        self.cfg["level_profiles"] = profiles
        self._apply_enabled_level(profile)
        log().info("%s: %% set to %g from the Overview", self._active_level_name, pct)
        return ""

    def _level_allows_mute(self) -> bool:
        """With each level's own % (the overall % not used on every level), muting needs a
        switched-on level with its own % being played."""
        with self.cfg_lock:
            levels_on = bool(self.cfg.get("level_label_enabled", False))
            if levels_on and self.cfg.get("level_demons_only", False) and self._known_non_demon():
                return False  # "Only mute on demons", and this level isn't one
            if not self._own_level_pct_only():
                return True
            profile = (self.cfg.get("level_profiles") or {}).get(self._active_level_key)
        profile = effective_profile(self.cfg, profile)
        return isinstance(profile, dict) and profile_enabled(profile) and profile_threshold(profile) is not None

    def _active_difficulty(self) -> str | None:
        """Difficulty of the level being played: read from memory, else saved on its level."""
        if self._active_level_difficulty:
            return self._active_level_difficulty
        profile = (self.cfg.get("level_profiles") or {}).get(self._active_level_key)
        difficulty = profile.get("difficulty") if isinstance(profile, dict) else None
        return str(difficulty) if difficulty else None

    def _known_non_demon(self) -> bool:
        """True only when the level's difficulty is known and it isn't a demon.
        An unknown difficulty (no level read from memory yet) never blocks muting."""
        difficulty = self._active_difficulty()
        return bool(difficulty) and not is_demon_difficulty(difficulty)

    def _starting_percent(self, difficulty: str | None) -> float | None:
        """The starting % for a new level of this difficulty, if that option is on."""
        if not difficulty or not self.cfg.get("level_difficulty_start", False):
            return None
        table = self.cfg.get("level_difficulty_start_pct") or {}
        value = table.get(difficulty) if isinstance(table, dict) else None
        try:
            return None if value in (None, "") else round(max(0.0, min(100.0, float(value))), 3)
        except (TypeError, ValueError):
            return None

    def set_difficulty_start_pct(self, difficulty: str, value: Any) -> dict[str, Any]:
        """Set (or clear, with an empty value) the starting % for one difficulty."""
        self._clear_input_error()
        if difficulty not in DIFFICULTIES:
            return self.get_state()
        if value is None or str(value).strip() == "":
            pct: float | None = None
        else:
            pct = _finite_pct(value)
            if pct is None:
                return self._refused("That needs to be a number.")
        with self.cfg_lock:
            table = dict(self.cfg.get("level_difficulty_start_pct") or {})
            table[difficulty] = pct
            self.cfg["level_difficulty_start_pct"] = table
        self._save_cfg()
        log().info("Starting %% for %s set to %s", difficulty, pct)
        return self.get_state()

    def _apply_enabled_level(self, profile: dict[str, Any]) -> bool:
        """Apply a switched-on level's settings and make sure watching is on.

        Must be called with cfg_lock held. Returns True if watching was turned on.
        """
        self._remember_overall_settings()
        # With its category's % and apps where it has none of its own.
        self.cfg.update(apply_level_profile(self.cfg, effective_profile(self.cfg, profile)))
        if self.cfg.get("watch_enabled", True):
            return False
        self.cfg["watch_enabled"] = True
        self._watch_auto_on = True
        self._tray_audio_override = None
        return True

    # The overall settings (mute %, apps, capture) from before a switched-on level
    # took over. A level's settings are copied into the overall ones while it's
    # played; without this they stayed there, so the next level that isn't set up
    # (or is switched off) muted at the last level's % with its apps, and the
    # Overview showed that % as yours.
    _overall_settings: dict[str, Any] | None = None

    def _remember_overall_settings(self) -> None:
        """Must be called with cfg_lock held."""
        if self._overall_settings is None:
            # Only what a level changes (capture settings are never taken from a level).
            self._overall_settings = {k: deepcopy(self.cfg.get(k)) for k in ("mute_at_percent", "selected_apps")}

    def _restore_overall_settings(self) -> bool:
        """Put back the overall settings a level replaced. Must be called with cfg_lock held."""
        saved, self._overall_settings = self._overall_settings, None
        if saved is None:
            return False
        for key, value in saved.items():
            self.cfg[key] = value
        return True

    def _sync_active_level_apps(self, apps: list[str]) -> None:
        """The apps to mute changed while a switched-on level is played: keep it in step,
        like the % (they were reverted to the level's own list the next time it was played).
        A level without its own list uses the overall apps, which change instead.
        Must be called with cfg_lock held."""
        key = self._active_level_key
        profiles = dict(self.cfg.get("level_profiles") or {})
        profile = profiles.get(key) if key else None
        if not (isinstance(profile, dict) and profile_enabled(profile)):
            return
        # Its own list, or its category's (then the level gets its own, as the % does:
        # the category and your overall apps stay as they were).
        own = isinstance(profile.get("selected_apps"), list)
        from_category = isinstance(category_settings(self.cfg, level_category(profile)).get("selected_apps"), list)
        if own or from_category:
            profiles[key] = {**profile, "selected_apps": sorted(set(apps))}
            self.cfg["level_profiles"] = profiles
        elif self._overall_settings is not None:
            self._overall_settings["selected_apps"] = sorted(set(apps))

    def _pause_auto_watching(self, reason: str) -> bool:
        """Pause watching if (and only if) a level turned it on. Returns True if paused."""
        if not self._watch_auto_on:
            return False
        with self.cfg_lock:
            self.cfg["watch_enabled"] = False
        self._watch_auto_on = False
        self._tray_audio_override = None
        self._save_cfg()
        self._apply_mute_state(False, why=f"Watching was paused: {reason}" if reason else "Watching was paused")
        self._footer_message = reason
        log().info(reason)
        return True

    def _merge_duplicate_levels(self, reason: str) -> int:
        """Fold OCR-misread duplicate levels into the real one. Returns how many were removed."""
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            merged, removed = merge_duplicate_levels(profiles)
            if removed:
                self.cfg["level_profiles"] = merged
                if self._active_level_key in removed:
                    self._active_level_key = ""
                    self._active_level_difficulty = None
                    self._active_level_name = ""
        if removed:
            self._save_cfg()
            log().info("Merged %d duplicate levels (%s): %s", len(removed), reason, ", ".join(removed))
        return len(removed)

    def clean_up_duplicate_levels(self) -> dict[str, Any]:
        self._clear_input_error()
        count = self._merge_duplicate_levels(reason="button")
        self._footer_message = (
            f"Merged {count} duplicate level{'s' if count != 1 else ''} into the real ones."
            if count
            else "No duplicate levels found."
        )
        return self.get_state()

    def _activate_level_profile(
        self, level_label: str, key: str, exact: bool = False, parts: tuple[str, str | None] | None = None,
        stars: int | None = None, difficulty: str | None = None,
    ) -> None:
        """Handle a newly detected level. `level_label` may be "name" or "name (levelID)".

        - Saved and switched on: apply its threshold/settings and turn watching on.
        - Saved and switched off: recognised only; nothing changes.
        - Not saved: added (switched off, empty %) when "Auto-add levels" is on,
          otherwise just shown as the detected level.

        `exact` is True for levels read from game memory: those are added even
        without a level ID (name-only reading, or local levels with ID 0).
        `parts` is the exact (name, level ID) when known, instead of parsing the label.
        `stars` and `difficulty` come from game memory; a new level stores them, and
        with "Starting % by difficulty" on, gets that difficulty's % and is switched on.
        """
        name_and_id = parts if parts is not None else split_level_id(level_label)
        watch_turned_on = False
        added = False
        level_is_on = False
        start_pct: float | None = None
        self._active_level_difficulty = difficulty
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            profile = profiles.get(key)
            if isinstance(profile, dict):
                if profile_enabled(profile):
                    level_is_on = True
                    watch_turned_on = self._apply_enabled_level(profile)
            elif self.cfg.get("level_auto_add", False) and (exact or name_and_id[1]) and key != self._removed_while_playing:
                # OCR labels are only added with a level ID: plain text (menu words,
                # usernames) is too easy to misread as a level. Memory reads are exact.
                name, level_id = name_and_id
                profile = new_auto_added_profile(name or f"Level {level_id}", level_id)
                if stars is not None:
                    profile["stars"] = int(stars)
                if difficulty:
                    profile["difficulty"] = difficulty
                start_pct = self._starting_percent(difficulty)
                if start_pct is not None:
                    # A % means the level is meant to be used, so it starts switched on.
                    profile["mute_at_percent"] = start_pct
                    profile["enabled"] = True
                profiles[key] = profile
                self.cfg["level_profiles"] = profiles
                added = True
                if start_pct is not None:
                    level_is_on = True
                    watch_turned_on = self._apply_enabled_level(profile)
            if not level_is_on and self._restore_overall_settings():
                log().info("Back to your overall settings (%g%%)", float(self.cfg.get("mute_at_percent") or 0.0))
        if isinstance(profile, dict):
            self._active_level_name = format_level_label(str(profile.get("name") or ""), profile.get("level_id"))
        else:
            self._active_level_name = format_level_label(*name_and_id)
        self._active_level_key = key
        if key != self._removed_while_playing:
            self._removed_while_playing = ""
        # For "Recently played" sorting on the Levels tab.
        with self.cfg_lock:
            saved = dict(self.cfg.get("level_profiles") or {})
            if isinstance(saved.get(key), dict):
                saved[key] = {**saved[key], "last_played": int(time.time())}
                self.cfg["level_profiles"] = saved
        self._save_cfg()
        log().info(
            "Level detected: %s (%s)%s",
            self._active_level_name,
            f"added at {start_pct:g}% ({difficulty})" if added and start_pct is not None else
            "switched on" if level_is_on else "added, switched off" if added else
            "switched off" if isinstance(profile, dict) else "not saved",
            "; watching turned on" if watch_turned_on else "",
        )
        paused = not level_is_on and self._pause_auto_watching(
            f"Watching paused: {self._active_level_name} isn't switched on."
        )
        # After the pause above: a looked-up difficulty can switch the level on again.
        self._look_up_level_online(key, name_and_id[1], difficulty, profile)
        if paused:
            return
        if added and start_pct is not None:
            self._footer_message = (
                f"Added {self._active_level_name} ({DIFFICULTY_NAMES.get(str(difficulty), difficulty)}), "
                f"muting at {start_pct:g}%."
            )
        elif watch_turned_on:
            self._footer_message = f"Watching turned on for {self._active_level_name}."
        elif added:
            self._footer_message = f"Added {self._active_level_name} to your levels (switched off)."
        else:
            self._footer_message = f"Level detected: {self._active_level_name}"
        # A loaded profile can change the selected apps; re-apply if we're mid-mute,
        # or unmute right away if "Only mute on my levels" no longer allows it.
        if self.current_want_mute:
            if self._level_allows_mute():
                self._apply_mute_state(True, force_reapply=True)
            else:
                self._apply_mute_state(False, why="This level isn't set to mute")

    def _look_up_level_online(
        self, key: str, level_id: Any, difficulty: str | None, profile: Any,
    ) -> None:
        """No difficulty from game memory: ask GD's level server by the level's ID
        (see level_lookup.py), when "Look up difficulty online" is on and stars and
        difficulty aren't switched off (Settings > Where GD Quiet reads from)."""
        if (difficulty and difficulty != "unrated") or not level_id:
            return
        # "unrated" is asked again (the lookup's own cache does that a day later): a level
        # that got rated stayed "unrated" for good, and "Only mute on demons" never muted it.
        # Known for good only once it's rated (has stars): an unrated level's face is
        # the players' vote, and it can still get rated (the lookup asks daily).
        if isinstance(profile, dict) and profile.get("difficulty") not in (None, "", "unrated") and profile.get("stars"):
            return
        with self.cfg_lock:
            if not self.cfg.get("online_level_lookup", True) or not self.cfg.get("memory_read_difficulty", True):
                return
        try:
            self.level_lookup.request(level_id, lambda info: self._on_level_looked_up(key, info))
        except Exception as exc:
            log().warning("Level lookup failed: %s", exc)

    def _on_level_looked_up(self, key: str, info: dict[str, Any]) -> None:
        """A level's difficulty and stars arrived (from the lookup's own thread)."""
        difficulty = str(info.get("difficulty") or "")
        if difficulty not in DIFFICULTIES and difficulty != "unrated":
            return
        stars = info.get("stars")
        changed = turned_on = False
        start_pct: float | None = None
        online_name = str(info.get("name") or "")
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            profile = profiles.get(key)
            saved_name = str(profile.get("name") or "") if isinstance(profile, dict) else ""
            # IDs read from the screen can be misread into another real level's ID:
            # then the server describes a different level. Only use an answer whose
            # name matches (a demon labelled as a non-demon stopped muting).
            if online_name and saved_name and not saved_name.startswith("Level ") and (
                level_name_similarity(online_name, saved_name) < MATCH_CUTOFF
            ):
                log().info("Ignored the online lookup for %s: it's %r, not %r (misread ID?)", key, online_name, saved_name)
                return
            placeholder = f"Level {clean_level_id(profile.get('level_id')) or ''}" if isinstance(profile, dict) else ""
            if isinstance(profile, dict) and online_name.strip() and saved_name == placeholder:
                # Added with only its ID ("Level 12345"): the server knows its real name.
                profile = {**profile, "name": online_name.strip()[:80]}
                profiles[key] = profile
                self.cfg["level_profiles"] = profiles
                changed = True
                if key == self._active_level_key:
                    self._active_level_name = format_level_label(profile["name"], profile.get("level_id"))
            newly_rated = isinstance(profile, dict) and isinstance(stars, int) and stars > 0 and not profile.get("stars")
            if isinstance(profile, dict) and (newly_rated or (
                profile.get("difficulty") in (None, "", "unrated") and profile.get("difficulty") != difficulty
            )):
                updated = dict(profile)
                updated["difficulty"] = difficulty
                if newly_rated:
                    updated["stars"] = stars
                # Like a level added from game memory: "Starting % by difficulty" sets it up.
                if updated.get("auto_added") and updated.get("mute_at_percent") is None and not updated.get("enabled"):
                    start_pct = self._starting_percent(difficulty)
                    if start_pct is not None:
                        updated["mute_at_percent"] = start_pct
                        updated["enabled"] = True
                profiles[key] = updated
                self.cfg["level_profiles"] = profiles
                changed = True
                if start_pct is not None and key == self._active_level_key:
                    turned_on = self._apply_enabled_level(updated)
        if key == self._active_level_key and self._active_level_difficulty in (None, "", "unrated"):
            self._active_level_difficulty = difficulty
        if changed:
            self._save_cfg()
            log().info(
                "Looked up %s online: %s%s", key, DIFFICULTY_NAMES.get(difficulty, difficulty),
                f", muting at {start_pct:g}%" if start_pct is not None else "",
            )
        if start_pct is not None and key == self._active_level_key:
            self._footer_message = (
                f"Added {self._active_level_name} ({DIFFICULTY_NAMES.get(difficulty, difficulty)}), muting at {start_pct:g}%."
            )
            if turned_on and self.current_want_mute and not self._level_allows_mute():
                self._apply_mute_state(False, why="This level isn't set to mute")

    # ---- Levels page ----

    IN_LEVEL_RECENT_S = 3.0

    def _in_level_now(self) -> bool:
        """Are you in a level right now? From game memory when it's read (exact),
        else from the screen: the % was seen in the last few seconds."""
        watcher = getattr(self, "watcher", None)
        try:
            in_level = watcher.in_level if watcher is not None else None
        except Exception:
            in_level = None
        if isinstance(in_level, bool):
            return in_level
        seen_at = getattr(self, "_last_percent_seen_at", None)
        return seen_at is not None and time.monotonic() - seen_at < self.IN_LEVEL_RECENT_S

    def _levels_state(self, cfg_copy: dict[str, Any]) -> list[dict[str, Any]]:
        profiles = cfg_copy.get("level_profiles") or {}
        # Startpos copies are listed under the level they're a copy of.
        grouping = bool(cfg_copy.get("level_group_startpos", False))
        # "Playing now": the detected level, only while you're in it (not after going back to the menus).
        playing = self._active_level_key if self._active_level_key and self._in_level_now() else ""
        # Built 4 times a second for the page (25 ms with 1,100 levels): reuse the last
        # list until the levels (a new dict on every change), grouping or level changes.
        # (and the category settings, which fill in a level's % and apps).
        cat_settings = cfg_copy.get("level_category_settings")
        use_game = bool(cfg_copy.get("memory_read_stats", True))   # (Settings > Best % and attempts)
        # Pointercrate and AREDL positions (Level settings): a new download makes a new rev.
        lists = self._demon_lists() if cfg_copy.get("demon_lists_enabled", False) else None
        if lists is not None:
            lists.refresh_if_due()
        lists_rev = lists.rev if lists is not None else -1
        coins_rev = self._coins_rev
        cached = getattr(self, "_levels_cache", None)
        if (cached is not None and cached[0] is profiles and cached[1] == grouping and cached[2] == playing
                and cached[4] is cat_settings and cached[5] == use_game and cached[6] == lists_rev and cached[7] == coins_rev):
            return cached[3]
        parents = startpos_parents(profiles) if grouping else {}
        rows = []
        for key, profile in profiles.items():
            if not isinstance(profile, dict):
                continue
            rows.append(
                {
                    "key": key,
                    "name": str(profile.get("name") or key),
                    "level_id": str(profile.get("level_id") or ""),
                    "threshold": profile_threshold(profile),
                    "until": 100.0 if profile_mutes_to_end(profile) else profile_mute_until(profile),
                    "enabled": profile_enabled(profile),
                    "app_count": len(profile.get("selected_apps") or []),
                    "apps": list(profile.get("selected_apps") or []),
                    "has_apps": isinstance(profile.get("selected_apps"), list),
                    **self._level_stats_for_display(profile, use_game),
                    "active": key == playing,
                    "stars": profile.get("stars") if isinstance(profile.get("stars"), int) else None,
                    "coins": self.coins_of(profile.get("level_id")),
                    "difficulty": str(profile.get("difficulty") or ""),
                    "difficulty_name": DIFFICULTY_NAMES.get(str(profile.get("difficulty") or ""), ""),
                    "favorite": bool(profile.get("favorite", False)),
                    "category": level_category(profile),
                    # What its category gives it where it has none of its own (shown greyed).
                    "cat_threshold": profile_threshold(effective_profile(cfg_copy, profile))
                    if profile_threshold(profile) is None else None,
                    "cat_apps": len(effective_profile(cfg_copy, profile).get("selected_apps") or [])
                    if not isinstance(profile.get("selected_apps"), list)
                    and isinstance(effective_profile(cfg_copy, profile).get("selected_apps"), list) else None,
                    "parent": parents.get(key, ""),
                    "parent_choice": str(profile.get("startpos_parent") or "")
                    if isinstance(profile.get("startpos_parent"), str) else "",
                    "startpos": grouping and startpos_base(str(profile.get("name") or "")) is not None,
                    "mix": dict(profile.get("app_mute_volumes") or {})
                    if isinstance(profile.get("app_mute_volumes"), dict) else {},
                    "last_played": int(profile.get("last_played") or 0)
                    if isinstance(profile.get("last_played"), (int, float)) else 0,
                    "lists": lists.positions(str(profile.get("level_id") or "")) if lists is not None else None,
                }
            )
        rows.sort(key=lambda r: r["name"].casefold())
        self._levels_cache = (profiles, grouping, playing, rows, cat_settings, use_game, lists_rev, coins_rev)
        return rows

    @staticmethod
    def _level_stats_for_display(profile: dict[str, Any], use_game: bool = True) -> dict[str, Any]:
        """Best % and attempts (Levels tab, Overview, sidebar), as Settings > Best % and
        attempts says. Geometry Dash's own numbers win when they've been read: GD Quiet's
        count can be wrong (a practice run counted as a 100% best). With "Counted by GD
        Quiet", only GD Quiet's: old numbers from the game kept showing after switching."""
        gd_best = profile.get("gd_best") if use_game and isinstance(profile.get("gd_best"), (int, float)) else None
        gd_attempts = profile.get("gd_attempts") if use_game and isinstance(profile.get("gd_attempts"), int) else None
        practice = profile.get("gd_practice_best") if use_game else None
        return {
            "best": float(gd_best if gd_best is not None else (profile.get("best_percent") or 0.0)),
            "attempts": int(gd_attempts if gd_attempts is not None else (profile.get("attempts") or 0)),
            "practice_best": float(practice) if isinstance(practice, (int, float)) else None,
            "stats_from_game": gd_best is not None or gd_attempts is not None,
        }

    def add_level(self, name: str, threshold: Any = None, level_id: Any = None) -> dict[str, Any]:
        """Add a level (or update an existing one), using the current apps and capture settings.

        With a level ID the level is stored and matched by ID, so levels that share
        a name stay separate. "Name (12345)" typed into the name box works too.
        """
        self._clear_input_error()
        level_name = re.sub(r"\s+", " ", str(name or "")).strip()[:80]
        raw_id = str(level_id if level_id is not None else "").strip()
        if raw_id and not raw_id.isdigit():
            return self._refused("The level ID can only contain numbers.")
        lid = clean_level_id(raw_id)
        if lid is None:
            level_name, parsed = split_level_id(level_name)
            lid = clean_level_id(parsed)
        if not profile_key(level_name):
            return self._refused("Type a level name first.")
        moved_from = ""
        pct = None
        if threshold not in (None, ""):
            pct = _finite_pct(threshold)
            if pct is None:
                return self._refused("That needs to be a number.")
        note = ""
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            key = level_key(level_name, lid)
            same_name = [k for k, p in profiles.items()
                         if isinstance(p, dict) and profile_key(str(p.get("name") or "")) == profile_key(level_name)]
            if key not in profiles and lid is None:
                # Typed without its ID: the one saved level of that name (saved with
                # its ID) is the one meant. A second copy was made before.
                if len(same_name) == 1:
                    key = same_name[0]
                    lid = clean_level_id(profiles[key].get("level_id"))
            elif key not in profiles and lid is not None:
                # Now with its ID: the copy saved by name only becomes this one (its
                # %, apps and stats kept), instead of staying behind as a duplicate.
                by_name = [k for k in same_name if not profiles[k].get("level_id")]
                if len(by_name) == 1:
                    moved_from = by_name[0]
                    profiles[key] = profiles.pop(moved_from)
                    self._move_level_settings(moved_from, key, profiles)
                    if self._active_level_key == moved_from:
                        self._active_level_key = key
            existing = profiles.get(key)
            profile = build_level_profile(level_name, self.cfg, level_id=lid)
            if isinstance(existing, dict):
                if profile_key(str(existing.get("name") or "")) == profile_key(level_name):
                    level_name = str(existing.get("name") or level_name)   # "bloodbath" keeps "Bloodbath"
                profile = {**existing, "name": level_name, "level_id": lid}
            if pct is not None:
                profile["mute_at_percent"] = pct
                profile["enabled"] = True   # like the Levels tab: giving it a % means using it
                note = self._drop_useless_until(profile, pct)
            profiles[key] = profile
            self.cfg["level_profiles"] = profiles
            if key == self._active_level_key and profile_enabled(profile) and profile_threshold(profile) is not None:
                self._apply_enabled_level(profile)
        if moved_from:
            self._move_level_records(moved_from, key)
        self._save_cfg()
        self._footer_message = f"{'Updated' if existing else 'Added'} {format_level_label(level_name, lid)}." + (f" {note}" if note else "")
        log().info("Level %s by hand: %s, %% %s", "updated" if existing else "added", format_level_label(level_name, lid), profile.get("mute_at_percent"))
        return self.get_state()

    @staticmethod
    def _drop_useless_until(profile: dict[str, Any], pct: float) -> str:
        """A level's new mute % at or past its "Unmute at": that one can never unmute, so it's
        removed (it was kept and shown, but silently did nothing). Returns what to say, or ""."""
        until = profile_mute_until(profile)
        if until is None or until > pct:
            return ""
        profile.pop("mute_until_percent", None)
        return f"Removed this level's \"unmute at {until:g}%\": it needs to be above the new {pct:g}%."

    # A level's key changes when it gets its ID (saved by name only before). Everything
    # kept under the old key goes with it: it stayed behind, and the level looked new.

    def _move_level_settings(self, old: str, new: str, profiles: dict[str, Any]) -> None:
        """What the settings keep by level key. Must be called with cfg_lock held."""
        for name in ("goals", "practice_sections"):
            rows = self.cfg.get(name)
            if isinstance(rows, list):
                self.cfg[name] = [{**r, "level": new} if isinstance(r, dict) and r.get("level") == old else r for r in rows]
        for name in ("startpos_done", "tracker_memory"):   # (tracker_memory: the Tracker add-on's)
            by_key = self.cfg.get(name)
            if isinstance(by_key, dict) and old in by_key:
                kept = {k: v for k, v in by_key.items() if k != old}
                if name == "startpos_done" and isinstance(kept.get(new), list) and isinstance(by_key[old], list):
                    kept[new] = sorted({*kept[new], *by_key[old]})
                else:
                    kept.setdefault(new, by_key[old])
                self.cfg[name] = kept
        for k, p in list(profiles.items()):
            if isinstance(p, dict) and p.get("startpos_parent") == old:
                profiles[k] = {**p, "startpos_parent": new}

    def _move_level_records(self, old: str, new: str) -> None:
        """The files kept by level key (runs, deaths, start positions, heart rate, add-ons)."""
        for part in (self.run_stats, self.deaths, self.startpos_store, self.heart_store):
            try:
                part.move(old, new)
            except Exception:
                log().exception("Couldn't move %s's records to %s", old, new)
        for part in (self.run_stats, self.deaths):
            part.save()
        self._sp_cache = {}
        if old in self._session_bests:
            self._session_bests[new] = max(self._session_bests.pop(old), self._session_bests.get(new, 0.0))
        if self.runs.level == old:
            self.runs.level = new   # (the same run carries on)
        self._addons_event("level_moved", {"from": old, "to": new})
        log().info("Level %s is now %s: its runs, deaths, goals and notes went with it", old, new)

    def set_level_enabled(self, key: str, enabled: bool) -> dict[str, Any]:
        self._clear_input_error()
        log().info("Level %s switched %s", key, "on" if enabled else "off")
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            profile = profiles.get(key)
            if isinstance(profile, dict):
                profiles[key] = {**profile, "enabled": bool(enabled)}
                self.cfg["level_profiles"] = profiles
                # Turning on the level you're playing applies it (and starts watching) right away.
                if enabled and key == self._active_level_key:
                    self._apply_enabled_level(profiles[key])
        if not enabled and key == self._active_level_key:
            with self.cfg_lock:
                self._restore_overall_settings()
        self._save_cfg()
        if not enabled and key == self._active_level_key:
            self._pause_auto_watching(f"Watching paused: {self._active_level_name} was switched off.")
        return self.get_state()

    def set_level_threshold(self, key: str, threshold: Any) -> dict[str, Any]:
        """Set a level's %, or clear it with an empty value (the level then keeps the current %)."""
        self._clear_input_error()
        if threshold is None or str(threshold).strip() == "":
            pct: float | None = None
        else:
            pct = _finite_pct(threshold)
            if pct is None:
                return self._refused("That needs to be a number.")
        log().info("Level %s %% set to %s", key, pct)
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            profile = profiles.get(key)
            if isinstance(profile, dict):
                updated = {**profile, "mute_at_percent": pct}
                if pct is not None:
                    # Giving a level a % means you want it used, so switch it on.
                    updated["enabled"] = True
                    note = self._drop_useless_until(updated, pct)
                    if note:
                        self._footer_message = note
                profiles[key] = updated
                self.cfg["level_profiles"] = profiles
                if pct is not None and key == self._active_level_key:
                    self._apply_enabled_level(updated)
                elif pct is None:
                    # Cleared on the level being played: its category's or the overall % now
                    # (the old one stayed in use until another level was opened).
                    self._reapply_active_level([key])
        self._save_cfg()
        return self.get_state()

    def set_level_mute_until(self, key: str, value: Any) -> dict[str, Any]:
        """Set where a level's mute zone ends (audio comes back at this %), or clear it
        with an empty value (the level then uses the overall setting)."""
        self._clear_input_error()
        if value is None or str(value).strip() == "":
            pct: float | None = None
        else:
            pct = _finite_pct(value)
            if pct is None:
                return self._refused("That needs to be a number.")
            if pct <= 0:
                pct = None
            elif pct >= 100:
                # 100: muted to the end. It used to mean "use the overall setting", so a
                # level could never turn off an overall unmute zone.
                pct = 100.0
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            profile = profiles.get(key)
            if not isinstance(profile, dict):
                return self.get_state()
            threshold = profile_threshold(profile)
            if pct is not None and pct < 100 and threshold is not None and pct <= threshold:
                return self._refused(f"Unmute at needs to be above the mute % ({threshold:g}%).")
            profiles[key] = {**profile, "mute_until_percent": pct}
            self.cfg["level_profiles"] = profiles
        log().info("Level %s unmute-at set to %s", key, pct)
        self._save_cfg()
        return self.get_state()

    def set_level_apps(self, key: str, apps: Any) -> dict[str, Any]:
        """Choose which apps a level mutes. `apps=None` clears the choice so the
        level leaves your current app selection alone."""
        self._clear_input_error()
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            profile = profiles.get(key)
            if not isinstance(profile, dict):
                return self.get_state()
            updated = dict(profile)
            if apps is None:
                updated.pop("selected_apps", None)
            else:
                names = sorted(
                    {str(a).strip().lower() for a in (apps if isinstance(apps, (list, tuple)) else [])
                     if isinstance(a, str) and str(a).strip()}
                )
                updated["selected_apps"] = names
                if key == self._active_level_key and profile_enabled(updated):
                    self.cfg["selected_apps"] = list(names)
            profiles[key] = updated
            self.cfg["level_profiles"] = profiles
            if apps is None:
                self._reapply_active_level([key])   # (its category's or the overall apps now)
        self._save_cfg()
        if key == self._active_level_key and self.current_want_mute:
            self._apply_mute_state(True, force_reapply=True)
        return self.get_state()

    def set_level_parent(self, key: str, parent: str) -> dict[str, Any]:
        """"Group under" on the Levels tab: put this startpos copy under `parent`
        (a level's key), "" to let GD Quiet work it out, or "none" to never group it."""
        self._clear_input_error()
        choice = str(parent or "")
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            profile = profiles.get(key)
            if not isinstance(profile, dict) or choice == key:
                return self.get_state()
            if choice and choice != NOT_GROUPED and not isinstance(profiles.get(choice), dict):
                return self.get_state()
            if choice and choice != NOT_GROUPED and startpos_parents(profiles).get(choice):
                # Under a level that's itself grouped under another: two levels under
                # each other both vanished from the list and the Tracker add-on's sheet.
                return self._refused("That level is grouped under another one. Pick the main level instead.")
            updated = dict(profile)
            if choice:
                updated["startpos_parent"] = choice
            else:
                updated.pop("startpos_parent", None)
            profiles[key] = updated
            self.cfg["level_profiles"] = profiles
        self._save_cfg()
        log().info("Level %s grouped under %s", key, choice or "(automatic)")
        return self.get_state()

    def set_level_favorite(self, key: str, favorite: bool) -> dict[str, Any]:
        """Star a level: favorites are listed first on the Levels tab (and sync)."""
        self._clear_input_error()
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            profile = profiles.get(key)
            if not isinstance(profile, dict):
                return self.get_state()
            updated = dict(profile)
            if favorite:
                updated["favorite"] = True
            else:
                updated.pop("favorite", None)
            profiles[key] = updated
            self.cfg["level_profiles"] = profiles
        self._save_cfg()
        return self.get_state()

    STAT_KEYS = ("best_percent", "attempts", "gd_best", "gd_attempts", "gd_practice_best")

    def _forget_session_best(self, key: str) -> None:
        """The level's stats were reset or it was removed: the best this session goes too."""
        self._session_bests.pop(key, None)
        if key == self._active_level_key:
            self._run_best_before = 0.0

    def _note_startpos_complete(self, key: str, start: Any) -> None:
        """A run from part-way in reached 100%: remember the lowest start that has
        (the Tracker add-on's StartPOS best; kept whether the add-on is here or not)."""
        if not key or not isinstance(start, (int, float)) or start <= 3.0:
            return
        with self.cfg_lock:
            profile = (self.cfg.get("level_profiles") or {}).get(key)
            if not isinstance(profile, dict):
                return
            old = profile.get("sp_best_start")
            if isinstance(old, (int, float)) and old <= start:
                return
            # A new dict, like every other change (it was changed in place).
            profiles = dict(self.cfg.get("level_profiles") or {})
            profiles[key] = {**profile, "sp_best_start": round(float(start), 2)}
            self.cfg["level_profiles"] = profiles
        self._save_cfg()

    def reset_level_stats(self, key: str) -> dict[str, Any]:
        """Clear a level's best % and attempts (e.g. a wrong best from an older version).

        With game memory reading on, Geometry Dash's own numbers come back the
        next time the level is read; this mostly fixes numbers counted from the screen.
        """
        self._clear_input_error()
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            profile = profiles.get(key)
            if not isinstance(profile, dict):
                return self.get_state()
            updated = {k: v for k, v in profile.items() if k not in self.STAT_KEYS}
            try:
                updated["stats_epoch"] = int(profile.get("stats_epoch") or 0) + 1
            except (TypeError, ValueError):
                updated["stats_epoch"] = 1
            profiles[key] = updated
            self.cfg["level_profiles"] = profiles
        self._stats_pending.pop(key, None)
        self._forget_session_best(key)
        if self._stats_key == key:
            self._stats_best = 0.0
            self._stats_key = ""
        self._save_cfg()
        self._footer_message = f"Reset the best % and attempts for {updated.get('name') or key}."
        log().info("Stats reset for %s", key)
        return self.get_state()

    _removed_while_playing = ""   # the level removed from the list while it was being played

    def delete_level(self, key: str) -> dict[str, Any]:
        self._clear_input_error()
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            removed = profiles.pop(key, None)
            self.cfg["level_profiles"] = profiles
        self._forget_session_best(key)
        was_playing = (self._active_level_name, self._active_level_difficulty) if key == self._active_level_key else None
        if key == self._active_level_key:
            self._removed_while_playing = key   # (still in it: "Auto-add levels" doesn't add it straight back)
            self._active_level_key = ""
            self._active_level_difficulty = None
            self._active_level_name = ""
            with self.cfg_lock:
                self._restore_overall_settings()
            self._pause_auto_watching("Watching paused: the level you were playing was removed.")
        self._save_cfg()
        if isinstance(removed, dict):
            self._footer_message = f"Removed {removed.get('name') or key}."
            log().info("Level removed: %s", key)

            def restore(key: str = key, removed: dict[str, Any] = removed) -> bool:
                profiles = dict(self.cfg.get("level_profiles") or {})
                blank = profiles.get(key)
                if isinstance(blank, dict):
                    if not is_untouched_auto_level(blank):
                        return False   # added again meanwhile
                    # Auto-added again since (you played on): yours comes back, with what was played since.
                    removed = {**removed}
                    for stat in ("best_percent", "gd_best", "gd_attempts", "gd_practice_best", "last_played"):
                        values = [v for v in (removed.get(stat), blank.get(stat)) if isinstance(v, (int, float))]
                        if values:
                            removed[stat] = max(values)
                    if isinstance(blank.get("attempts"), int):
                        removed["attempts"] = int(removed.get("attempts") or 0) + blank["attempts"]
                profiles[key] = removed
                self.cfg["level_profiles"] = profiles
                self._removed_while_playing = ""
                # The level you were playing (and no other found since): use it again.
                if was_playing is not None and self._active_level_key in ("", key):
                    self._active_level_key = key
                    self._active_level_name, self._active_level_difficulty = was_playing
                    if profile_enabled(removed):
                        self._apply_enabled_level(removed)
                return True

            self._remember_undo(f"Removed {removed.get('name') or key}", restore)
        return self.get_state()

    # ---- Level sync (Discord account) ----

    def _level_profiles_ref(self) -> dict[str, Any]:
        """The live level profiles, not copied: read-only. Every change swaps in a new
        dict (never edited in place), so its identity says whether anything changed."""
        with self.cfg_lock:
            profiles = self.cfg.get("level_profiles")
            return profiles if isinstance(profiles, dict) else {}

    def _get_level_profiles(self) -> dict[str, Any]:
        with self.cfg_lock:
            return deepcopy(dict(self.cfg.get("level_profiles") or {}))

    def _replace_level_profiles(self, new: dict[str, Any], expected: dict[str, Any]) -> bool:
        """Swap in synced levels unless the user changed them since the sync started."""
        with self.cfg_lock:
            if dict(self.cfg.get("level_profiles") or {}) != expected:
                return False
            self.cfg["level_profiles"] = deepcopy(new)
            # If the sync changed the switched-on level you're playing, use it now.
            active = new.get(self._active_level_key) if self._active_level_key else None
            before = expected.get(self._active_level_key) if self._active_level_key else None
            if isinstance(active, dict) and active != before and profile_enabled(active):
                self._remember_overall_settings()
                self.cfg.update(apply_level_profile(self.cfg, effective_profile(self.cfg, active)))
            removed_active = bool(self._active_level_key) and self._active_level_key not in new
            if removed_active:
                self._restore_overall_settings()
        if removed_active:
            self._active_level_key = ""
            self._active_level_difficulty = None
            self._active_level_name = ""
        self._save_cfg()
        if removed_active:
            # Removed on another PC while you play it: the same as removing it here
            # (watching it turned on is paused; it stayed on before).
            self._pause_auto_watching("Watching paused: the level you were playing was removed on another PC.")
        return True

    def sync_levels_now(self) -> dict[str, Any]:
        self.level_sync.request_sync()
        return self.get_state()

    # ---- Discord account (Supabase) ----

    def discord_sign_in(self) -> dict[str, Any]:
        self.auth.start_sign_in()
        return self.get_state()

    def discord_cancel_sign_in(self) -> dict[str, Any]:
        self.auth.cancel_sign_in()
        return self.get_state()

    def discord_sign_out(self) -> dict[str, Any]:
        self._discord_unlink()   # (the roles GD Quiet gave in the GD Quiet Discord go: app_discord_link.py)
        self.auth.sign_out()
        return self.get_state()
