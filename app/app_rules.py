"""Rules: running the player's "when / if / do" rules (the Rules tab).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature. The
rule format, the text form and conditions are in rules.py.

Events come from what GD Quiet already follows (runs, deaths, bests, levels,
muting, watching) and from a small loop for the rest (heart rate, FPS, the game
opening). A matching rule's actions run on their own thread, so a "wait" never
holds anything up. Actions only use what GD Quiet already does: nothing is ever
sent to Geometry Dash. Two actions reach outside this PC's apps, and only when
the player sets them up: a Discord webhook post (to the channel whose webhook
link they saved here) and OBS requests (OBS on this PC).
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from typing import Any

import memory_reader

import addons
import rules as R
from app_helpers import AppPart
from diagnostics import log
from memory_reader import DIFFICULTY_NAMES
from app_categories import level_category
from obs_clips import CLIP_DELAY_S
from screen_reader import split_level_id
from updater import APP_VERSION
from window_audio import play_chime

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
# A Discord channel's webhook link (Discord: channel settings > Integrations > Webhooks).
WEBHOOK_RE = re.compile(r"https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/webhooks/\d{5,25}/[A-Za-z0-9_-]{20,120}")


class RulesMixin(AppPart):
    """The Rules tab and its engine. Part of GDQuietWebApp (web_ui.py)."""

    RULES_TICK_S = 0.5
    RULE_GAP_S = 1.0              # a rule a rule can cause (muted, watching...) fires at most once a second
    LOOP_TRIGGERS = ("muted", "unmuted", "watching_on", "watching_off")
    RULES_BURST = 20              # ...and all rules together at most this many times
    RULES_BURST_S = 10.0          # ...in this many seconds (two rules can't ping-pong forever)
    FPS_BELOW_FOR_S = 2.0         # FPS under the number this long counts (one slow frame doesn't)
    FPS_REARM_S = 10.0
    GAME_CHECK_S = 2.0
    GAME_IDLE_CHECK_S = 5.0
    POST_GAP_S = 3.0              # Discord posts: at most one every this many seconds
    POST_TIMEOUT_S = 8.0

    def _rules_init(self) -> None:
        """Called once from GDQuietWebApp.__init__ (before the watcher starts)."""
        self._rules_lock = threading.Lock()
        self._rule_audio_override: bool | None = None       # mute / unmute (this attempt)
        self._rule_threshold_override: float | None = None  # mute at (this attempt)
        self._rule_attempt = 0        # goes up each attempt: a "this attempt" action after a wait checks it
        self._rule_paused_apps: set[str] = set()
        self._rule_last_fired: dict[str, float] = {}
        self._rule_reached: set[tuple[str, float]] = set()  # (rule, attempt) a % rule already fired for
        self._rule_burst: deque[float] = deque()
        self._rule_log: deque[dict[str, Any]] = deque(maxlen=40)
        self._rule_session = {"deaths": 0, "attempts": 0}
        self._rule_edges: dict[str, Any] = {"heart_above": {}, "fps_low_since": None, "fps_fired_at": {},
                                            "game": None, "game_checked": 0.0, "watching": None}
        self._rule_stop = threading.Event()
        self._rule_heart_cache: tuple[float, str, dict[str, Any]] = (0.0, "", {})
        # Deaths since the last new best, per level (runs from the start): "I die N times without a new best".
        self._rule_streak: dict[str, int] = {}
        self._rule_opened_at = time.monotonic()
        self._rule_post_at = -1e9
        self._rule_post_lock = threading.Lock()
        self._rule_edges.update({"heart_below": {}, "ping_above": {}, "ping_seen": None, "attempts": None, "every": {}})

    # ---- saved rules ----

    def _rules(self) -> list[dict[str, Any]]:
        with self.cfg_lock:
            if not self.cfg.get("rules_enabled", True):
                return []
            return [r for r in (self.cfg.get("rules") or []) if isinstance(r, dict) and r.get("enabled", True)]

    def _rules_using(self, *events: str) -> list[dict[str, Any]]:
        return [r for r in self._rules() if (r.get("when") or {}).get("event") in events]

    # ---- what rules can read ----

    def _rule_values(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.cfg_lock:
            cfg = {k: self.cfg.get(k) for k in ("watch_enabled", "memory_reading_accepted", "memory_read_percent")}
            cfg["memory_read_stats"] = self.cfg.get("memory_read_stats", True)
            key = self._active_level_key
            profile = (self.cfg.get("level_profiles") or {}).get(key) if key else None
            profile = dict(profile) if isinstance(profile, dict) else None
        with self.reading_lock:
            reading = self._latest_reading
        pct = reading.percent if reading is not None else None
        # Reading memory now, not just switched on: it falls back to the screen when it can't.
        status = getattr(getattr(self, "watcher", None), "memory_status", None)
        memory_on = bool(cfg["memory_reading_accepted"] and cfg["memory_read_percent"]
                         and isinstance(status, tuple) and status[0] in ("ok", "menu"))
        name, level_id = split_level_id(self._active_level_name) if self._active_level_name else ("", None)
        difficulty = (profile or {}).get("difficulty") or self._active_level_difficulty or ""
        coins = self.coins_of((profile or {}).get("level_id") or level_id)
        best = attempts = stars = None
        if profile is not None:
            # As Settings > Best % and attempts says (the same as the Levels tab).
            # Geometry Dash's best wins when it's been read (GD Quiet's count can be wrong:
            # it took the higher of the two, so a practice run counted as 100% won).
            use_game = bool(cfg.get("memory_read_stats", True))
            gd_best = profile.get("gd_best") if use_game else None
            own = profile.get("best_percent")
            best = gd_best if isinstance(gd_best, (int, float)) else (own if isinstance(own, (int, float)) else None)
            gd_att = profile.get("gd_attempts") if use_game else None
            attempts = int(gd_att) if isinstance(gd_att, (int, float)) and gd_att > 0 else int(profile.get("attempts") or 0)
            stars = profile.get("stars") if isinstance(profile.get("stars"), (int, float)) else None
        try:
            account = self.auth.to_state()
        except Exception:
            account = {}
        user_raw = account.get("user")
        user: dict[str, Any] = user_raw if isinstance(user_raw, dict) else {}
        try:
            bpm = self.heart.live_bpm
        except Exception:
            bpm = None
        try:
            fps = self.perf.stats.current_fps
        except Exception:
            fps = None
        runs = self.runs
        started = getattr(runs, "_started", False)
        now = time.localtime()
        values: dict[str, Any] = {
            "percent": pct,
            "percent_source": "memory" if memory_on and pct is not None else ("screen" if pct is not None else ""),
            "in_level": bool(getattr(self, "_clip_in_level", False)),
            "level.name": name or "",
            "level.id": str((profile or {}).get("level_id") or level_id or ""),
            "level.difficulty": str(difficulty or ""),
            "level.difficulty_name": DIFFICULTY_NAMES.get(str(difficulty), "") if difficulty else "",
            "level.stars": stars,
            "level.coins": coins[0] if coins else None,
            "level.coins_total": coins[1] if coins else None,
            "level.best": best,
            "level.attempts": attempts,
            "level.saved": profile is not None,
            "level.on": bool(profile is not None and profile.get("enabled")),
            "level.mute_at": (profile or {}).get("mute_at_percent") if profile is not None else None,
            "level.favorite": bool(profile is not None and profile.get("favorite")),
            "level.category": level_category(profile),
            "run.start": runs.start if started else None,
            "run.from_start": bool(started and runs.full_run),
            "run.peak": runs.peak if started else None,
            "event.percent": None,
            "heart.bpm": bpm,
            "fps": round(fps, 1) if isinstance(fps, (int, float)) else None,
            "account.signed_in": account.get("status") == "signed_in",
            "account.name": str(user.get("display_name") or "") if account.get("status") == "signed_in" else "",
            "watching": bool(cfg["watch_enabled"] if cfg["watch_enabled"] is not None else True),
            "muted": bool(self.current_want_mute),
            "deafened": bool(self.discord_ctrl.deafened_by_us),
            "memory.on": memory_on,
            "session.deaths": self._rule_session["deaths"],
            "session.attempts": self._rule_session["attempts"],
            "session.minutes": int((time.monotonic() - self._rule_opened_at) // 60),
            "level.deaths_since_best": self._rule_streak.get(key, 0) if key else None,
            "level.runs_to_end": self._runs_to_end(key),
            "time.hour": now.tm_hour,
            "time.minute": now.tm_min,
            "time.weekday": WEEKDAYS[now.tm_wday],
            **self._rule_status_values(key),
            **self._startpos_rule_values(key, bool(started)),
        }
        values.update(extra or {})
        return values

    def _runs_to_end(self, key: str) -> int | None:
        if not key:
            return None
        try:
            return self.run_stats.completions(key)
        except Exception:
            return None

    HEART_STATS_CACHE_S = 5.0

    def _rule_status_values(self, key: str) -> dict[str, Any]:
        """Ping, heart rate details and connection status. Never raises."""
        out: dict[str, Any] = {}

        def safe(name: str, get: Any) -> None:
            try:
                out[name] = get()
            except Exception:
                out[name] = None

        def ping() -> Any:
            # Only while ping measuring is on, and only a recent one (it's measured every 30 s).
            with self.cfg_lock:
                if not self.cfg.get("perf_ping_enabled", False):
                    return None
            pings = list(self.perf.pings)
            return pings[-1][1] if pings and time.time() - pings[-1][0] <= 90.0 else None

        with self.cfg_lock:
            heart_on = bool(self.cfg.get("heart_rate_accepted") and self.cfg.get("heart_rate_enabled"))
            source = str(self.cfg.get("heart_source") or "bluetooth")
            last_sync = self.cfg.get("tracker_last_sync")
        safe("ping", ping)
        safe("heart.status", lambda: str(self.heart.status or "off"))
        out["heart.source"] = source if heart_on else ""
        # The averages read the heart-rate database: at most every few seconds.
        now = time.monotonic()
        stamp, cached_key, stats = self._rule_heart_cache
        if now - stamp >= self.HEART_STATS_CACHE_S or cached_key != key:
            stats = {}
            try:
                session = self.heart_store.session(self.heart.started_at) if heart_on else {}
                stats["heart.avg"] = session.get("avg")
                stats["heart.max"] = session.get("max")
                level = next((lv for lv in self.heart_store.levels() if lv["key"] == key), None) if key else None
                stats["heart.level_avg"] = (level or {}).get("avg_bpm")
                stats["heart.level_max"] = (level or {}).get("max_bpm")
                stats["heart.level_death"] = (level or {}).get("death_bpm")
            except Exception:
                pass
            self._rule_heart_cache = (now, key, stats)
        for name in ("heart.avg", "heart.max", "heart.level_avg", "heart.level_max", "heart.level_death"):
            out[name] = stats.get(name)
        out["game.open"] = self._rule_edges.get("game")
        safe("sync.status", lambda: str(self.level_sync.to_state().get("status") or ""))
        # (The Tracker add-on's: no while the add-on isn't in use, even if its sign-in is still here.)
        safe("tracker.connected", lambda: self._addon_parts.get("tracker") is not None and bool(self._secret("google_refresh_enc")))
        out["tracker.minutes_since_sync"] = (
            round((time.time() - float(last_sync)) / 60.0, 1)
            if isinstance(last_sync, (int, float)) and not isinstance(last_sync, bool) and last_sync > 0 else None
        )
        safe("obs.connected", lambda: self.obs_clipper.checks.get("connected"))
        safe("obs.recording", lambda: bool(self.obs_clipper._own_recording))
        safe("pulsoid.connected", lambda: bool(self._pulsoid_token()))
        safe("update.available", lambda: bool(self._pending_update is not None and self._pending_update.update_available))
        safe("addons.updates_waiting", self._addon_updates_waiting)
        safe("addons.installed", lambda: len(self._installed_addons()))
        out["app.version"] = APP_VERSION
        return out

    # ---- events ----

    def _rules_clear_attempt(self) -> None:
        """A new attempt (or out of the level): "this attempt" actions are over."""
        self._rule_audio_override = None
        self._rule_threshold_override = None
        self._rule_attempt += 1

    def _rules_event(self, event: str, **params: Any) -> None:
        """Something happened: run the rules it starts. Never raises (it's called from
        the reading thread)."""
        if event == "manual":
            return   # "Only by hand" rules run from Run now or a Stream Deck link, never from an event
        self._addons_event(event, params)   # (add-ons get every event too: app_addons.py)
        try:
            matching = self._rules_using(event)
            if not matching:
                return
            values = self._rule_values({"event.percent": params.get("percent")})
            for rule in matching:
                value = (rule.get("when") or {}).get("value")
                # Triggers with a number (heart rate, FPS, ping, counts): only the rules for the number crossed.
                if params.get("match") is not None and value is not None and params["match"] != value:
                    continue
                self._rule_fire(rule, values)
        except Exception as exc:
            log().warning("Rules: %s failed: %s", event, exc)

    def _rule_fire(self, rule: dict[str, Any], values: dict[str, Any], by_hand: bool = False) -> bool:
        now = time.monotonic()
        with self._rules_lock:
            last = self._rule_last_fired.get(rule["id"], -1e9)
            # Only for triggers an action can cause: a quick death and retry must still
            # run "I die" and "An attempt starts" rules every time.
            loops = (rule.get("when") or {}).get("event") in self.LOOP_TRIGGERS
            if not by_hand and loops and now - last < self.RULE_GAP_S:
                return False
            while self._rule_burst and now - self._rule_burst[0] > self.RULES_BURST_S:
                self._rule_burst.popleft()
            if len(self._rule_burst) >= self.RULES_BURST:
                self._rule_note(rule, "Skipped: too many rules ran at once (a rule may be starting another).")
                return False
            self._rule_burst.append(now)
            self._rule_last_fired[rule["id"]] = now
        branch = "do" if R.conditions_true(rule, values) else "else"
        actions = list(rule.get(branch) or [])
        if not actions:
            return False
        threading.Thread(target=self._rule_run, args=(rule, actions, values, branch, self._rule_attempt), daemon=True,
                         name="GDQuiet-Rule").start()
        return True

    def _rule_note(self, rule: dict[str, Any], text: str) -> None:
        self._rule_log.appendleft({"at": time.time(), "rule": str(rule.get("name") or ""), "text": text[:200]})

    def _rule_run(self, rule: dict[str, Any], actions: list[dict[str, Any]], values: dict[str, Any], branch: str,
                  attempt: int = 0) -> None:
        done: list[str] = []
        for action in actions:
            if self._closing or self._rule_stop.is_set():
                return
            if action.get("do") in ("mute", "unmute", "mute_at") and attempt != self._rule_attempt:
                # After a wait the attempt it was for is over: don't carry it into the next one.
                done.append(f"{action.get('do')} skipped (that attempt was over)")
                continue
            try:
                result = self._rule_action(action, values)
            except Exception as exc:
                result = f"{action.get('do')} failed: {exc}"
            if result:
                done.append(result)
        what = "; ".join(done) or "done"
        self._rule_note(rule, ("Otherwise: " if branch == "else" else "") + what)
        # Only the kinds of action in the log: an alert's filled-in text can hold the
        # Discord name ({account.name}), and the log goes into sent reports.
        log().info("Rule ran (%s): %s", branch, ", ".join(str(a.get("do")) for a in actions))

    # ---- actions ----

    def _rules_unknown_actions(self) -> list[str]:
        with self.cfg_lock:
            saved = list(self.cfg.get("rules") or [])
        found: list[str] = []
        for rule in saved:
            for part in ("do", "else"):
                for a in (rule.get(part) or []) if isinstance(rule, dict) else []:
                    kind = a.get("do") if isinstance(a, dict) else None
                    if isinstance(kind, str) and kind not in R.ACTIONS and kind not in found:
                        found.append(kind)
        return found

    def _rule_action(self, action: dict[str, Any], values: dict[str, Any]) -> str:
        kind = action.get("do")
        if kind == "mute":
            self._rule_audio_override = True
            self._rule_audio_by = "A rule muted"
            return "muted"
        if kind == "unmute":
            self._rule_audio_override = False
            self._rule_audio_by = "A rule unmuted"
            return "unmuted"
        if kind == "mute_at":
            self._rule_threshold_override = float(action.get("value") or 0.0)
            return f"muting at {R.show_value(self._rule_threshold_override)}%"
        if kind in ("deafen", "undeafen"):
            with self.cfg_lock:
                hk = self.cfg.get("deafen_hotkey")
            # (The Discord app, when it's set up, needs no hotkey: set_deafened uses it.)
            if not isinstance(hk, dict) and self._discord_app_for_deafen() is None:
                return "no Discord hotkey set (Discord deafen tab)"
            self.discord_ctrl.set_deafened(kind == "deafen", hk if isinstance(hk, dict) else None, True)
            return "deafened" if kind == "deafen" else "undeafened"
        if kind == "pause_music":
            app = str(action.get("app") or "")
            if app:
                apps = [app]
            else:
                with self.cfg_lock:
                    # Your apps set to Pause (Audio mixer), or your apps to mute if none are.
                    apps = sorted({str(a).lower() for a in self.cfg.get("pause_apps") or []}
                                  or {str(a).lower() for a in self.cfg.get("selected_apps") or []})
            before = set(self.media.paused_apps)
            paused = self.media.pause(apps) if apps else []
            # Only what this paused: music GD Quiet's own muting paused stays its to resume.
            new = (set(paused) - before) & set(apps)
            self._rule_paused_apps |= new
            return f"paused {', '.join(sorted(new))}" if new else "nothing was playing"
        if kind == "play_music":
            apps, self._rule_paused_apps = sorted(self._rule_paused_apps), set()
            resumed = self.media.resume(apps) if apps else []
            return f"played {', '.join(resumed)}" if resumed else "nothing to play"
        if kind == "clip":
            with self.cfg_lock:
                on = bool(self.cfg.get("obs_clip_enabled", False))
            if not on:
                return "OBS clips are off (OBS tab)"
            name = R.fill_in(str(action.get("text") or ""), values).strip() or f"{values.get('level.name') or 'Geometry Dash'} rule clip"
            started = self.runs.started_at if getattr(self.runs, "_started", False) else None
            queued = self.obs_clipper.save_clip(name, delay_s=CLIP_DELAY_S, rename_to=name, run_started_at=started or None)
            return "clip saving" if queued else "clip skipped (OBS busy)"
        if kind == "alert":
            text = R.fill_in(str(action.get("text") or ""), values)
            self.tell_player("{0}", text, quick=True)
            self._footer_message = text
            return f"alert: {text}"
        if kind == "sound":
            kind = str(action.get("sound") or "best")
            play_chime(kind, self._custom_sound(kind))
            return "sound"
        if kind in R.LEVEL_ACTIONS:
            return self._rule_level_action(action, values)
        added = self._addon_rule_action(kind, action, values)   # (add-ons' own actions)
        if added is not None:
            return added
        if kind == "watching":
            self.set_setting("watch_enabled", bool(action.get("on")))
            return "watching on" if action.get("on") else "watching off"
        if kind == "app_volume":
            self.set_app_mute_volume(str(action.get("app") or ""), action.get("value"), "")
            return f"{action.get('app')} at {R.show_value(action.get('value'))}%"
        if kind == "sync_levels":
            self.sync_levels_now()
            return "levels syncing"
        if kind == "check_addons":
            return self._addons_check_now()
        if kind == "wait":
            self._rule_stop.wait(max(0.0, min(R.MAX_WAIT_S, float(action.get("value") or 0.0))))
            return ""
        if kind == "obs_scene":
            return self.obs_clipper.command("scene", R.fill_in(str(action.get("scene") or ""), values))
        if kind == "obs_source":
            return self.obs_clipper.command("source", R.fill_in(str(action.get("source") or ""), values), bool(action.get("on")))
        if kind == "discord_post":
            return self._post_discord(R.fill_in(str(action.get("text") or ""), values))
        if kind not in R.ACTIONS:
            return f"{kind}: skipped (it needs an add-on that isn't installed)"
        return ""

    # ---- Discord webhook ----

    def _rule_level_action(self, action: dict[str, Any], values: dict[str, Any]) -> str:
        """Change the level being played, the same way the Levels tab does."""
        kind = action["do"]
        key = self._active_level_key
        with self.cfg_lock:
            saved = bool(key) and isinstance((self.cfg.get("level_profiles") or {}).get(key), dict)
        if not saved:
            return "skipped: no saved level is open"
        name = self._level_name(key)
        if kind == "level_category":
            category = R.fill_in(str(action.get("category") or ""), values).strip()
            self.set_level_category(key, category)
            return f"{name}: moved to {category}" if category else f"{name}: taken out of its category"
        if kind == "level_on":
            on = bool(action.get("on"))
            self.set_level_enabled(key, on)
            return f"{name}: switched {'on' if on else 'off'}"
        if kind == "level_mute_at":
            value = float(action.get("value") or 0.0)
            self.set_level_threshold(key, value)
            return f"{name}: mutes at {R.show_value(value)}%"
        if kind == "level_favorite":
            on = bool(action.get("on"))
            self.set_level_favorite(key, on)
            return f"{name}: {'a favorite' if on else 'not a favorite'}"
        if kind == "startpos_done":
            number = values.get("run.startpos")
            if not isinstance(number, int) or isinstance(number, bool) or number < 1:
                return "skipped: this attempt didn't start from a start position"
            self.set_startpos_done(key, number - 1, True)
            return f"{name}: start position #{number} checked off"
        return "skipped"

    def _post_discord(self, text: str) -> str:
        url = self._secret("rules_webhook_enc")
        if not url:
            return "no Discord webhook set (Rules tab)"
        text = text.strip()
        if not text:
            return "nothing to post"
        with self._rule_post_lock:
            now = time.monotonic()
            if now - self._rule_post_at < self.POST_GAP_S:
                return "Discord post skipped (one every few seconds)"
            self._rule_post_at = now
        # No pings: a rule can't @everyone or @someone, whatever its text says.
        body = json.dumps({"content": text[:1900], "username": "GD Quiet", "allowed_mentions": {"parse": []}}).encode("utf-8")
        request = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": "application/json", "User-Agent": "GDQuiet (rules)"})
        try:
            with urllib.request.urlopen(request, timeout=self.POST_TIMEOUT_S) as response:
                response.read(1024)
            return "posted in Discord"
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 404):
                return "Discord post failed: the webhook link doesn't work any more (deleted?)"
            if exc.code == 429:
                return "Discord post skipped: Discord asked to slow down"
            return f"Discord post failed (HTTP {exc.code})"
        except Exception:
            return "Discord post failed: couldn't reach Discord"

    def set_rules_webhook(self, url: Any) -> dict[str, Any]:
        """The Discord webhook link rules post to (kept encrypted on this PC). Empty removes it."""
        text = str(url or "").strip() if isinstance(url, str) else ""
        if text and not WEBHOOK_RE.fullmatch(text):
            return {**self.get_rules(), "error": "That isn't a Discord webhook link. In Discord: channel settings > "
                                                 "Integrations > Webhooks > Copy Webhook URL."}
        try:
            self._set_secret("rules_webhook_enc", text)
        except Exception:
            return {**self.get_rules(), "error": "Couldn't save the webhook link."}
        log().info("Rules: Discord webhook %s", "saved" if text else "removed")
        return self.get_rules()

    def test_rules_webhook(self) -> dict[str, Any]:
        """The webhook's "Send a test" button: one plain message to that channel."""
        result = self._post_discord("GD Quiet is connected: rules can post here.")
        return {**self.get_rules(), "webhook_result": result}

    # ---- trying a rule without doing anything ----

    def test_rule(self, rule: Any) -> dict[str, Any]:
        """The editor's "Try it": which part would run right now and what it would do,
        without doing any of it (nothing is muted, posted, clipped or switched)."""
        try:
            clean = R.clean_rule(rule)
        except R.RuleError as exc:
            return {"error": str(exc)}
        when = clean["when"]
        extra: dict[str, Any] = {}
        if when["event"] in ("died", "new_best", "percent_reaches", "level_complete"):
            # What the event would bring: the % it happened at.
            runs = self.runs
            pct = 100.0 if when["event"] == "level_complete" else (
                when.get("value") if when["event"] == "percent_reaches" else (runs.peak if getattr(runs, "_started", False) else None))
            extra["event.percent"] = pct
        values = self._rule_values(extra)
        conditions = [{
            "text": f"{c['var']} {R.OPS[c['op']]}" + ("" if c["op"] in ("isset", "isempty") else f" {R.show_value(c.get('value'))}"),
            "now": R.show_value(values.get(c["var"])),
            "true": R.condition_true(c, values),
        } for c in clean["if"]]
        branch = "do" if R.conditions_true(clean, values) else "else"
        steps = [self._describe_action(a, values) for a in clean[branch]]
        return {"branch": branch, "conditions": conditions, "steps": steps}

    def _describe_action(self, action: dict[str, Any], values: dict[str, Any]) -> str:
        kind = action["do"]
        if kind not in R.ACTIONS:
            return f"{kind} (needs an add-on)"
        label = R.ACTIONS[kind][0]
        bits = []
        for param, ptype, _label in R.ACTIONS[kind][1]:
            value = action.get(param)
            if ptype == "on/off":
                bits.append("on" if value else "off")
            elif ptype == "number":
                bits.append(R.show_value(value) + ("s" if kind == "wait" else "%"))
            elif param in ("text", "scene", "source", "category"):
                bits.append(f'"{R.fill_in(str(value or ""), values)}"')
            elif value:
                bits.append(str(value))
        return label + (": " + ", ".join(bits) if bits else "")

    # ---- the loop for heart rate, FPS, the game and watching ----

    def _rules_loop(self) -> None:
        while not self._closing and not self._rule_stop.wait(self.RULES_TICK_S):
            try:
                self._rules_tick(time.monotonic())
            except Exception as exc:
                log().warning("Rules: %s", exc)

    def _rules_tick(self, now: float) -> None:
        edges = self._rule_edges
        with self.cfg_lock:
            watching = bool(self.cfg.get("watch_enabled", True))
        if edges["watching"] is not None and watching != edges["watching"]:
            self._rules_event("watching_on" if watching else "watching_off")
        edges["watching"] = watching

        heart_rules = self._rules_using("heart_above")
        if heart_rules:
            try:
                bpm = self.heart.live_bpm
            except Exception:
                bpm = None
            for value in {float((r.get("when") or {}).get("value") or 0) for r in heart_rules}:
                above = isinstance(bpm, (int, float)) and bpm > value
                if above and not edges["heart_above"].get(value):
                    self._rules_event("heart_above", match=value)
                edges["heart_above"][value] = above

        below_rules = self._rules_using("heart_below")
        if below_rules:
            try:
                bpm = self.heart.live_bpm
            except Exception:
                bpm = None
            for value in {float((r.get("when") or {}).get("value") or 0) for r in below_rules}:
                if not isinstance(bpm, (int, float)):
                    edges["heart_below"][value] = None   # no reading: coming back low isn't "dropping"
                    continue
                below = bpm < value
                if below and edges["heart_below"].get(value) is False:
                    self._rules_event("heart_below", match=value)
                edges["heart_below"][value] = below

        self._rules_tick_ping()
        self._rules_tick_attempts()
        self._rules_tick_every(now)

        fps_rules = self._rules_using("fps_below")
        if fps_rules:
            try:
                fps = self.perf.stats.current_fps
            except Exception:
                fps = None
            in_level = bool(getattr(self, "_clip_in_level", False))
            for value in {float((r.get("when") or {}).get("value") or 0) for r in fps_rules}:
                low = in_level and isinstance(fps, (int, float)) and fps < value
                since = edges.setdefault("fps_since", {})
                if not low:
                    since.pop(value, None)
                    continue
                since.setdefault(value, now)
                fired = edges["fps_fired_at"].get(value, -1e9)
                if now - since[value] >= self.FPS_BELOW_FOR_S and now - fired >= self.FPS_REARM_S:
                    edges["fps_fired_at"][value] = now
                    self._rules_event("fps_below", match=value)

        # Checked always (the game.open variable), more often when a rule waits for it.
        game_rules = bool(self._rules_using("game_opens", "game_closes"))
        if now - edges["game_checked"] >= (self.GAME_CHECK_S if game_rules else self.GAME_IDLE_CHECK_S):
            edges["game_checked"] = now
            with self.cfg_lock:
                target = str(self.cfg.get("target_process") or "geometrydash.exe").lower()
            try:
                pid = memory_reader.find_game_pid(target, strict=True)
                running = pid is not None
            except Exception:
                running = edges["game"]
            else:
                self._play_look(pid)   # (how long it's open: app_play_time.py)
            if game_rules and edges["game"] is not None and running is not None and running != edges["game"]:
                self._rules_event("game_opens" if running else "game_closes")
            edges["game"] = running

    def _rules_tick_ping(self) -> None:
        """Ping goes above: each new ping (every 30 s, with ping measuring on) that's over the number
        after one that wasn't."""
        edges = self._rule_edges
        rules = self._rules_using("ping_above")
        if not rules:
            return
        with self.cfg_lock:
            if not self.cfg.get("perf_ping_enabled", False):
                return
        try:
            pings = list(self.perf.pings)
        except Exception:
            return
        if not pings or pings[-1][0] == edges["ping_seen"]:
            return
        edges["ping_seen"], ms = pings[-1][0], pings[-1][1]
        for value in {float((r.get("when") or {}).get("value") or 0) for r in rules}:
            above = isinstance(ms, (int, float)) and ms > value
            if above and edges["ping_above"].get(value) is False:
                self._rules_event("ping_above", match=value)
            edges["ping_above"][value] = above

    def _rules_tick_attempts(self) -> None:
        """Attempts on this level reach N: the level's count going from below N to N or more."""
        edges = self._rule_edges
        rules = self._rules_using("attempts_reach")
        key = self._active_level_key
        if not rules or not key:
            edges["attempts"] = None
            return
        with self.cfg_lock:
            profile = (self.cfg.get("level_profiles") or {}).get(key)
            profile = dict(profile) if isinstance(profile, dict) else None
            use_game = bool(self.cfg.get("memory_read_stats", True))
        if profile is None:
            edges["attempts"] = None
            return
        # The count that's shown (Settings > Best % and attempts: the game's or GD Quiet's own).
        count = int(self._level_stats_for_display(profile, use_game)["attempts"])
        last = edges["attempts"]
        edges["attempts"] = (key, count)
        if last is None or last[0] != key or count <= last[1]:
            return   # another level, the first look, or no new attempts
        for value in {float((r.get("when") or {}).get("value") or 0) for r in rules}:
            if last[1] < value <= count:
                self._rules_event("attempts_reach", match=value)

    def _rules_tick_every(self, now: float) -> None:
        edges = self._rule_edges["every"]
        rules = self._rules_using("every_minutes")
        wanted = {float((r.get("when") or {}).get("value") or 0) for r in rules}
        for value in list(edges):
            if value not in wanted:
                del edges[value]
        for value in wanted:
            if value < 1:
                continue
            started = edges.setdefault(value, now)   # counts from when the rule (or GD Quiet) started
            if now - started >= value * 60.0:
                edges[value] = now
                self._rules_event("every_minutes", match=value)

    # ---- hooks (called from the reading flow) ----

    def _rules_on_runs(self, events: list[dict[str, Any]], new_attempt: bool) -> None:
        """After the run tracker: deaths, bests, completions, new attempts and % reached."""
        # "This attempt" ends when the attempt does (a death, finishing, leaving): not when
        # one starts, which also happens on opening a level and cancelled a "When I open a
        # level: mute" rule before it could run.
        if any(e.get("type") in ("run_end", "complete") for e in events):
            self._rules_clear_attempt()
        if new_attempt:
            self._rule_session["attempts"] += 1
        for event in events:
            if event.get("type") == "run_end" and not event.get("completed"):
                self._rule_session["deaths"] += 1
                self._rules_event("died", percent=event.get("peak"))
                self._rules_streak(event)
            elif event.get("type") == "complete":
                self._rules_event("level_complete", percent=100.0, full=event.get("full") is not False)
                if event.get("full") is not False:
                    self._community_level_complete()   # (#completions, if turned on: app_community.py)
                if event.get("full") is not False and event.get("level"):
                    self._rule_streak[str(event["level"])] = 0
        if new_attempt:
            self._rules_event("attempt_starts")
        self._rules_check_reached()
        self._rules_check_startpos()

    def _rules_streak(self, event: dict[str, Any]) -> None:
        """Deaths since the last new best on this level, from runs that started at the beginning."""
        key = str(event.get("level") or "")
        if not key or event.get("full") is False:
            return
        if event.get("new_best"):
            self._rule_streak[key] = 0
            return
        count = self._rule_streak.get(key, 0) + 1
        self._rule_streak[key] = count
        numbers = {float((r.get("when") or {}).get("value") or 0) for r in self._rules_using("deaths_without_best")}
        for n in numbers:
            if n >= 1 and count % int(n) == 0:
                self._rules_event("deaths_without_best", percent=event.get("peak"), match=n)

    def _rules_check_reached(self) -> None:
        runs = self.runs
        if not getattr(runs, "_started", False):
            return
        rules = self._rules_using("percent_reaches")
        if not rules:
            return
        attempt = float(runs.started_at)
        origin = float(getattr(runs, "origin", 0.0) or 0.0)
        for rule in rules:
            target = float((rule.get("when") or {}).get("value") or 0.0)
            key = (rule["id"], attempt)
            # Reached in this attempt, from below (a start position past it doesn't count).
            # (0% is reached by every attempt from the start of the level.)
            from_below = origin < target or (target <= 0 and bool(runs.full_run))
            if runs.peak >= target and from_below and key not in self._rule_reached:
                self._rule_reached.add(key)
                if len(self._rule_reached) > 2000:
                    self._rule_reached = {k for k in self._rule_reached if k[1] == attempt}
                self._rule_fire(rule, self._rule_values({"event.percent": runs.peak}))

    def _rules_check_startpos(self) -> None:
        """"I get past a start position": once for each one this attempt gets past
        (not the one it started from, nor any behind it)."""
        runs = self.runs
        if not getattr(runs, "_started", False):
            return
        rules = self._rules_using("startpos_passed")
        if not rules:
            return
        percents = self._startpos_percents(self._active_level_key)
        if not percents:
            return
        attempt = float(runs.started_at)
        origin = float(getattr(runs, "origin", 0.0) or 0.0)
        passed = getattr(self, "_rule_sp_passed", None)
        if passed is None:
            passed = self._rule_sp_passed = set()
        for index, pct in enumerate(percents):
            # (A start position under the one you started from, or right at it: not passed.)
            if pct <= origin + 0.5 or runs.peak < pct or (attempt, index) in passed:
                continue
            passed.add((attempt, index))
            if len(passed) > 2000:
                self._rule_sp_passed = passed = {k for k in passed if k[0] == attempt}
            values = self._rule_values({"event.percent": pct})
            for rule in rules:
                self._rule_fire(rule, values)

    # ---- the Rules tab ----

    def get_rules(self) -> dict[str, Any]:
        with self.cfg_lock:
            saved = [dict(r) for r in self.cfg.get("rules") or [] if isinstance(r, dict)]
            enabled = bool(self.cfg.get("rules_enabled", True))
        values = self._rule_values()
        return {
            "enabled": enabled,
            "rules": [{**r, "summary": R.describe(r), "code": R.rule_code(r)} for r in saved],
            "triggers": [{"id": k, "label": v[0], "unit": v[1]} for k, v in R.TRIGGERS.items()],
            "variables": [{"name": k, "label": v[0], "kind": v[1], "value": R.show_value(values.get(k))}
                          for k, v in R.VARIABLES.items()],
            "ops": [{"id": k, "label": v} for k, v in R.OPS.items()],
            "actions": [{"id": k, "label": v[0], "params": [{"name": p, "kind": t, "label": lbl} for p, t, lbl in v[1]]}
                        for k, v in R.ACTIONS.items()]
            # (an add-on's action in a saved rule while the add-on isn't here: shown, kept as it is)
            + [{"id": k, "label": f"{k} (needs an add-on)", "params": []} for k in self._rules_unknown_actions()],
            "sounds": list(R.SOUNDS),
            "choices": {action: {param: [list(c) for c in cs] for param, cs in params.items()}
                        for action, params in addons.rule_choices.items()},
            "log": list(self._rule_log)[:20],
            "max_rules": R.MAX_RULES,
            "webhook_set": bool(self._secret("rules_webhook_enc")),
            # Stream Deck links (OBS tab): a rule's own link is this + "rule/<id>".
            "deck_url": self._deck_base_url(),
        }

    def save_rule(self, rule: Any) -> dict[str, Any]:
        """Add or change a rule (its id says which). An error comes back as "error"."""
        try:
            clean = R.clean_rule(rule)
        except R.RuleError as exc:
            return {**self.get_rules(), "error": str(exc)}
        with self.cfg_lock:
            saved = [r for r in self.cfg.get("rules") or [] if isinstance(r, dict)]
            ids = [r.get("id") for r in saved]
            if clean["id"] in ids:
                saved[ids.index(clean["id"])] = clean
            elif len(saved) >= R.MAX_RULES:
                return {**self.get_rules(), "error": f"You can have up to {R.MAX_RULES} rules."}
            else:
                saved.append(clean)
            self.cfg["rules"] = saved
        self._save_cfg()
        log().info("Rule saved (%s)", clean["when"]["event"])
        return {**self.get_rules(), "saved_id": clean["id"]}

    def delete_rule(self, rule_id: str) -> dict[str, Any]:
        with self.cfg_lock:
            saved = [r for r in self.cfg.get("rules") or [] if isinstance(r, dict)]
            kept = [r for r in saved if r.get("id") != rule_id]
            changed = len(kept) != len(saved)
            self.cfg["rules"] = kept
        if changed:
            self._save_cfg()
        return self.get_rules()

    def set_rule_enabled(self, rule_id: str, enabled: bool) -> dict[str, Any]:
        with self.cfg_lock:
            saved = [dict(r) for r in self.cfg.get("rules") or [] if isinstance(r, dict)]
            for r in saved:
                if r.get("id") == rule_id:
                    r["enabled"] = bool(enabled)
            self.cfg["rules"] = saved
        self._save_cfg()
        return self.get_rules()

    def parse_rule_code(self, text: str) -> dict[str, Any]:
        """The Code view: its text as a rule (not saved), or the error and its line."""
        try:
            return {"rule": R.parse_rule(text)}
        except R.RuleError as exc:
            return {"error": str(exc), "line": exc.line}

    def rule_to_code(self, rule: Any) -> dict[str, Any]:
        """A rule being built (not saved yet) in its text form, or why it can't be shown."""
        try:
            return {"code": R.rule_code(R.clean_rule(rule))}
        except R.RuleError as exc:
            return {"error": str(exc)}

    def run_rule_now(self, rule_id: str) -> dict[str, Any]:
        """"Run now": the rule's conditions are checked now and its actions run (no trigger needed)."""
        with self.cfg_lock:
            rule = next((r for r in self.cfg.get("rules") or [] if isinstance(r, dict) and r.get("id") == rule_id), None)
        if rule is not None and not self._rule_fire(rule, self._rule_values(), by_hand=True):
            self._rule_note(rule, "Ran by hand: its conditions weren't true and it has no Otherwise actions.")
        return self.get_rules()
