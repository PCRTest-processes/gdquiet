"""GD Quiet and the GD Quiet Discord, linked through the Discord sign-in (GD Quiet's helper:
cloudflare/src/link.js and challenge.js).

- Roles: signed in and in the server, the bot gives you "GD Quiet User". With Settings > Discord &
  levels > My demon role from my levels on, also the demon role (Easy to Extreme Demon) of the
  hardest demon you've beaten here: flair from your own levels, never a verified record. Signing
  out takes both back.
- DMs from the bot, each off until turned on: an add-on you have got a new version; a Friend race
  you're in ended (its final standings).
- Help (the Report a bug page): a question becomes a thread in the server's #help forum, the
  answers show up here (and as a notification), and you can answer back from here.
- Suggestions (same page): a post in the #suggestions forum, with a tag.
- The weekly challenge (the Overview): the level the staff picked. With Weekly challenge on, your
  best % and attempts on it since it started (from your runs here) go on its standings.

Nothing is sent unless you're signed in and turned it on (or pressed the button), and never while
the online helper is switched off (online_api.allowed()).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any

import online_api
from app_friends import EMPTY
from app_helpers import AppPart
from diagnostics import log
from run_stats import FULL_START
from updater import APP_VERSION

LINK_URL = f"{online_api.API_BASE}/v1/discord/link"
UNLINK_URL = f"{online_api.API_BASE}/v1/discord/unlink"
HELP_URL = f"{online_api.API_BASE}/v1/help"
HELP_REPLY_URL = f"{online_api.API_BASE}/v1/help/{{id}}/reply"
HELP_SOLVED_URL = f"{online_api.API_BASE}/v1/help/{{id}}/solved"
SUGGEST_URL = f"{online_api.API_BASE}/v1/suggest"
CHALLENGE_URL = f"{online_api.API_BASE}/v1/challenge"
CHALLENGE_BEST_URL = f"{online_api.API_BASE}/v1/challenge/best"
UA = f"GDQuiet/{APP_VERSION}"
LINK_EVERY_S = 6 * 3600        # sent again this often even when nothing changed (a role taken off by hand)
LINK_RETRY_S = 600
HELP_CHECK_S = 600             # answers to your questions, while you have any
CHALLENGE_CHECK_S = 1800
# The difficulties GD Quiet keeps, easiest to hardest (the demon ones give a role).
DIFF_RANK = ["unrated", "auto", "easy", "normal", "hard", "harder", "insane",
             "easy_demon", "medium_demon", "hard_demon", "insane_demon", "extreme_demon"]


def hardest_demon(profiles: dict[str, Any]) -> str:
    """The hardest demon difficulty beaten among the saved levels ("" none)."""
    best_rank = -1
    for p in (profiles or {}).values():
        if not isinstance(p, dict):
            continue
        diff = str(p.get("difficulty") or "")
        if not diff.endswith("_demon") or diff not in DIFF_RANK:
            continue
        best = max(_num(p.get("gd_best")), _num(p.get("best_percent")))
        if best >= 100:
            best_rank = max(best_rank, DIFF_RANK.index(diff))
    return DIFF_RANK[best_rank] if best_rank >= 0 else ""


def _num(v: Any) -> float:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def progress_since(runs: list[list[float]], since: float, until: float) -> tuple[float, int]:
    """Best % and attempts from the start of the level between two times (the runs, oldest first)."""
    best, attempts = 0.0, 0
    for run in runs:
        if len(run) < 3 or run[2] < since or run[2] > until:
            continue
        if run[0] <= FULL_START:
            best, attempts = max(best, float(run[1])), attempts + 1
    return min(best, 100.0), attempts


class DiscordLinkMixin(AppPart):
    _link_sent = ""                     # (the account and what was sent, the last time it went through)
    _link_at = float("-inf")            # (never: 0.0 is the PC's boot to time.monotonic())
    _link_failed_at = float("-inf")
    _link_result: dict[str, Any] = {}
    _help_threads: list[dict[str, Any]] = []
    _help_account = ""
    _help_at = float("-inf")
    _help_lock = threading.Lock()
    _challenge: dict[str, Any] | None = None
    _challenge_at = float("-inf")
    _challenge_offset = 0.0              # (this PC's clock minus the helper's)
    _challenge_sent: tuple[Any, ...] = ()
    _suggest_tags: list[dict[str, str]] = []
    _challenge_view: tuple[float, Any] = (float("-inf"), None)   # (the Overview card, worked out every few seconds)

    # ---- talking to the helper ----

    def _link_call(self, url: str, body: Any = None, token: str | None = None, timeout: float = 12.0, method: str = "") -> dict[str, Any]:
        """A request to GD Quiet's helper (GET without a body). Raises on failure; an error answer
        raises RuntimeError with what the helper said."""
        headers = {"User-Agent": UA}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method or ("POST" if body is not None else "GET"), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            try:
                said = json.loads(exc.read().decode("utf-8")).get("error")
            except Exception:
                said = None
            raise RuntimeError(str(said or f"GD Quiet's helper said {exc.code}")) from exc

    # ---- the loop (the community loop calls this every minute) ----

    def _discord_link_tick(self) -> None:
        for step in (self._link_sync, self._help_check, self._challenge_check, self._history_tick):
            if self._closing:
                return
            try:
                step()
            except Exception as exc:
                log().info("Discord link: %s failed: %s", step.__name__, exc)

    # ---- roles and DMs ----

    def _link_body(self) -> dict[str, Any]:
        with self.cfg_lock:
            demon = bool(self.cfg.get("discord_demon_role", False))
            profiles = dict(self.cfg.get("level_profiles") or {})
            dm_addons = bool(self.cfg.get("discord_dm_addons", False))
            dm_races = bool(self.cfg.get("discord_dm_races", False))
            color = str(self.cfg.get("profile_color") or "")
            more = {f"dm_{k}": bool(self.cfg.get(f"discord_dm_{k}", False)) for k in ("help", "challenge", "updates", "news")}
        # (The /profile card's colour: a supporter's perk; GD Quiet's helper checks it too.)
        if "profile_color" not in (self._discord_status().get("perks") or []):
            color = ""
        return {"demon_role": demon, "hardest_demon": hardest_demon(profiles) if demon else "",
                "dm_addons": dm_addons, "dm_races": dm_races,
                "addons": sorted(self._installed_addons()) if dm_addons else [], "profile_color": color, **more}

    def _link_sync(self, force: bool = False) -> None:
        """What the server should know: sent when it changes (or every few hours)."""
        account = self.auth.user_id() or ""
        if not account or not online_api.allowed():
            return
        body = self._link_body()
        fingerprint = account + json.dumps(body, sort_keys=True)
        due = fingerprint != self._link_sent or time.monotonic() - self._link_at >= LINK_EVERY_S
        if not force and (not due or time.monotonic() - self._link_failed_at < LINK_RETRY_S):
            return
        token = self.auth.access_token()
        if not token:
            return
        try:
            result = self._link_call(LINK_URL, body, token)
        except Exception as exc:
            self._link_failed_at = time.monotonic()
            log().info("Discord link: couldn't update the roles: %s", exc)
            return
        self._link_sent, self._link_at, self._link_result = fingerprint, time.monotonic(), dict(result)
        log().info("Discord link: up to date (%s)", "in the server" if result.get("member") else "not in the server")

    def _apply_link_setting(self) -> None:
        """A setting behind the roles or DMs changed: sent now (in the background)."""
        if self.auth.user_id():
            threading.Thread(target=self._link_sync, kwargs={"force": True}, daemon=True, name="GDQuiet-DiscordLink").start()
        else:
            self._footer_message = "Sign in with Discord (Settings) for this to work."

    def _discord_unlink(self) -> None:
        """Signing out: the roles GD Quiet gave are taken back and nothing more is DMed (in the
        background, with the token from before signing out)."""
        token = self.auth.access_token() if self.auth.user_id() and online_api.allowed() else None
        self._link_sent, self._link_at, self._link_result = "", float("-inf"), {}
        with self._help_lock:
            self._help_threads, self._help_account = [], ""
        self._friends_list, self._friends_count, self._inbox_requests = EMPTY, 0, 0
        self._set_cfg_quietly("friend_inbox", [])
        self._background_messages_off()
        if not token:
            return

        def send() -> None:
            try:
                self._link_call(UNLINK_URL, {}, token)
                log().info("Discord link: signed out (roles taken back)")
            except Exception as exc:
                log().info("Discord link: couldn't take the roles back: %s", exc)

        threading.Thread(target=send, daemon=True, name="GDQuiet-DiscordUnlink").start()

    def _discord_roles(self) -> list[str]:
        """Your roles in the GD Quiet Discord (top first), for the account card."""
        roles = self._discord_status().get("roles") or self._link_result.get("roles") or []
        return [str(r) for r in roles][:25]

    # ---- help ----

    def _help_check(self, force: bool = False) -> None:
        account = self.auth.user_id() or ""
        if not account or not online_api.allowed():
            return
        with self.cfg_lock:
            asked = dict(self.cfg.get("help_seen") or {})
        if not force and (not asked or time.monotonic() - self._help_at < HELP_CHECK_S):
            return   # (no questions asked from here: nothing to look for)
        token = self.auth.access_token()
        if not token:
            return
        threads = [t for t in (self._link_call(HELP_URL, token=token).get("threads") or []) if isinstance(t, dict)]
        self._help_at = time.monotonic()
        with self._help_lock:
            self._help_threads, self._help_account = threads, account
        # New answers from others (not your own), each told once.
        seen = dict(asked)
        for t in threads:
            tid = str(t.get("id") or "")
            theirs = [a for a in t.get("answers") or [] if isinstance(a, dict) and not a.get("you")]
            if tid and len(theirs) > int(seen.get(tid, 0) or 0):
                last = theirs[-1]
                if tid in asked:
                    self._notify("help", f"An answer to \"{str(t.get('title') or '')[:60]}\"",
                                 f"{str(last.get('name') or 'Someone')}: {' '.join(str(last.get('text') or '').split())}"[:240])
                seen[tid] = len(theirs)
        live = {str(t.get("id") or "") for t in threads}
        seen = {k: v for k, v in seen.items() if k in live}
        if seen != asked:
            self._set_cfg_quietly("help_seen", seen)

    def _help_state(self) -> dict[str, Any]:
        account = self.auth.user_id() or ""
        with self._help_lock:
            threads = self._help_threads if account and self._help_account == account else []
        return {"signed_in": bool(account), "threads": threads}

    def _help_info(self) -> dict[str, str]:
        from app_community import windows_version

        addons = ", ".join(f"{k} {v}" for k, v in sorted(self._installed_addons().items()))
        return {"app": APP_VERSION, "windows": windows_version(), "addons": addons[:300]}

    def _signed_in_token(self) -> str | None:
        if not self.auth.user_id():
            raise RuntimeError("Sign in with Discord first (Settings › Discord account).")
        if not online_api.allowed():
            raise RuntimeError("GD Quiet's online helper is switched off (Settings).")
        token = self.auth.access_token()
        if not token:
            raise RuntimeError("Your Discord sign-in has run out: sign in again (Settings › Discord account).")
        return token

    def help_ask(self, title: Any, text: Any, with_info: Any = True) -> dict[str, Any]:
        """A question for the GD Quiet Discord's #help forum."""
        title, text = str(title or "").strip()[:90], str(text or "").strip()[:1800]
        try:
            token = self._signed_in_token()
            body: dict[str, Any] = {"title": title, "text": text}
            if with_info is True:
                body["info"] = self._help_info()
            result = self._link_call(HELP_URL, body, token)
        except Exception as exc:
            return {"ok": False, "message": str(exc), "help": self._help_state()}
        tid = str(result.get("id") or "")
        if tid:
            with self.cfg_lock:
                seen = dict(self.cfg.get("help_seen") or {})
            seen[tid] = 0
            self._set_cfg_quietly("help_seen", seen)
        try:
            self._help_check(force=True)
        except Exception as exc:
            log().info("Help: couldn't refresh the questions: %s", exc)
        log().info("Help: asked in the GD Quiet Discord")
        return {"ok": True, "message": "Asked! Answers show up here, and in the GD Quiet Discord.", "url": result.get("url") or "", "help": self._help_state()}

    def help_answer(self, thread_id: Any, text: Any) -> dict[str, Any]:
        """Your answer in one of your #help threads."""
        tid, text = str(thread_id or ""), str(text or "").strip()[:1500]
        if not tid.isdigit():
            return {"ok": False, "message": "That question wasn't found.", "help": self._help_state()}
        try:
            self._link_call(HELP_REPLY_URL.format(id=tid), {"text": text}, self._signed_in_token())
            self._help_check(force=True)
        except Exception as exc:
            return {"ok": False, "message": str(exc), "help": self._help_state()}
        return {"ok": True, "message": "Sent.", "help": self._help_state()}

    def help_solved(self, thread_id: Any) -> dict[str, Any]:
        """"This answered it": the thread is tagged Solved and closed in the GD Quiet Discord."""
        tid = str(thread_id or "")
        if not tid.isdigit():
            return {"ok": False, "message": "That question wasn't found.", "help": self._help_state()}
        try:
            self._link_call(HELP_SOLVED_URL.format(id=tid), {}, self._signed_in_token())
            self._help_check(force=True)
        except Exception as exc:
            return {"ok": False, "message": str(exc), "help": self._help_state()}
        return {"ok": True, "message": "Marked as answered. Thanks!", "help": self._help_state()}

    def help_refresh(self) -> dict[str, Any]:
        """The Report a bug page opened: your questions' answers, fresh (at most once a minute)."""
        if self.auth.user_id() and time.monotonic() - self._help_at >= 60:
            try:
                self._help_check(force=True)
            except Exception as exc:
                log().info("Help: couldn't check for answers: %s", exc)
        return self._help_state()

    # ---- suggestions ----

    def suggest_tags(self) -> list[dict[str, str]]:
        """The #suggestions forum's tags (asked once a run)."""
        if not self._suggest_tags and online_api.allowed():
            try:
                tags = self._link_call(SUGGEST_URL).get("tags") or []
                self._suggest_tags = [{"id": str(t.get("id")), "name": str(t.get("name") or "")[:40]} for t in tags if isinstance(t, dict) and t.get("id")]
            except Exception as exc:
                log().info("Suggestions: couldn't get the tags: %s", exc)
        return list(self._suggest_tags)

    def suggest_send(self, title: Any, text: Any, tag: Any = "") -> dict[str, Any]:
        """A suggestion for the GD Quiet Discord's #suggestions forum."""
        body = {"title": str(title or "").strip()[:90], "text": str(text or "").strip()[:1800], "tag": str(tag or "")[:25]}
        try:
            result = self._link_call(SUGGEST_URL, body, self._signed_in_token())
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
        log().info("Suggestions: sent to the GD Quiet Discord")
        return {"ok": True, "message": "Thanks! It's in the GD Quiet Discord's suggestions.", "url": result.get("url") or ""}

    # ---- the weekly challenge ----

    def _challenge_check(self, force: bool = False) -> None:
        if not online_api.enabled():
            return
        if force or time.monotonic() - self._challenge_at >= CHALLENGE_CHECK_S:
            self._challenge_at = time.monotonic()
            token = self.auth.access_token() if self.auth.user_id() and online_api.allowed() else None
            data = self._link_call(CHALLENGE_URL, token=token)
            c = data.get("challenge")
            if isinstance(data.get("now"), (int, float)):
                self._challenge_offset = time.time() - float(data["now"])
            self._challenge = c if isinstance(c, dict) and c.get("id") else None
        self._challenge_send()

    def _challenge_key(self, c: dict[str, Any]) -> str:
        """The saved level the challenge is on (by its ID), or ""."""
        lid = str(c.get("level_id") or "")
        if not lid:
            return ""
        for row in self._levels_state(self._snapshot_cfg()):
            if str(row.get("level_id") or "") == lid:
                return str(row.get("key") or "")
        return ""

    def _challenge_mine(self) -> tuple[float, int] | None:
        c = self._challenge
        if not c:
            return None
        key = self._challenge_key(c)
        if not key:
            return None
        since = float(c.get("starts_at") or 0) + self._challenge_offset
        until = float(c.get("ends_at") or 0) + self._challenge_offset
        return progress_since(self.run_stats.runs_of(key), since, until)

    def _challenge_send(self) -> None:
        """With Weekly challenge on: your numbers since it started, when they've gone up."""
        c = self._challenge
        with self.cfg_lock:
            on = bool(self.cfg.get("challenge_join", False))
        if not c or c.get("over") or not on or not self.auth.user_id() or not online_api.allowed():
            return
        mine = self._challenge_mine()
        if not mine or (mine[0] <= 0 and mine[1] <= 0):
            return
        sent = (self.auth.user_id(), c.get("id")) + mine
        if sent == self._challenge_sent:
            return
        token = self.auth.access_token()
        if not token:
            return
        try:
            self._link_call(CHALLENGE_BEST_URL, {"id": int(c["id"]), "best": round(mine[0], 2), "attempts": int(mine[1])}, token)
        except Exception as exc:
            log().info("Weekly challenge: couldn't send your numbers: %s", exc)
            return
        self._challenge_sent = sent
        self._challenge_at = float("-inf")   # (the standings with you on them, at the next minute)

    def _apply_challenge_setting(self, on: bool) -> None:
        if on and not self.auth.user_id():
            self._footer_message = "Sign in with Discord (Settings) to go on the weekly challenge's standings."
            return
        if on:
            threading.Thread(target=self._challenge_check, kwargs={"force": True}, daemon=True, name="GDQuiet-Challenge").start()

    def _challenge_state(self) -> dict[str, Any] | None:
        """The Overview's card. (The page asks 4 times a second: your numbers, which look through the
        levels and runs, are worked out again every few seconds.)"""
        c = self._challenge
        if not c:
            return None
        at, view = self._challenge_view
        if view is not None and view[0] is c and time.monotonic() - at < 5.0:
            mine, have = view[1], view[2]
        else:
            mine, have = self._challenge_mine(), bool(self._challenge_key(c))
            self._challenge_view = (time.monotonic(), (c, mine, have))
        with self.cfg_lock:
            on = bool(self.cfg.get("challenge_join", False))
        return {
            "level": str(c.get("level") or ""), "level_id": str(c.get("level_id") or ""),
            "ends_at": float(c.get("ends_at") or 0) + self._challenge_offset, "over": bool(c.get("over")),
            "standings": [s for s in (c.get("standings") or []) if isinstance(s, dict)][:10],
            "mine": {"best": mine[0], "attempts": mine[1]} if mine else None,
            "have_level": have, "joined": on, "signed_in": bool(self.auth.user_id()),
        }
