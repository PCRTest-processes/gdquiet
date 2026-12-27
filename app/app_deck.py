"""Stream Deck and chat-bot links (OBS tab).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature.

When turned on, the local server (the one the OBS overlay uses, on this PC
only) answers links like http://127.0.0.1:8765/deck/<key>/pause. A Stream
Deck button, Streamer.bot or a chat bot opens the link; GD Quiet pauses
watching, saves a clip, runs a rule, or answers with a line of text for chat
("Best on Bloodbath: 87%").

The key is random and only shown on the OBS tab: a web page can't guess it,
so it can't press these buttons for you. "New links" makes a new key (the
old links stop working). Nothing here touches Geometry Dash: every action is
one GD Quiet already has a button for.
"""

from __future__ import annotations

import hmac
import json
import math
import re
import secrets
import time
from typing import Any

from app_helpers import AppPart, set_clipboard_text
from diagnostics import log
from run_stats import show_pct
from screen_reader import split_level_id

DeckAnswer = tuple[int, bytes, str]

# What the OBS tab lists: (path, what it does). Rules add their own ("rule/<id>").
DECK_ACTIONS: tuple[tuple[str, str], ...] = (
    ("toggle", "Pause or resume watching"),
    ("pause", "Pause watching"),
    ("resume", "Resume watching"),
    ("mute", "Mute now (this attempt)"),
    ("unmute", "Unmute and undeafen everything"),
    ("threshold/up", "Mute % up 5"),
    ("threshold/down", "Mute % down 5"),
    ("clip", "Save an OBS clip"),
    ("status", "Everything, as JSON (for scripts)"),
)
DECK_TEXTS: tuple[tuple[str, str], ...] = (
    ("text/level", "The level you're playing"),
    ("text/best", "Your best on it"),
    ("text/attempts", "Attempts on it"),
    ("text/runs", "Your runs on it (best runs, runs to the end)"),
    ("text/session", "Attempts and deaths this session"),
    ("text/percent", "The % right now"),
)
THRESHOLD_STEP = 5.0


def _line(text: str) -> str:
    """One line of plain text for chat (no control characters, not too long)."""
    return re.sub(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]+", " ", str(text)).strip()[:300]


