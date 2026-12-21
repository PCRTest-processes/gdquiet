"""Settings > Troubleshooting > Why it muted: the last mutes and unmutes, each with the
reason, the % it read (and where from: the screen or game memory), the level and the apps.

Kept in memory only (this run of GD Quiet), and each one also goes in the log file, so
"Copy diagnostic info" and bug reports carry the real reason.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any

from app_helpers import AppPart
from diagnostics import log

MUTE_LOG_SIZE = 50


def percent_source(raw_text: str) -> str:
    """Where a reading's % came from, by its text (game memory's start "memory:")."""
    return "game memory" if str(raw_text or "").startswith("memory:") else "the screen"


class MuteLogMixin(AppPart):
    _mute_log: deque[dict[str, Any]] | None = None
    _mute_log_lock = threading.Lock()
    _rule_audio_by = "A rule"   # who set the rule-style mute or unmute for this attempt

    def _note_mute(self, muted: bool, why: str, percent: float | None = None, source: str = "",
                   log_it: bool = True) -> None:
        """One mute or unmute, kept for Why it muted (and written to the log)."""
        with self.cfg_lock:
            duck = str(self.cfg.get("audio_mode", "mute")) == "duck"
            apps = sorted(str(a) for a in (self.cfg.get("selected_apps") or []))
        what = ("Ducked" if duck else "Muted") if muted else "Unmuted"
        entry = {
            "at": time.time(),
            "muted": bool(muted),
            "what": what,
            "why": why or ("Muted" if muted else "Unmuted"),
            "percent": percent,
            "source": source if percent is not None else "",
            "level": self._active_level_name or "",
            "apps": apps,
        }
        with self._mute_log_lock:
            if self._mute_log is None:
                self._mute_log = deque(maxlen=MUTE_LOG_SIZE)
            self._mute_log.append(entry)
        if not log_it:   # (the watch loop writes its own line, with the reason)
            return
        log().info(
            "%s: %s%s%s", what, entry["why"],
            f" (read {percent:g}% from {entry['source']})" if percent is not None else "",
            f", level {entry['level']}" if entry["level"] else "",
        )

    def get_mute_log(self) -> dict[str, Any]:
        """The newest first."""
        with self._mute_log_lock:
            entries = list(self._mute_log or [])
        return {"entries": entries[::-1]}

    def _mute_log_text(self) -> list[str]:
        """For Copy diagnostic info: one line each, the newest last."""
        with self._mute_log_lock:
            entries = list(self._mute_log or [])
        out = []
        for e in entries:
            pct = f" at {e['percent']:g}% ({e['source']})" if e.get("percent") is not None else ""
            out.append(f"  {time.strftime('%H:%M:%S', time.localtime(e['at']))} {e['what']}{pct}: {e['why']}"
                       + (f" [{e['level']}]" if e.get("level") else ""))
        return out or ["  (no mutes or unmutes yet)"]
