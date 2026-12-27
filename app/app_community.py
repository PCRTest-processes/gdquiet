"""GD Quiet and its Discord server (GD Quiet's helper: cloudflare/src/community.js).

- News: the newest posts in the server's #announcements show up in Settings > Windows
  notifications > Recent notifications (and as a Windows notification, Settings: News from
  the GD Quiet Discord). Checked every half hour; the first check only remembers what's there.
- Bug reports: when the staff answer one sent from Settings > Report a bug (Fixed, Need more
  info, Can't reproduce), it shows up the same way. The report's own token asks for it.
- Settings > Discord & levels > Share completions in the GD Quiet Discord (off until turned
  on, needs the Discord sign-in and being in the server): a level beaten from the start is
  posted in #completions (once a level a day).
- ... > Show me on the leaderboard (off): kept with the Discord account (gdquiet_leaderboard)
  for the bot's /leaderboard.
- Beta Testers in the server: "Works on my PC" or not on a beta add-on (Add-ons tab), posted
  in #beta-feedback; enough of them tick the add-on's Tested step.

Nothing is sent unless the player turned it on or pressed the button, and never while the
online helper is switched off (online_api.allowed()).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import json
import platform
import threading
import time
import urllib.error
import urllib.request
from typing import Any

import online_api
from app_helpers import AppPart
from diagnostics import log
from updater import APP_VERSION

NEWS_URL = f"{online_api.API_BASE}/v1/news"
SHARE_URL = f"{online_api.API_BASE}/v1/share/completion"
TEST_URL = f"{online_api.API_BASE}/v1/addons/test"
BUG_REPLY_URL = f"{online_api.API_BASE}/v1/bug/{{ref}}/reply"
BUG_ANSWER_BACK_URL = f"{online_api.API_BASE}/v1/bug/{{ref}}/answer-back"
DISCORD_INVITE = "https://discord.gg/ZbeF56aUQJ"
COMMUNITY_CHECK_S = 1800          # news and bug answers, every half hour
BUG_REPORTS_FILE = "bug_reports.json"
BUG_REPORT_KEEP_S = 60 * 86400    # answers are looked for this long after sending
UA = f"GDQuiet/{APP_VERSION}"


def windows_version() -> str:
    try:
        release, version = platform.release(), platform.version()
        build = int(version.split(".")[-1]) if version else 0
        name = "Windows 11" if release == "10" and build >= 22000 else f"Windows {release}"
        return f"{name} ({build})" if build else name
    except Exception:
        return "Windows"


class CommunityMixin(AppPart):
    # (Never yet: not 0.0, which is the PC's boot to time.monotonic(): right after Windows starts,
    # "since then" was too short and the first checks were skipped.)
    _community_last = float("-inf")
    _bug_reports_lock = threading.Lock()

    # ---- the loop: news and bug answers ----

    def _community_loop(self) -> None:
        time.sleep(45)   # (after starting up)
        while not self._closing:
            if time.monotonic() - self._community_last >= COMMUNITY_CHECK_S:
                self._community_last = time.monotonic()
                for check in (self._check_news, self._check_bug_answers, self._check_terms):   # (_check_terms: app_terms.py)
                    try:
                        check()
                    except Exception as exc:
                        log().info("Community check failed: %s", exc)
            try:
                self._sync_leaderboard()
            except Exception as exc:
                log().info("Leaderboard sync failed: %s", exc)
            # Roles, DMs, answers to your questions, the weekly challenge (app_discord_link.py).
            self._discord_link_tick()
            for _ in range(60):
                if self._closing:
                    return
                time.sleep(1.0)

    def _check_news(self) -> None:
        if not online_api.enabled():
            return
        items = (online_api.get_json(NEWS_URL, UA) or {}).get("items") or []
        items = [i for i in items if isinstance(i, dict) and str(i.get("id") or "").isdigit() and i.get("text")]
        if not items:
            return
        newest = max(int(i["id"]) for i in items)
        with self.cfg_lock:
            seen = str(self.cfg.get("news_seen") or "")
        if not seen.isdigit():
            # The first check: what's already there isn't news to this PC.
            self._set_cfg_quietly("news_seen", str(newest))
            return
        fresh = sorted((i for i in items if int(i["id"]) > int(seen)), key=lambda i: int(i["id"]))
        for item in fresh:
            text = " ".join(str(item["text"]).split())
            self._notify("news", "GD Quiet news", text[:240])
        if fresh:
            self._set_cfg_quietly("news_seen", str(newest))

    def _set_cfg_quietly(self, key: str, value: Any) -> None:
        with self.cfg_lock:
            self.cfg[key] = value
        self._save_cfg()

    # ---- bug reports: the staff's answer ----

    def _bug_reports(self) -> list[dict[str, Any]]:
        from config import app_data_dir

        try:
            data = json.loads((app_data_dir() / BUG_REPORTS_FILE).read_text(encoding="utf-8"))
            return [r for r in data if isinstance(r, dict) and r.get("ref") and r.get("token")] if isinstance(data, list) else []
        except Exception:
            return []

    def _save_bug_reports(self, rows: list[dict[str, Any]]) -> None:
        from config import app_data_dir

        try:
            (app_data_dir() / BUG_REPORTS_FILE).write_text(json.dumps(rows[-20:]), encoding="utf-8")
        except OSError as exc:
            log().info("Couldn't keep the bug report: %s", exc)

    def _remember_bug_report(self, ref: str, token: str, report_id: str, summary: str) -> None:
        """A report was sent: kept (its token too) to ask for the staff's answer later."""
        with self._bug_reports_lock:
            rows = self._bug_reports()
            rows.append({"ref": ref, "token": token, "id": report_id, "summary": summary[:120], "at": time.time(), "seen": 0})
            self._save_bug_reports(rows)

    def _check_bug_answers(self) -> None:
        if not online_api.enabled():
            return
        # The asking happens without the lock (up to 20 reports, 10 s each if the helper is slow):
        # sending a new report (_remember_bug_report) waits for it, and mustn't wait for that.
        with self._bug_reports_lock:
            rows = [dict(r) for r in self._bug_reports() if time.time() - float(r.get("at") or 0) < BUG_REPORT_KEEP_S]
        seen: dict[str, int] = {}
        for r in rows:
            if self._closing:
                return
            req = urllib.request.Request(BUG_REPLY_URL.format(ref=r["ref"]),
                                         headers={"Authorization": f"Bearer {r['token']}", "User-Agent": UA})
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    answer = json.loads(resp.read().decode("utf-8"))
            except Exception:
                continue
            at = int(answer.get("replied_at") or 0)
            if answer.get("status") and at and at != int(r.get("seen") or 0):
                seen[r["ref"]] = at
                reply = " ".join(str(answer.get("reply") or "").split())
                self._notify("bug", f"Your bug report: {answer.get('label') or 'answered'}",
                             f"\"{r.get('summary') or 'Your report'}\"" + (f": {reply}" if reply else ""))
        with self._bug_reports_lock:
            # (Merged into the file as it is now: a report sent meanwhile is kept.)
            now_rows = [r for r in self._bug_reports() if time.time() - float(r.get("at") or 0) < BUG_REPORT_KEEP_S]
            for r in now_rows:
                if r["ref"] in seen:
                    r["seen"] = seen[r["ref"]]
            if seen or len(now_rows) != len(self._bug_reports()):
                self._save_bug_reports(now_rows)

    # ---- the Report a bug page: your reports, and answering the staff back ----

    _bug_view: tuple[float, list[dict[str, Any]]] | None = None   # (asked at most once a minute)

    def bug_reports(self) -> dict[str, Any]:
        """Your bug reports sent from this PC (the last 60 days), each with its conversation with the staff."""
        if not online_api.enabled():
            return {"reports": []}
        if self._bug_view is not None and time.monotonic() - self._bug_view[0] < 60:
            return {"reports": self._bug_view[1]}
        with self._bug_reports_lock:
            rows = [dict(r) for r in self._bug_reports() if time.time() - float(r.get("at") or 0) < BUG_REPORT_KEEP_S]
        out = []
        for r in reversed(rows[-10:]):
            answer: dict[str, Any] = {}
            try:
                req = urllib.request.Request(BUG_REPLY_URL.format(ref=r["ref"]), headers={"Authorization": f"Bearer {r['token']}", "User-Agent": UA})
                with urllib.request.urlopen(req, timeout=6) as resp:
                    answer = json.loads(resp.read().decode("utf-8"))
            except Exception:
                pass
            out.append({"ref": r["ref"], "summary": str(r.get("summary") or "Your report"), "at": float(r.get("at") or 0),
                        "label": str(answer.get("label") or ""), "answered": bool(answer.get("status")), "reply": str(answer.get("reply") or ""),
                        "messages": [m for m in answer.get("messages") or [] if isinstance(m, dict)][-20:]})
        self._bug_view = (time.monotonic(), out)
        return {"reports": out}

    def bug_answer_back(self, ref: Any, text: Any) -> dict[str, Any]:
        """Your answer to the staff on one of your reports (they see it in the bug inbox, and it's open again)."""
        text = " ".join(str(text or "").split())[:1500]
        with self._bug_reports_lock:
            row = next((dict(r) for r in self._bug_reports() if r.get("ref") == str(ref or "")), None)
        if row is None:
            return {"ok": False, "message": "That report wasn't found on this PC."}
        if not text:
            return {"ok": False, "message": "Write something first."}
        req = urllib.request.Request(BUG_ANSWER_BACK_URL.format(ref=row["ref"]), data=json.dumps({"text": text}).encode("utf-8"), method="POST",
                                     headers={"Authorization": f"Bearer {row['token']}", "Content-Type": "application/json", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                said = json.loads(exc.read().decode("utf-8")).get("error")
            except Exception:
                said = None
            return {"ok": False, "message": str(said or f"GD Quiet's helper said {exc.code}")}
        except Exception as exc:
            return {"ok": False, "message": f"Couldn't send it: {exc}"}
        self._bug_view = None
        log().info("Bug report: answered the staff back")
        return {"ok": True, "message": "Sent: the staff see it with your report.", **self.bug_reports()}

    # ---- sharing a level beaten ----

    def _community_level_complete(self) -> None:
        """A level beaten from the start: in #completions, if the player turned that on."""
        with self.cfg_lock:
            on = bool(self.cfg.get("share_completions", False))
            profile = dict((self.cfg.get("level_profiles") or {}).get(self._active_level_key or "") or {})
        if not on or not online_api.allowed() or not self.auth.user_id():
            return
        name = str(profile.get("name") or self._active_level_name or "").strip()
        if not name:
            return
        body = {"level": name[:80], "level_id": str(profile.get("level_id") or ""), "difficulty": str(profile.get("difficulty") or ""),
                "stars": profile.get("stars") or 0, "attempts": max(int(profile.get("gd_attempts") or 0), int(profile.get("attempts") or 0))}

        def send() -> None:
            try:
                token = self.auth.access_token()
                if not token:
                    return
                req = urllib.request.Request(SHARE_URL, data=json.dumps(body).encode("utf-8"), method="POST", headers={
                    "Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": UA})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    result = json.loads(resp.read().decode("utf-8"))
                if result.get("posted"):
                    log().info("Shared %s in the GD Quiet Discord", name)
            except Exception as exc:
                log().info("Couldn't share the completion: %s", exc)

        threading.Thread(target=send, daemon=True, name="GDQuiet-Share").start()

    def _apply_leaderboard_setting(self, on: bool) -> None:
        """Show me on the leaderboard: kept with the Discord account, where the bot reads it.
        Signed out (or offline), it's brought in line later (_sync_leaderboard)."""
        # Changed here by you: the account follows it, even if that has to wait (_sync_leaderboard).
        self._set_cfg_quietly("leaderboard_to_save", True)
        if not self.auth.user_id():
            if on:
                self._footer_message = "Sign in with Discord (Settings) to show up on the leaderboard."
            return
        threading.Thread(target=self._sync_leaderboard, kwargs={"tell": True}, daemon=True, name="GDQuiet-Leaderboard").start()

    _leaderboard_failed_at = float("-inf")   # (never: see _community_last)

    def _sync_leaderboard(self, tell: bool = False) -> None:
        """The account and this PC's setting say the same: asked each minute by the community
        loop, cheap when they match. The switch changed on this PC goes to the account (also after
        signing in, or a save that failed). Otherwise the account's own answer counts: a second PC,
        where the switch was never touched, took you off the leaderboard when you signed in."""
        if not self.auth.user_id() or not online_api.allowed():
            return
        with self.cfg_lock:
            want = bool(self.cfg.get("leaderboard_public", False))
            changed_here = bool(self.cfg.get("leaderboard_to_save", False))
        saved = self.auth.account_data("gdquiet_leaderboard")
        if bool(saved) == want:
            if changed_here:
                self._set_cfg_quietly("leaderboard_to_save", False)
            return
        if saved is not None and not changed_here and not tell:
            self._set_cfg_quietly("leaderboard_public", bool(saved))
            log().info("Leaderboard: %s, as the account has it", "shown" if saved else "hidden")
            return
        if not tell and time.monotonic() - self._leaderboard_failed_at < 600:
            return   # (failed a moment ago: not every minute)
        if self.auth.save_account_data("gdquiet_leaderboard", want):
            with self.cfg_lock:
                same = bool(self.cfg.get("leaderboard_public", False)) == want
            if same:   # (not switched again meanwhile)
                self._set_cfg_quietly("leaderboard_to_save", False)
            log().info("Leaderboard: %s", "shown" if want else "hidden")
        else:
            self._leaderboard_failed_at = time.monotonic()
            log().info("Leaderboard: couldn't save it with the account (tried again later)")
            if tell:
                self._footer_message = "Couldn't save the leaderboard setting with your Discord account. GD Quiet tries again later."

    # ---- Beta Testers: "Works on my PC" ----

    def addon_test(self, addon_id: Any, works: Any, note: Any = "") -> dict[str, Any]:
        """A Beta Tester's answer on a beta add-on (works on this PC or not), for #beta-feedback."""
        if not isinstance(addon_id, str) or not addon_id.isidentifier() or not isinstance(works, bool):
            return self.get_addon_store()
        status = self._discord_status()
        token = self.auth.access_token() if (status.get("beta_tester") or status.get("staff")) else None
        if not token:
            self._addon_message = "Testing is for Beta Testers in the GD Quiet Discord, signed in here with Discord."
            return self.get_addon_store()
        from app_addons import catalog

        latest = catalog(self._addon_releases()).get(addon_id) or {}
        body = {"addon": addon_id, "name": str(latest.get("name") or addon_id), "works": works,
                "version": self._installed_addons().get(addon_id, "") or str(latest.get("version") or ""),
                "note": str(note or "")[:500], "pc": {"windows": windows_version(), "app": APP_VERSION}}
        req = urllib.request.Request(TEST_URL, data=json.dumps(body).encode("utf-8"), method="POST", headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                result = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            self._addon_message = f"Couldn't send your test result: {exc}"
            return self.get_addon_store()
        if isinstance(result.get("tests"), dict) and isinstance(self._addon_confidence, dict):
            self._addon_confidence = {**self._addon_confidence, "tests": result["tests"]}
        self._addon_message = "Thanks! Your result is in the GD Quiet Discord's #beta-feedback."
        log().info("Add-ons: tested %s: %s", addon_id, "works" if works else "doesn't work")
        return self.get_addon_store()