class DeckMixin(AppPart):
    """Stream Deck and chat-bot links. Part of GDQuietWebApp (web_ui.py)."""

    # ---- turning it on and off ----

    def _deck_on(self) -> bool:
        with self.cfg_lock:
            return bool(self.cfg.get("deck_enabled", False)) and bool(self.cfg.get("deck_token"))

    def _overlay_on(self) -> bool:
        with self.cfg_lock:
            return bool(self.cfg.get("obs_overlay_enabled", False))

    def _deck_base_url(self) -> str:
        """The start of every link, or "" while they're off (or the server couldn't start)."""
        if not self._deck_on() or not self.obs_overlay_server.running:
            return ""
        with self.cfg_lock:
            token = str(self.cfg.get("deck_token") or "")
        return f"{self.obs_overlay_server.url}deck/{token}/"

    def _sync_local_server(self) -> None:
        """The local server runs while the overlay or the links are on."""
        if self._overlay_on() or self._deck_on():
            if not self.obs_overlay_server.running:
                try:
                    self.obs_overlay_server.start()
                except Exception as exc:
                    self._footer_message = f"GD Quiet's local server couldn't start: {exc}"
        elif self.obs_overlay_server.running:
            self.obs_overlay_server.stop()

    def set_deck_enabled(self, enabled: Any) -> dict[str, Any]:
        on = enabled is True
        with self.cfg_lock:
            self.cfg["deck_enabled"] = on
            if on and not self.cfg.get("deck_token"):
                self.cfg["deck_token"] = secrets.token_urlsafe(18)
        self._save_cfg()
        self._sync_local_server()
        log().info("Stream Deck links %s", "on" if on else "off")
        return self.get_state()

    def new_deck_token(self) -> dict[str, Any]:
        """"New links": a new key, so links given out before stop working."""
        with self.cfg_lock:
            self.cfg["deck_token"] = secrets.token_urlsafe(18)
        self._save_cfg()
        self._footer_message = "New links made: the old ones don't work any more. Update your Stream Deck buttons."
        return self.get_state()

    def copy_deck_link(self, path: Any) -> dict[str, Any]:
        base = self._deck_base_url()
        path = str(path or "") if isinstance(path, str) else ""
        if not base or not re.fullmatch(r"[a-z]+(?:/[A-Za-z0-9]+)?", path):
            return self.get_state()
        self._footer_message = "Link copied." if set_clipboard_text(base + path) else "Couldn't copy the link."
        return self.get_state()

    def _deck_state(self) -> dict[str, Any]:
        base = self._deck_base_url()
        return {
            "enabled": self._deck_on(),
            "url": base,
            "actions": [{"path": p, "label": label} for p, label in DECK_ACTIONS],
            "texts": [{"path": p, "label": label} for p, label in DECK_TEXTS],
        }

    # ---- answering a link (on the server's thread) ----

    def _deck_request(self, key: str, parts: list[str]) -> DeckAnswer:
        with self.cfg_lock:
            token = str(self.cfg.get("deck_token") or "")
            on = bool(self.cfg.get("deck_enabled", False))
        if not on or not token or not hmac.compare_digest(key.encode("utf-8", "replace"), token.encode("utf-8")):
            return self._deck_json(403, False, "That link doesn't work: turn on Stream Deck links on GD Quiet's OBS tab, "
                                               "or copy the link again (it changes after New links).")
        if self._closing:
            return self._deck_json(503, False, "GD Quiet is closing")
        action = parts[0].lower() if parts else "status"
        arg = parts[1] if len(parts) > 1 else ""
        if action == "text":
            return 200, (self._deck_text(arg.lower()) + "\n").encode("utf-8"), "text/plain; charset=utf-8"
        if action == "status":
            return 200, json.dumps(self._deck_status(), allow_nan=False).encode("utf-8"), "application/json; charset=utf-8"
        ok, message = self._deck_do(action, arg)
        if ok is None:
            return self._deck_json(404, False, f"Unknown link: {action}")
        log().info("Stream Deck link: %s", action)
        return self._deck_json(200 if ok else 409, ok, message)

    @staticmethod
    def _deck_json(status: int, ok: bool, message: str) -> DeckAnswer:
        return status, json.dumps({"ok": ok, "message": message}).encode("utf-8"), "application/json; charset=utf-8"

    def _current_mute_pct(self) -> float:
        """The mute % in use now: the playing level's own % when each level has its own
        (set_threshold then changes that level's), else the overall %. Stepping from the
        overall % jumped the level's own % to it. A rule's "mute at" comes before both."""
        if self._rule_threshold_override is not None:
            return float(self._rule_threshold_override)
        return self._set_mute_pct()

    def _set_mute_pct(self) -> float:
        """The one the player set (what set_threshold changes), whatever a rule says right now."""
        with self.cfg_lock:
            cfg = dict(self.cfg)
        if self._own_level_pct_only(cfg):
            own = self._active_level_pct(cfg)
            if own is not None:
                return float(own)
        return float(cfg.get("mute_at_percent", 50.0))

    def _deck_do(self, action: str, arg: str) -> tuple[bool | None, str]:
        """(worked, what happened); worked is None for an unknown action."""
        if action in ("pause", "resume", "toggle"):
            with self.cfg_lock:
                now_on = bool(self.cfg.get("watch_enabled", True))
            want = {"pause": False, "resume": True, "toggle": not now_on}[action]
            self.set_setting("watch_enabled", want)
            return True, "Watching resumed" if want else "Watching paused"
        if action == "mute":
            with self.cfg_lock:
                watching = bool(self.cfg.get("watch_enabled", True))
            if not watching:
                return False, "Watching is paused: resume it to mute"
            self._rule_audio_override = True   # like a rule's "Mute my apps (this attempt)"
            self._rule_audio_by = "Mute now (a Stream Deck link or the phone remote)"
            return True, "Muted for this attempt"
        if action == "unmute":
            self.force_restore_all()
            return True, "Unmuted and undeafened everything"
        if action == "threshold":
            current = self._current_mute_pct()
            if arg == "up":
                value = min(100.0, current + THRESHOLD_STEP)
            elif arg == "down":
                value = max(0.0, current - THRESHOLD_STEP)
            else:
                try:
                    value = float(arg)
                except ValueError:
                    return False, "Use threshold/up, threshold/down or threshold/<number>"
                if not 0.0 <= value <= 100.0:
                    return False, "The mute % goes from 0 to 100"
            self.set_threshold(value)
            return True, f"Mute at {show_pct(value)}%"
        if action == "clip":
            with self.cfg_lock:
                on = bool(self.cfg.get("obs_clip_enabled", False))
                rename = bool(self.cfg.get("obs_clip_rename", True))
            if not on:
                return False, "OBS clips are off (GD Quiet's OBS tab)"
            name = f"{self._level_display_name() or 'Geometry Dash'} clip"
            if self.obs_clipper.save_clip(name, delay_s=0.5, rename_to=name if rename else None):
                return True, "Saving a clip"
            return False, "Clips are still being saved: try again in a moment"
        if action == "rule":
            with self.cfg_lock:
                rule = next((r for r in self.cfg.get("rules") or [] if isinstance(r, dict) and r.get("id") == arg), None)
            if rule is None:
                return False, "No rule with that link (it may have been deleted)"
            if not self._rule_fire(rule, self._rule_values(), by_hand=True):
                return False, f"{rule.get('name')}: its conditions weren't true (nothing to do)"
            return True, f"Ran {rule.get('name')}"
        return None, ""

    # ---- answers for chat and scripts ----

    def _deck_level(self) -> tuple[str, str, dict[str, Any] | None]:
        key = self._active_level_key
        name, level_id = split_level_id(self._active_level_name) if self._active_level_name else ("", None)
        with self.cfg_lock:
            profile = (self.cfg.get("level_profiles") or {}).get(key) if key else None
            profile = dict(profile) if isinstance(profile, dict) else None
        return key, name or str((profile or {}).get("name") or ""), profile

    def _deck_text(self, what: str) -> str:
        key, name, profile = self._deck_level()
        values = self._rule_values()
        if what == "percent":
            pct = values.get("percent")
            return f"{show_pct(float(pct))}%" if isinstance(pct, (int, float)) else "Not playing right now"
        if what == "session":
            minutes = int(values.get("session.minutes") or 0)
            hours = f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"
            return _line(f"This session: {values.get('session.attempts') or 0} attempts, "
                         f"{values.get('session.deaths') or 0} deaths, {hours}")
        if not name:
            return "Not in a level right now"
        if what == "level":
            level_id = values.get("level.id")
            difficulty = values.get("level.difficulty_name")
            extra = ", ".join(x for x in (f"ID {level_id}" if level_id else "", str(difficulty or "")) if x)
            return _line(f"Playing {name}" + (f" ({extra})" if extra else ""))
        if what == "best":
            best = values.get("level.best")
            return _line(f"Best on {name}: {show_pct(float(best))}%" if isinstance(best, (int, float)) and best > 0
                         else f"No best on {name} yet")
        if what == "attempts":
            attempts = values.get("level.attempts")
            return _line(f"{name}: {int(attempts):,} attempts" if isinstance(attempts, int) and attempts > 0
                         else f"No attempts counted on {name} yet")
        if what == "runs":
            return _line(self.run_stats.text(key, name))
        return "Unknown text link. Try text/level, text/best, text/attempts, text/runs, text/session or text/percent"

    def _deck_status(self) -> dict[str, Any]:
        values = self._rule_values()
        keep = ("percent", "in_level", "level.name", "level.id", "level.difficulty_name", "level.best", "level.attempts",
                "level.mute_at", "level.runs_to_end", "watching", "muted", "deafened", "heart.bpm", "fps",
                "session.attempts", "session.deaths", "session.minutes")
        out = {k: values.get(k) for k in keep}
        for k, v in out.items():   # JSON: no NaN or infinity
            if isinstance(v, float) and not math.isfinite(v):
                out[k] = None
        out["time"] = int(time.time())
        return out
