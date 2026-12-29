"""Setup profiles (Settings > Setup profiles, off until turned on there): named sets of the
settings that change between the ways you play, like "Streaming" (overlay, clips, Discord
deafen) and "Practice" (quiet, no clips), switched in one click.

A profile holds only PROFILE_KEYS: how and when apps are muted, Discord, recording, OBS
and alerts. Never your levels, accounts, sign-ins, devices or the look of GD Quiet.
This file is the pure part (what's kept and checking it); app_setups.py uses it."""

from __future__ import annotations

import copy
import re
import secrets
import time
from typing import Any

PROFILE_KEYS = (
    # muting
    "audio_mode", "ducking_volume", "mute_at_percent", "mute_until_percent", "fade_in_mode", "mute_stages",
    "app_mute_volumes", "pause_apps", "selected_apps", "level_overall_mute", "unmute_on_death",
    "unmute_on_pause", "unmute_at_100", "mute_only_full_runs", "rules_enabled", "heart_nerves",
    # sounds, alerts and notifications
    "sound_feedback", "alert_new_best_sound", "hype_song", "hype_volume", "alert_overlay", "popup_on", "popup_over_game", "popup_sound", "dnd_while_muted",
    # Discord
    "auto_deafen",
    # recording and OBS
    "keep_audio_in_recordings", "hide_game_audio", "obs_overlay_enabled", "overlay_level_info", "heart_overlay",
    "obs_clip_enabled", "obs_clip_on_best", "obs_clip_on_complete", "obs_clip_trim", "obs_clip_long_attempts",
    "obs_clip_discord",
)
MAX_PROFILES = 20
MAX_NAME = 40


def clean_name(name: Any) -> str:
    return re.sub(r"\s+", " ", name).strip()[:MAX_NAME] if isinstance(name, str) else ""


def snapshot(cfg: dict[str, Any]) -> dict[str, Any]:
    """The settings a profile keeps, as they are in `cfg` now."""
    return {key: copy.deepcopy(cfg[key]) for key in PROFILE_KEYS if key in cfg}


def new_profile(name: str, cfg: dict[str, Any]) -> dict[str, Any]:
    return {"id": secrets.token_hex(4), "name": clean_name(name), "settings": snapshot(cfg), "saved_at": int(time.time())}


def unknown_setting(key: Any, value: Any) -> bool:
    """A setting this GD Quiet doesn't have at all (a beta add-on's while it isn't here): kept."""
    from config import DEFAULT_CONFIG

    return (isinstance(key, str) and key not in DEFAULT_CONFIG and re.fullmatch(r"[a-z][a-z0-9_]{0,39}", key) is not None
            and isinstance(value, (str, int, float, bool)))


def clean_profiles(raw: Any) -> list[dict[str, Any]]:
    """Saved profiles as they may be used: each with an id, a name and only PROFILE_KEYS."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        pid = item.get("id")
        name = clean_name(item.get("name"))
        settings = item.get("settings")
        if not isinstance(pid, str) or not re.fullmatch(r"[0-9a-f]{4,16}", pid) or pid in seen or not name:
            continue
        if not isinstance(settings, dict):
            continue
        seen.add(pid)
        saved_at = item.get("saved_at")
        out.append({
            "id": pid, "name": name,
            # (Settings it doesn't know, like a beta add-on's while it isn't here, are kept as
            # they are: only PROFILE_KEYS are ever applied, see differences.)
            "settings": {k: v for k, v in settings.items() if k in PROFILE_KEYS or unknown_setting(k, v)},
            "saved_at": int(saved_at) if isinstance(saved_at, (int, float)) and not isinstance(saved_at, bool) else 0,
        })
        if len(out) >= MAX_PROFILES:
            break
    return out


def differences(cfg: dict[str, Any], settings: dict[str, Any]) -> list[str]:
    """The profile's settings that differ from `cfg` now."""
    return [key for key in PROFILE_KEYS if key in settings and cfg.get(key) != settings[key]]
