"""Discord Rich Presence (Settings > Discord & levels > Show what I'm playing on Discord,
off until turned on): what Discord shows, and when. See presence.py.

While Geometry Dash is open: the level you're in (its name, your best and attempts, as
Settings > Best % and attempts says, and how long you've been in it) or "In the menus".
With Geometry Dash closed, or the setting off, nothing is shown. At most one change every
MIN_UPDATE_S (Discord's own limit); Discord not open is tried again quietly.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import threading
import time
from typing import Any

import presence
from app_helpers import AppPart
from diagnostics import log
from discord_rpc import RpcError
from screen_reader import split_level_id

PRESENCE_TICK_S = 3.0
PRESENCE_RETRY_S = 30.0
PRESENCE_RESEND_S = 60.0   # sent again this often: Discord forgets it when it restarts


class PresenceMixin(AppPart):
    _presence: presence.Presence | None = None
    _presence_shown: Any = None          # what Discord shows now (None: nothing)
    _presence_sent_at = 0.0
    _presence_failed_at = 0.0
    _presence_status = ""
    _presence_level = ("", 0)            # (level key, when you entered it: unix seconds)
    _presence_lock = threading.Lock()

    def _presence_available(self) -> bool:
        return bool(presence.DISCORD_PRESENCE_APP_ID)

    def _presence_wanted(self) -> dict[str, Any] | None:
        """What Discord should show right now (None: nothing)."""
        with self.cfg_lock:
            on = bool(self.cfg.get("discord_presence", False))
            profile = (self.cfg.get("level_profiles") or {}).get(self._active_level_key)
            use_game = bool(self.cfg.get("memory_read_stats", True))
        if not on or not self._presence_available() or self._game_open() is False:
            return None
        key = self._active_level_key
        if not key or not self._in_level_now():
            self._presence_level = ("", 0)   # (coming back to a level starts its timer again)
            return presence.menu_activity()
        if self._presence_level[0] != key:
            self._presence_level = (key, int(time.time()))
        name = self._level_display_name() or split_level_id(self._active_level_name)[0]
        best = attempts = None
        if isinstance(profile, dict):
            stats = self._level_stats_for_display(profile, use_game)
            best, attempts = stats["best"], stats["attempts"]
        return presence.level_activity(name, best, attempts, self._presence_level[1])

    def _presence_tick(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        wanted = self._presence_wanted()
        with self._presence_lock:
            if wanted == self._presence_shown and (wanted is None or now - self._presence_sent_at < PRESENCE_RESEND_S):
                return
            if wanted is not None and now - self._presence_sent_at < presence.MIN_UPDATE_S:
                return   # (Discord's limit: the next tick sends it)
            if self._presence_failed_at and now - self._presence_failed_at < PRESENCE_RETRY_S:
                return
            if self._presence is None:
                self._presence = presence.Presence(presence.DISCORD_PRESENCE_APP_ID)
            try:
                if wanted is None:
                    self._presence.close()   # (Discord clears it when GD Quiet lets go)
                else:
                    self._presence.set(wanted)
                self._presence_shown = wanted
                self._presence_sent_at = now
                self._presence_failed_at = 0.0
                self._presence_status = "" if wanted is None else "Showing on Discord."
            except (RpcError, OSError) as exc:
                self._presence_failed_at = now
                self._presence_shown = None
                self._presence_status = str(exc)
                log().debug("Rich Presence: %s", exc)

    def _presence_loop(self) -> None:
        while not self._closing:
            try:
                self._presence_tick()
            except Exception as exc:   # never let it stop
                log().debug("Rich Presence: %s", exc)
            time.sleep(PRESENCE_TICK_S)
        self._presence_stop()

    def _presence_stop(self) -> None:
        with self._presence_lock:
            if self._presence is not None:
                self._presence.close()
            self._presence_shown = None

    def _presence_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        return {
            "available": self._presence_available(),
            "enabled": bool(cfg.get("discord_presence", False)),
            "status": self._presence_status if cfg.get("discord_presence", False) else "",
        }
