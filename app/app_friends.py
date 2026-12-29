"""Friends in the GD Quiet Discord, and what GD Quiet picks up from Discord (GD Quiet's helper:
cloudflare/src/friends.js and pocket.js).

- The inbox (the envelope at the top of GD Quiet, app-inbox.js): friends' messages, requests to answer,
  and the reminders and goals that came from Discord, the last 30. Opening it reads them.
- Settings > Friends: requests to answer, who your friends are, and the last messages they sent.
  Asking someone and writing a message happen in Discord: /friend and /message.
- A friend's message is shown like GD Quiet's other messages while you play (app_popup.py), but
  never while you're far into a level, on another screen either. The OBS overlay never has it.
- /goal: the goal goes in the Goals tab; once it's reached the bot is told, and DMs you.
- /remind: shown once you're in Geometry Dash.

While you're signed in with Discord GD Quiet keeps a line open to its server (live_line.py), which says
when something is there: it's asked for right then, as Geometry Dash opens, and every half hour to be
sure. Without a line it's asked every few minutes, every minute while you play and have friends. With "Messages while GD Quiet is closed" on (Settings > GD Quiet
Watcher), the Watcher shows messages and reminders too (friend_watch.py), with a key of its own that
can read nothing else.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import base64
import datetime as _dt
import threading
import time
from typing import Any, Callable

import background
import goals as goal_logic
import live_line
import online_api
from app_helpers import AppPart
from diagnostics import log
from updater import APP_VERSION

FRIENDS_URL = f"{online_api.API_BASE}/v1/friends"
INBOX_URL = f"{online_api.API_BASE}/v1/inbox"
KEY_URL = f"{online_api.API_BASE}/v1/inbox/key"
REACHED_URL = f"{online_api.API_BASE}/v1/goals/reached"
FRIEND_ACTS = ("accept", "decline", "remove", "block", "unblock")
EMPTY: dict[str, list[dict[str, Any]]] = {"friends": [], "requests": [], "sent": [], "blocked": []}


class FriendsMixin(AppPart):
    INBOX_PLAYING_S = 60.0     # Geometry Dash is open, and there are friends to hear from
    INBOX_ELSE_S = 300.0
    INBOX_LINE_S = 1800.0      # there's a line, which says when to ask: only to be sure
    MESSAGES_KEPT = 30

    _friends_list: dict[str, list[dict[str, Any]]] = EMPTY
    _friends_count = 0
    _inbox_at = float("-inf")
    _inbox_playing = False
    _inbox_failed = False      # (the last time it asked)
    _inbox_requests = 0
    _inbox_popups: bool | None = None   # (what the server was told last: may a message come up here?)
    _inbox_lock = threading.Lock()
    _inbox_line: live_line.Line | None = None
    _reminding: frozenset[str] = frozenset()   # (told, and waiting to be shown)

    # ---- picking it up ----

    def _inbox_loop(self) -> None:
        time.sleep(20)   # (after starting up)
        news = threading.Event()

        def new() -> None:
            self._inbox_at = float("-inf")
            news.set()

        self._inbox_line = live_line.Line(new, f"GDQuiet/{APP_VERSION}")
        while not self._closing:
            news.clear()
            try:
                self._inbox_tick()
            except Exception as exc:
                log().info("Friends: couldn't ask for messages: %s", exc)
            news.wait(2.0)
        self._inbox_line.close()

    def _inbox_tick(self) -> None:
        playing = self._play_now.going   # (Geometry Dash is open: app_play_time.py)
        opened, self._inbox_playing = playing and not self._inbox_playing, playing
        who = str(self.auth.user_id() or "") if online_api.allowed() else ""
        line = self._inbox_line
        if line is not None:
            line.follow(who, self.auth.access_token)
        every = self.INBOX_LINE_S if line is not None and line.open and not self._inbox_failed else self.INBOX_PLAYING_S if playing and self._friends_count else self.INBOX_ELSE_S
        told = self._inbox_popups in (None, self._friend_popups())   # (its switch was changed: the bot says so to friends)
        if (opened or not told or time.monotonic() - self._inbox_at >= every) and who:
            self._inbox_at, self._inbox_failed = time.monotonic(), True   # (also when it fails: not again right away)
            self._inbox_check(playing)
            self._inbox_failed = False

    def _friend_popups(self) -> bool:
        with self.cfg_lock:
            return bool(self.cfg.get("friend_messages", True)) and bool(self.cfg.get("popup_on", True))

    def _inbox_check(self, playing: bool) -> None:
        with self._inbox_lock:
            token = self.auth.access_token()
            if not token:
                return
            self._inbox_popups = self._friend_popups()
            data = self._link_call(f"{INBOX_URL}?playing={int(playing)}&popups={int(self._inbox_popups)}", token=token)
            self._friends_count = int(data.get("friends") or 0)
            done = []
            for item in data.get("items") or []:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                try:
                    if not self._inbox_take(item):
                        continue   # (a reminder nobody saw yet: the server keeps it until then)
                except Exception:   # (one that can't be read never keeps the others back)
                    log().exception("Friends: couldn't take in a %s", item.get("kind"))
                done.append(str(item["id"]))
            if done:
                self._link_call(f"{INBOX_URL}/done", {"ids": done}, token)
            try:
                self._goals_tell_discord(token)
            except Exception as exc:
                log().info("Goals: couldn't tell the bot about one yet: %s", exc)
        requests = int(data.get("requests") or 0)
        if requests != self._inbox_requests or not self._friends_list["friends"] and self._friends_count:
            before, self._inbox_requests = self._inbox_requests, requests
            self._friends_list = self._friends_ask("", None)
            if requests > before and self._friends_list["requests"]:
                self._notify("friend", "Friend request", "{0} wants to be friends with you: Settings › Friends", self._friends_list["requests"][0]["name"])

    def _inbox_had(self, ref: str) -> None:
        with self.cfg_lock:
            had = [r for r in self.cfg.get("inbox_had") or [] if r != ref]
        self._set_cfg_quietly("inbox_had", [*had, ref][-60:])

    def _inbox_take(self, item: dict[str, Any]) -> bool:
        """One thing from Discord: True once it's dealt with. (Taken in twice, when saying it arrived
        failed: it's there once.)"""
        kind, ref = item.get("kind"), str(item["id"])
        with self.cfg_lock:
            had = list(self.cfg.get("inbox_had") or [])
        if ref in had:
            return True
        text = " ".join(str(item.get("text") or "").split())[:200]
        if kind == "remind" and text:
            return self._inbox_remind(ref, text)
        self._inbox_had(ref)
        if kind == "message" and text:
            name = str(item.get("name") or "")[:60]
            self._inbox_keep("message", text, item, **{"from": str(item.get("from") or ""), "name": name})
            if self._friend_popups() and not item.get("shown"):   # (the Watcher showed it already)
                self.tell_player("{0}: {1}", name, text, overlay=False, calm=True)
        elif kind == "goal":
            self._inbox_goal(item)
        return True

    def _inbox_rows(self, change: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
        """What's in the inbox, oldest first (after `change`, saved)."""
        with self.cfg_lock:
            rows = [dict(m) for m in self.cfg.get("friend_inbox") or [] if isinstance(m, dict)]
            if change is None:
                return rows
            was, rows = rows, change([dict(m) for m in rows])[-self.MESSAGES_KEPT:]
            self.cfg["friend_inbox"] = rows
        if rows != was:
            self._save_cfg()
        return rows

    def _inbox_keep(self, kind: str, text: str, item: dict[str, Any], new: bool = True, **more: Any) -> None:
        row = {"kind": kind, "text": text, "at": int(item.get("at") or time.time()), **more, **({"new": True} if new else {})}
        self._inbox_rows(lambda rows: [*rows, row])

    def _inbox_remind(self, ref: str, text: str) -> bool:
        with self.cfg_lock:
            popups = bool(self.cfg.get("popup_on", True))
        if not popups:
            self._inbox_had(ref)
            self._inbox_keep("remind", text, {})
            self._notify("friend", "Reminder", "{0}", text, force=True)
            return True

        def shown() -> None:
            self._reminding -= {ref}
            self._inbox_had(ref)
            self._inbox_keep("remind", text, {})
            self._inbox_at = float("-inf")   # (and the server hears it soon)

        if ref not in self._reminding:
            self._reminding |= {ref}
            self.tell_player("Reminder: {0}", text, overlay=False, calm=True, shown=shown)
        return False

    def _inbox_goal(self, item: dict[str, Any]) -> None:
        key = self._inbox_level(item)
        days = int(item.get("days") or 0)
        raw = {"kind": "best", "level": key, "target": item.get("target"),
               "deadline": (_dt.date.fromtimestamp(int(item.get("at") or time.time())) + _dt.timedelta(days=days)).isoformat() if days else ""}
        with self.cfg_lock:
            goals = goal_logic.clean_goals(self.cfg.get("goals"))
        if not key or len(goals) >= goal_logic.MAX_GOALS:
            self._notify("goal", "Goal from Discord", "Your goal on {0} couldn't be added: the level isn't in GD Quiet, or you have too many goals.", str(item.get("name") or "?"))
            return
        goal = {**goal_logic.make_goal(raw, level_name=self._level_name), "discord": str(item["id"])}
        with self.cfg_lock:
            self.cfg["goals"] = goal_logic.clean_goals(self.cfg.get("goals")) + [goal]
        self._save_cfg()
        log().info("Goals: one set in Discord was added")
        self._inbox_keep("goal", goal_logic.describe(goal), item, new=False)   # (they set it themselves)
        self._notify("goal", "Goal from Discord", "Added to your goals: {0}", goal_logic.describe(goal))
        self._goals_check(key)   # (reached already)

    def _inbox_level(self, item: dict[str, Any]) -> str:
        """The level here it's about: by its key, its ID, or its name."""
        key, lid, name = str(item.get("key") or ""), str(item.get("level_id") or ""), str(item.get("name") or "").casefold()
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
        if key in profiles:
            return key
        mine = [(k, p) for k, p in profiles.items() if isinstance(p, dict)]
        return next((k for k, p in mine if lid and str(p.get("level_id") or "") == lid),
                    next((k for k, p in mine if name and str(p.get("name") or "").casefold() == name), ""))

    def _discord_goal_reached(self, goal: dict[str, Any]) -> None:
        """A goal set with /goal was reached: the bot is told in a moment, and DMs you."""
        if goal.get("discord"):
            self._inbox_at = float("-inf")

    def _goals_tell_discord(self, token: str) -> None:
        """The goals from Discord that were reached (one the bot couldn't be told about is tried again)."""
        with self.cfg_lock:
            reached = [str(g["discord"]) for g in goal_logic.clean_goals(self.cfg.get("goals")) if g.get("discord") and g.get("done_at") and not g.get("discord_told")]
        for ref in reached:
            self._link_call(REACHED_URL, {"id": ref}, token)
            with self.cfg_lock:
                self.cfg["goals"] = [{**g, "discord_told": True} if g.get("discord") == ref else g for g in goal_logic.clean_goals(self.cfg.get("goals"))]
            self._save_cfg()

    # ---- Settings > Friends ----

    def _friends_ask(self, act: str, friend_id: Any) -> dict[str, list[dict[str, Any]]]:
        url = f"{FRIENDS_URL}/{act}" if act else FRIENDS_URL
        data = self._link_call(url, {"id": str(friend_id)} if act else None, self._signed_in_token())
        lists = {what: [{"id": str(f.get("id") or ""), "name": str(f.get("name") or "")[:60]} for f in data.get(what) or [] if isinstance(f, dict)] for what in EMPTY}
        self._friends_count, self._inbox_requests = len(lists["friends"]), len(lists["requests"])
        return lists

    def _friends_view(self, error: str = "") -> dict[str, Any]:
        messages = [m for m in self._inbox_rows() if m.get("kind", "message") == "message"]
        return {"signed_in": bool(self.auth.user_id()), **self._friends_list, "messages": messages[::-1], "error": error}

    def get_friends(self) -> dict[str, Any]:
        """Settings > Friends, as it's opened."""
        if not self.auth.user_id() or not online_api.allowed():
            return self._friends_view()
        try:
            self._friends_list = self._friends_ask("", None)
        except Exception as exc:
            return self._friends_view(str(exc))
        return self._friends_view()

    def friend_act(self, act: Any, friend_id: Any) -> dict[str, Any]:
        """Accept, decline, remove, block or unblock someone."""
        if act not in FRIEND_ACTS or not str(friend_id or "").isdigit():
            return self._friends_view()
        try:
            self._friends_list = self._friends_ask(str(act), friend_id)
        except Exception as exc:
            return self._friends_view(str(exc))
        if act == "block":
            self._inbox_rows(lambda rows: [m for m in rows if m.get("from") != str(friend_id)])
        return self._friends_view()

    def clear_friend_messages(self) -> dict[str, Any]:
        self._inbox_rows(lambda rows: [m for m in rows if m.get("kind", "message") != "message"])
        return self._friends_view()

    # ---- the inbox: the envelope at the top ----

    def _inbox_state(self) -> list[Any]:
        """For the envelope: how many it hasn't shown yet, with the requests to answer, and what changes when it does."""
        rows, asking = self._inbox_rows(), self._friends_list["requests"] if self.auth.user_id() else []
        return [sum(1 for m in rows if m.get("new")) + len(asking), f"{len(rows)}:{rows[-1].get('at') if rows else 0}:{','.join(f['id'] for f in asking)}"]

    def get_inbox(self, read: Any = False) -> dict[str, Any]:
        """What's in it, newest first (never asked online: what's here already). `read`: it's being looked at, so
        none of it is new from now on."""
        signed_in = bool(self.auth.user_id())
        rows = self._inbox_rows()
        if read:
            self._inbox_rows(lambda all_: [{k: v for k, v in m.items() if k != "new"} for m in all_])
        return {"signed_in": signed_in, "requests": [dict(f) for f in self._friends_list["requests"]] if signed_in else [],
                "items": [{"kind": m.get("kind") or "message", "name": m.get("name") or "", "text": m.get("text") or "", "at": m.get("at") or 0, "new": bool(m.get("new"))} for m in rows[::-1]]}

    def clear_inbox(self) -> dict[str, Any]:
        """All but the requests: those want an answer."""
        self._inbox_rows(lambda rows: [])
        return self.get_inbox()

    # ---- GD Quiet Watcher showing them while GD Quiet is closed ----

    def set_background_messages(self, on: Any) -> dict[str, Any]:
        """Its switch: on needs the Watcher on (its terms say what this does) and the Discord sign-in."""
        if not on:
            self._background_messages_off()
            return self.get_state()
        with self.cfg_lock:
            allowed = background.allowed(self.cfg)
        if not allowed:
            return self._refused("Turn on GD Quiet Watcher first.")
        try:
            from auth import _dpapi

            key = str(self._link_call(KEY_URL, {}, self._signed_in_token()).get("key") or "")
            enc = base64.b64encode(_dpapi(key.encode("utf-8"), protect=True)).decode("ascii") if key else ""
        except Exception as exc:
            return self._refused(str(exc))
        if not enc:
            return self._refused("That didn't work. Try again in a minute.")
        self._background_messages_off()   # (one from before, if there's any)
        with self.cfg_lock:
            self.cfg.update(background_messages=True, background_messages_key_enc=enc)
        self._save_cfg()
        log().info("GD Quiet Watcher: messages while GD Quiet is closed turned on")
        return self.get_state()

    def _background_messages_off(self) -> None:
        """Off, and its key is of no use any more. (Only this PC's: each has its own.)"""
        with self.cfg_lock:
            had = str(self.cfg.get("background_messages_key_enc") or "")
            self.cfg.update(background_messages=False, background_messages_key_enc="")
        if not had:
            return
        self._save_cfg()

        def send() -> None:
            try:
                from auth import _dpapi

                self._link_call(KEY_URL, token=_dpapi(base64.b64decode(had), protect=False).decode("utf-8"), method="DELETE")
            except Exception as exc:
                log().info("GD Quiet Watcher: couldn't take its key back: %s", exc)

        if online_api.allowed():
            threading.Thread(target=send, daemon=True, name="GDQuiet-WatcherKey").start()
