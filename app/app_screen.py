"""Reading the level from the screen or Geometry Dash's memory: the read area,
the screen test, level detection, and turning each reading into a run."""

from __future__ import annotations

import base64
import io
import threading
import time
import tkinter as tk
from typing import Any

from PIL import Image
from app_categories import effective_profile
from app_helpers import AppPart, _PRESET_MAP, stage_volume_for
from app_mute_log import percent_source
from common import RegionSelectorOverlay, fade_volume_for_percent
from diagnostics import log
from memory_reader import DIFFICULTY_NAMES
from profiles import (
    clean_level_id,
    find_lookalike_level,
    find_matching_profile,
    level_key,
    profile_enabled,
    profile_key,
    profile_threshold,
)
from screen_reader import (
    ScreenReading,
    find_window_client_rect,
    format_level_label,
    probe_level_label,
    split_level_id,
)
from window_audio import play_chime


class ScreenMixin(AppPart):
    def _describe_region_mode(self) -> str:
        with self.cfg_lock:
            mode = self.cfg.get("watch_mode")
            reg = self.cfg.get("custom_region")
        if mode == "custom_region" and isinstance(reg, dict):
            preset = reg.get("preset")
            if preset:
                return f"Preset: {preset}"
            if reg.get("kind") == "window_rel":
                return "Custom box (locked to window)"
            if reg.get("kind") == "screen":
                return f"Custom screen ({reg.get('width')}x{reg.get('height')})"
        return "Auto top 12%"

    def _get_preview_data_url(self, reading: ScreenReading | None) -> str | None:
        if reading is None or reading.preview_image is None:
            # Return the last cached preview so the frontend keeps showing it
            # between preview_interval ticks instead of flickering.
            return self._cached_preview_url
        rid = id(reading)
        if self._cached_preview_reading_id == rid and self._cached_preview_url is not None:
            return self._cached_preview_url
        try:
            thumb = reading.preview_image.copy()
            thumb.thumbnail((520, 180), Image.Resampling.BILINEAR)   # LANCZOS cost far more, 4x a second
            buf = io.BytesIO()
            thumb.save(buf, format="PNG")
            encoded = base64.b64encode(buf.getvalue()).decode("ascii")
            url = f"data:image/png;base64,{encoded}"
            self._cached_preview_reading_id = rid
            self._cached_preview_url = url
            return url
        except Exception:
            return None

    def set_region_preset(self, preset: str) -> dict[str, Any]:
        if preset == "auto":
            with self.cfg_lock:
                self.cfg["watch_mode"] = "auto_window"
                self.cfg["custom_region"] = None
            self._save_cfg()
            return self.get_state()

        coords = _PRESET_MAP.get(preset)
        if coords is not None:
            rx, ry, rw, rh = coords
            with self.cfg_lock:
                self.cfg["watch_mode"] = "custom_region"
                self.cfg["custom_region"] = {
                    "kind": "window_rel",
                    "preset": preset,
                    "rx": round(rx, 5),
                    "ry": round(ry, 5),
                    "rw": round(rw, 5),
                    "rh": round(rh, 5),
                }
            self._save_cfg()
        return self.get_state()

    def pick_region_now(self, target: str = "percent") -> dict[str, Any]:
        """Drag a box on screen. target="percent" sets the % region, "level" the Eclipse label box."""
        for_level = target == "level"
        if self._region_picking:
            return self.get_state()
        self._region_picking = True

        done = threading.Event()

        def worker() -> None:
            try:
                if self.window is not None:
                    try:
                        self.window.minimize()
                    except Exception:
                        pass
                time.sleep(0.18)
                root = tk.Tk()
                root.withdraw()

                def on_sel(left: int, top: int, width: int, height: int) -> None:
                    with self.cfg_lock:
                        target_proc = str(self.cfg.get("target_process") or "geometrydash.exe")
                    rect = find_window_client_rect(target_proc)
                    if rect is not None:
                        wx, wy, ww, wh = rect
                        if ww > 0 and wh > 0:
                            cx = left + width / 2
                            cy = top + height / 2
                            if wx <= cx <= wx + ww and wy <= cy <= wy + wh:
                                reg = {
                                    "kind": "window_rel",
                                    "rx": round((left - wx) / ww, 5),
                                    "ry": round((top - wy) / wh, 5),
                                    "rw": round(width / ww, 5),
                                    "rh": round(height / wh, 5),
                                }
                            else:
                                reg = {"kind": "screen", "left": left, "top": top, "width": width, "height": height}
                        else:
                            reg = {"kind": "screen", "left": left, "top": top, "width": width, "height": height}
                    else:
                        reg = {"kind": "screen", "left": left, "top": top, "width": width, "height": height}
                    with self.cfg_lock:
                        if for_level:
                            self.cfg["level_label_region"] = reg
                        else:
                            self.cfg["watch_mode"] = "custom_region"
                            self.cfg["custom_region"] = reg
                    self._save_cfg()
                    try:
                        root.destroy()
                    except Exception:
                        pass

                def on_cancel() -> None:
                    try:
                        root.destroy()
                    except Exception:
                        pass

                RegionSelectorOverlay(
                    root, on_selected=on_sel, on_cancel=on_cancel,
                    target="the level's name" if for_level else "the % number",
                )
                root.mainloop()
            except Exception:
                pass
            finally:
                self._region_picking = False
                if self.window is not None:
                    try:
                        # (restore() would also un-maximize a maximized window.)
                        if self._maximized:
                            self.window.maximize()
                        else:
                            self.window.restore()
                    except Exception:
                        pass
                done.set()

        threading.Thread(target=worker, daemon=True).start()
        done.wait(timeout=120)
        return self.get_state()

    def toggle_screen_test(self) -> dict[str, Any]:
        stopped_early = False
        need_enable_watch = False
        with self.test_lock:
            if self.test_session.active:
                self.test_session.stop()
                stopped_early = True
            else:
                with self.cfg_lock:
                    if not self.cfg.get("watch_enabled", True):
                        self.cfg["watch_enabled"] = True
                        need_enable_watch = True
                self._test_turned_watching_on = need_enable_watch
                self.test_session.start()

        if stopped_early:
            self._end_screen_test()
            return self.get_state()

        if need_enable_watch:
            self._save_cfg()
        if self.current_want_mute:
            self._apply_mute_state(False, why="The screen test started (it never mutes)")
        return self.get_state()

    def _end_screen_test(self) -> None:
        """The screen test ended: pause watching again if the test switched it on."""
        if not getattr(self, "_test_turned_watching_on", False):
            return
        self._test_turned_watching_on = False
        with self.cfg_lock:
            self.cfg["watch_enabled"] = False
        self._save_cfg()
        self._apply_mute_state(False, why="The screen test ended: watching paused again")

    def _on_level_result(
        self, candidate: str | None, raw: str | None, error: str | None, status: str = "ok"
    ) -> None:
        """Called by the level-label thread after each scan (runs even while muting is paused)."""
        if self._closing or not self.cfg.get("level_label_enabled", False):
            return
        new_status = "error" if error else "covered" if status == "covered" else "no_window" if raw is None else "scanning"
        if new_status != self._level_scan_status:
            log().info(
                "Level scan: %s%s",
                {"error": "error", "covered": "game covered by another window", "no_window": "game not found",
                 "scanning": "reading labels"}[new_status],
                f" ({error})" if error else "",
            )
        if error:
            self._level_detection_error = error
            self._level_scan_status = "error"
        elif status == "covered":
            self._level_scan_status = "covered"
        elif raw is None:
            self._level_scan_status = "no_window"
            if self._active_level_key:
                self._active_level_key = ""
                self._active_level_difficulty = None
                self._active_level_name = ""
            self._pause_auto_watching("Watching paused: Geometry Dash was closed.")
        else:
            self._last_level_label_raw = raw.strip()
            self._level_detection_error = ""
            self._level_scan_status = "scanning"
            self._last_level_scan_at = time.time()
        level_name = (candidate or "").strip()
        if status == "memory":
            if level_name:
                self._on_memory_level(candidate or level_name)
            self._apply_memory_stats()
        elif level_name:
            with self.cfg_lock:
                profiles = dict(self.cfg.get("level_profiles") or {})
            name, level_id = split_level_id(level_name)
            if level_id:
                self._seen_id_labels = True
            # "name (levelID)" labels match by ID only; name-only labels by name.
            key = find_matching_profile(profiles, level_name)
            if key is None and level_id:
                # An almost-identical ID on a same-named level is an OCR misread.
                key = find_lookalike_level(profiles, level_name)
                if key is not None:
                    log().info("Read %r as saved level %s (ID misread)", level_name, key)
            if key is None:
                uses_ids = self._seen_id_labels or any(
                    isinstance(p, dict) and p.get("level_id") for p in profiles.values()
                )
                if not level_id and uses_ids:
                    # Plain text that isn't a saved level (menu words, usernames)
                    # while you use ID labels: not a level, so change nothing.
                    if level_name != self._last_ignored_text:
                        self._last_ignored_text = level_name
                        log().info("Ignored text without a level ID: %r", level_name)
                    return
                key = level_key(name, level_id)
            if key and key != self._active_level_key:
                self._activate_level_profile(level_name, key)

    def _level_key_for(self, name: str, level_id: Any, profiles: dict[str, Any]) -> str:
        """The saved level a name and ID read from game memory belong to, or the key a new one
        gets. Memory reads are exact: an ID only matches that ID, a name only the same name."""
        level_id = clean_level_id(level_id)
        if level_id:
            return next((k for k, p in profiles.items()
                         if isinstance(p, dict) and (k == f"id:{level_id}" or clean_level_id(p.get("level_id")) == level_id)),
                        level_key(name, level_id))
        wanted = profile_key(name)
        if not wanted or isinstance(profiles.get(wanted), dict):
            return wanted
        return next((k for k, p in profiles.items() if isinstance(p, dict) and profile_key(str(p.get("name") or "")) == wanted), wanted)

    def _on_memory_level(self, label: str) -> None:
        """A level read from game memory: "name (id)", "Level <id> (id)" or just "name".

        Memory reads are exact, so none of the OCR guesswork applies: an ID only
        matches that ID (no "misread ID" look-alikes) and a name only matches the
        same name (no fuzzy spelling, so "Clubstep 2" never becomes "Clubstep").
        """
        name = getattr(label, "level_name", None)
        level_id = getattr(label, "level_id", None)
        if name is None:
            name, level_id = split_level_id(str(label))
        level_id = clean_level_id(level_id)
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
        key = self._level_key_for(name, level_id, profiles)
        if not key:
            return
        stars = getattr(label, "stars", None)
        difficulty = getattr(label, "difficulty", None)
        self._remember_difficulty(key, stars, difficulty)
        self._active_memory_label, self._active_memory_key = str(label), key
        with self.cfg_lock:
            add_local = bool(self.cfg.get("memory_auto_add_local", True))
        # Your own and editor levels have no ID; "Auto-add your own levels" decides if they're added.
        exact = add_local or not getattr(label, "local", False)
        if key != self._active_level_key:
            self._activate_level_profile(
                str(label), key, exact=exact, parts=(name, level_id), stars=stars, difficulty=difficulty
            )
        elif difficulty:
            self._active_level_difficulty = difficulty

    def _apply_memory_stats(self) -> None:
        """Copy Geometry Dash's own attempts and best % (read from memory) onto the
        level being played. They're exact, unlike counting deaths from the screen,
        and include everything played before GD Quiet was installed."""
        with self.cfg_lock:
            # (Only when game memory is where they come from: Settings > Best % and attempts.)
            if not self.cfg.get("memory_read_stats", True) or self._stats_source() != "memory":
                return
        watcher = getattr(self, "watcher", None)
        info = getattr(watcher, "memory_level_info", None)
        label = getattr(watcher, "memory_level_label", None)
        key = self._active_level_key
        if not key or not isinstance(label, str) or label != self._active_memory_label or key != self._active_memory_key:
            return
        values = {
            "gd_attempts": getattr(info, "attempts", None),
            "gd_best": getattr(info, "best", None),
            "gd_practice_best": getattr(info, "practice_best", None),
        }
        values = {k: int(v) for k, v in values.items() if isinstance(v, int) and not isinstance(v, bool)}
        if not values:
            return
        new_best = False
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            profile = profiles.get(key)
            if not isinstance(profile, dict):
                return
            # Stats only go up (level sync keeps the higher number too). Lowering them made a
            # tug-of-war: sync put the cloud's higher best back, memory lowered it again,
            # once a minute, each time logged as a "new best", saved and synced.
            values = {
                k: v for k, v in values.items()
                if not isinstance(profile.get(k), (int, float)) or isinstance(profile.get(k), bool) or v > profile[k]
            }
            updated = {**profile, **values}
            if updated == profile:
                return
            old_best = profile.get("gd_best")
            new_best = "gd_best" in values and isinstance(old_best, (int, float)) and values["gd_best"] > old_best
            profiles[key] = updated
            self.cfg["level_profiles"] = profiles
        if new_best and profile.get("gd_best") is not None:
            log().info("New best on %s: %s%% (from Geometry Dash)", updated.get("name") or key, values.get("gd_best"))
        # Attempts change every death: save at most every 10 s (a new best right away).
        now = time.monotonic()
        if new_best or now - self._gd_stats_saved_at >= 10.0:
            self._gd_stats_saved_at = now
            self._save_cfg()

    def _remember_difficulty(self, key: str | None, stars: int | None, difficulty: str | None) -> None:
        """Save the stars and difficulty read from memory on an already saved level."""
        if not key or (stars is None and not difficulty):
            return
        changed = False
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            profile = profiles.get(key)
            if isinstance(profile, dict):
                updated = dict(profile)
                if stars is not None:
                    updated["stars"] = int(stars)
                if difficulty:
                    updated["difficulty"] = difficulty
                if updated != profile:
                    profiles[key] = updated
                    self.cfg["level_profiles"] = profiles
                    changed = True
        if changed:
            self._save_cfg()

    def _active_level_pct(self, cfg_copy: dict[str, Any]) -> float | None:
        """The % of the level being played (or its category's), if it's switched on and has one."""
        profile = effective_profile(cfg_copy, (cfg_copy.get("level_profiles") or {}).get(self._active_level_key))
        if isinstance(profile, dict) and profile_enabled(profile):
            return profile_threshold(profile)
        return None

    def _level_mute_gate_text(self, cfg_copy: dict[str, Any]) -> str:
        if cfg_copy.get("level_label_enabled", False) and cfg_copy.get("level_demons_only", False):
            if self._known_non_demon():
                name = DIFFICULTY_NAMES.get(str(self._active_difficulty()), "")
                return f"Not muting: {self._active_level_name} is {name}, not a demon"
        if not self._own_level_pct_only(cfg_copy):
            return ""
        profile = effective_profile(cfg_copy, (cfg_copy.get("level_profiles") or {}).get(self._active_level_key))
        if isinstance(profile, dict) and profile_enabled(profile):
            pct = profile_threshold(profile)
            if pct is None:
                return f"Not muting: {self._active_level_name} has no % set"
            return f"Muting at {pct:g}% for {self._active_level_name}"
        if self._active_level_name:
            return f"Not muting: {self._active_level_name} isn't switched on"
        return "Not muting: no switched-on level detected"

    def _level_scan_status_text(self, cfg_copy: dict[str, Any]) -> str:
        if not cfg_copy.get("level_label_enabled", False):
            return "Off"
        if self._level_scan_status == "no_window":
            return "Waiting for Geometry Dash to open"
        if self._level_scan_status == "covered":
            return "Paused: another window is covering Geometry Dash"
        if self._level_scan_status == "error":
            return f"Scan error: {self._level_detection_error[:80]}"
        if self._last_level_scan_at:
            ago = max(0, int(time.time() - self._last_level_scan_at))
            paused = "" if cfg_copy.get("watch_enabled", True) else " (muting is paused, levels still load)"
            return f"Scanning every second · last scan {ago}s ago{paused}"
        return "Starting…"

    def test_level_detection(self) -> dict[str, Any]:
        """One-off scan of the label box for the Levels tab's Test button."""
        with self.cfg_lock:
            region = self.cfg.get("level_label_region")
            target = str(self.cfg.get("target_process") or "geometrydash.exe")
            profiles = dict(self.cfg.get("level_profiles") or {})
        try:
            probe = probe_level_label(region, target)
        except Exception as exc:
            self._level_test = {"ok": False, "problem": f"Test failed: {exc}", "at": time.time()}
            return self.get_state()

        match_key = find_matching_profile(profiles, probe.name) if probe.name else None
        match = profiles.get(match_key) if match_key else None
        preview = None
        if probe.image is not None:
            try:
                img = probe.image
                if img.width > 520:
                    img = img.resize((520, max(1, int(img.height * 520 / img.width))))
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                preview = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            except Exception:
                preview = None
        self._level_test = {
            "ok": bool(probe.name),
            "name": split_level_id(probe.name or "")[0],
            "level_id": split_level_id(probe.name or "")[1] or "",
            "raw": probe.raw_text,
            "problem": probe.problem,
            "matched_name": (
                format_level_label(str(match.get("name") or match_key), match.get("level_id"))
                if isinstance(match, dict)
                else ""
            ),
            "matched_enabled": profile_enabled(match) if isinstance(match, dict) else None,
            "preview": preview,
            "at": time.time(),
        }
        return self.get_state()

    _override_by = "From the tray menu"   # who set _tray_audio_override (the console says so itself)

    def _mute_reason(self, muted: bool, reading: ScreenReading, threshold: float, testing: bool,
                     watch_enabled: bool, level_ok: bool, rule_mute: bool | None,
                     plat: dict[str, Any] | None = None) -> str:
        """Why the watch loop muted or unmuted, in words (Troubleshooting > Why it muted)."""
        if self._tray_audio_override is not None:
            return self._override_by
        if rule_mute is not None and not testing and watch_enabled:
            return self._rule_audio_by or "A rule"
        if plat is not None and not testing and watch_enabled:
            return str(plat.get("why") or "Platformer level")
        if muted:
            return f"Passed the mute % ({threshold:g}%)"
        if testing:
            return "The screen test is running (it never mutes)"
        if not watch_enabled:
            return "Watching is paused"
        if not level_ok:
            if not self._run_allows_mute():
                return "Not a run from the start (practice or a start position)"
            with self.cfg_lock:
                cfg_copy = dict(self.cfg)
            return self._level_mute_gate_text(cfg_copy) or "This level isn't set to mute"
        pct = reading.percent
        if pct is None:
            return "Left the level" if not reading.is_playing else "Couldn't read the %"
        if reading.stalled:
            return "Paused" if reading.paused else "Died"
        if pct >= 100.0:
            return "Beat the level (100%)"
        if pct < threshold:
            return f"A new attempt, below the mute % ({threshold:g}%)"
        return "Past the end of the mute zone"

    def _percent_for_log(self, percent: float | None, now_m: float) -> str:
        if percent is not None:
            return f"{percent:g}%"
        seen_at = getattr(self, "_last_percent_seen_at", None)
        if seen_at is None:
            return "?% (no % seen yet)"
        return f"?% (no % seen for {now_m - seen_at:.1f}s)"

    def _on_screen_reading(self, reading: ScreenReading) -> None:
        if self._closing:
            return
        with self.test_lock:
            testing = self.test_session.active
            if testing:
                self.test_session.record(reading.percent)
                if self.test_session.remaining_seconds() <= 0.0:
                    self.test_session.stop()
                    testing = False
                    self._end_screen_test()

        # Level-label results normally arrive via _on_level_result; this path is a fallback.
        if reading.level_name_candidate or reading.level_label_raw is not None or reading.level_detection_error:
            self._on_level_result(
                reading.level_name_candidate, reading.level_label_raw, reading.level_detection_error
            )
        self._startpos_sync()   # (start positions the level reader found: kept per level)

        with self.cfg_lock:
            watch_enabled = bool(self.cfg.get("watch_enabled", True))
            remute_interval_s = max(0.1, min(5.0, float(self.cfg.get("remute_interval_s", 0.4))))
            unmute_on_death = bool(self.cfg.get("unmute_on_death", True))
            unmute_on_pause = bool(self.cfg.get("unmute_on_pause", True))
            sound_feedback = bool(self.cfg.get("sound_feedback", False))
            fade_mode = str(self.cfg.get("fade_in_mode", "off"))
            stages = list(self.cfg.get("mute_stages") or [])
            threshold = float(self.cfg.get("mute_at_percent", 50.0))
            audio_mode = str(self.cfg.get("audio_mode", "mute"))
        if self._rule_threshold_override is not None:
            threshold = self._rule_threshold_override

        self._follow_runs(reading)
        level_ok = self._level_allows_mute() and self._run_allows_mute()
        # Platformer levels (Platformer tab, when on): no % in them, so the tab's choice
        # decides instead (and a level's own % settings don't apply).
        plat = self._platformer_now()
        should_mute = reading.should_mute if plat is None else bool(plat["mute"])
        if plat is not None:
            level_ok = self._platformer_level_ok() and self._run_allows_mute()
        rule_mute = self._rule_audio_override   # a rule's mute / unmute (this attempt)
        if self._tray_audio_override is not None:
            effective_mute = self._tray_audio_override
        elif rule_mute is not None and not testing and watch_enabled:
            effective_mute = rule_mute
        else:
            effective_mute = bool(not testing and watch_enabled and level_ok and should_mute)
        fade_volume = None
        stage_volume = None
        nerves = self._nerves_fade(reading.percent, threshold, bool(reading.stalled))   # (asked at every reading: it learns the usual heart rate)
        if (self._tray_audio_override is None and rule_mute is None and not testing and watch_enabled and level_ok
                and not effective_mute and plat is None):
            # Mute stages: steps that turn apps down before the threshold.
            stage_volume = stage_volume_for(reading.percent, threshold, stages)
            # How far into the fade we are (100 at its start, 0 at the threshold).
            # The apply worker turns that into each app's own volume, so every
            # app fades toward its Audio mixer level.
            fade_volume = fade_volume_for_percent(reading.percent, threshold, fade_mode, 0.0)
            if nerves is not None:
                fade_volume = nerves if fade_volume is None else min(nerves, fade_volume)
            if (reading.percent is None and reading.is_playing) or reading.confirming_mute:
                # The % went unreadable for a moment mid-run, or it's just past the mute %
                # and the next reading has to agree first: keep apps where they are
                # instead of letting audio blip back up.
                stage_volume, fade_volume = self._current_stage, self._current_fade_volume
            if reading.stalled and (unmute_on_pause if reading.paused else unmute_on_death):
                # Died or paused (the % stopped) before the mute %: audio comes back now, like it does past it.
                stage_volume = fade_volume = None

        now_m = time.monotonic()
        if reading.percent is not None:
            self._last_percent_seen_at = now_m
            self._last_percent_value = reading.percent
        mute_changed = effective_mute != self.current_want_mute
        fade_changed = fade_volume != self._current_fade_volume
        stage_changed = stage_volume != self._current_stage
        fade_due = stage_changed or fade_changed and (
            fade_volume is None
            or self._current_fade_volume is None
            or now_m - self._last_audio_enforce_at >= 0.15
        )
        why = ""
        if mute_changed:
            why = self._mute_reason(effective_mute, reading, threshold, testing, watch_enabled, level_ok, rule_mute, plat)
            log().info(
                "%s%s at %s (threshold %g%%%s%s): %s",
                ("Ducked" if audio_mode == "duck" else "Muted") if effective_mute else "Restored audio",
                " (output device)" if getattr(self.audio_ctrl, "device_mode", False) else "",
                self._percent_for_log(reading.percent, now_m),
                threshold,
                f", level {self._active_level_name}" if self._active_level_name else "",
                "" if level_ok else ", blocked: level has no switched-on %",
                why,
            )
        if mute_changed or fade_due:
            if effective_mute or fade_due:
                self._last_audio_enforce_at = now_m
            self._apply_mute_state(effective_mute, fade_volume=fade_volume, stage_volume=stage_volume, why=why,
                                   percent=reading.percent, source=percent_source(reading.raw_text), logged=mute_changed)
            if mute_changed and sound_feedback:
                play_chime("mute" if effective_mute else "unmute", self._custom_sound("mute" if effective_mute else "unmute"))
            if mute_changed and effective_mute and reading.percent is not None and rule_mute is None:
                self._raise_alert(f"Past {threshold:g}%: {'ducked' if audio_mode == 'duck' else 'muted'}")
            if mute_changed:
                self._rules_event("muted" if effective_mute else "unmuted")
        elif effective_mute and (now_m - self._last_audio_enforce_at) >= remute_interval_s:
            self._last_audio_enforce_at = now_m
            self._apply_mute_state(True, force_reapply=True)
        elif stage_volume is not None and (now_m - self._last_audio_enforce_at) >= remute_interval_s:
            # A step holds one volume for a while: re-apply it now and then too, so a
            # sound that starts mid-step (a new video or tab) is turned down as well.
            self._last_audio_enforce_at = now_m
            self._apply_mute_state(False, force_reapply=True, fade_volume=fade_volume, stage_volume=stage_volume)

        self._track_stats(reading, testing)
        self._stats_note(reading)

        with self.reading_lock:
            self._latest_reading = reading

    def _follow_runs(self, reading: ScreenReading) -> None:
        """Feed the run tracker; record deaths and announce new bests."""
        now = time.monotonic()
        watcher = getattr(self, "watcher", None)
        try:
            in_level = watcher.in_level if watcher is not None else None
        except Exception:
            in_level = None
        if in_level is False:
            self._last_menu_at = now
        if in_level is None:
            # No game memory: a level is open while there's a % to read.
            self._tell_clipper_level(reading.percent is not None, leave_after=self.LEAVE_LEVEL_NO_MEMORY_S)
        else:
            self._tell_clipper_level(in_level)
        key = self._active_level_key
        was = (self.runs.level, self.runs.start, self.runs._started)
        attempt_before = (self.runs._started, self.runs.started_at, self.runs.level)
        events = self.runs.update(key, reading.percent, now, entered_level=now - self._last_menu_at < 5.0)
        # Judge the run that just ended against the best from before it, then
        # remember the best the new run has to beat.
        for event in events:
            self._heart_attempt(event)
            self._record_run(event)
            if event["type"] == "run_end":
                self._on_run_end(event)
            elif event["type"] == "complete" and event.get("full") is False:
                self._note_startpos_complete(key, event.get("start"))   # the Tracker add-on's StartPOS best
            elif event["type"] == "complete" and event.get("full") is not False:
                self._announce(f"{self._level_display_name() or 'Level'} complete!", sound=not self._hype_play())
                self._notify("best", "Level beaten!", "{0} complete!", self._level_display_name() or "Level")
                self._auto_clip("complete", 100.0, event.get("started_at"))
        if events or (self.runs.level, self.runs.start, self.runs._started) != was:
            self._run_best_before = self._best_to_beat(key)
        new_attempt = self.runs._started and (self.runs._started, self.runs.started_at, self.runs.level) != attempt_before
        if new_attempt:
            if reading.percent is not None and reading.percent < 90.0:   # (not the end screen's 100%)
                self.hype.stop()
            self._heart_note_new_run(self.runs.level)
        self._rules_on_runs(events, bool(new_attempt))
