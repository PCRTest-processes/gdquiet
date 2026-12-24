"""GD Quiet: the Staff tab, for the GD Quiet Discord's staff (their roles there decide it, nothing on
this PC does):

  Staff (and up)      the Staff tab: who you are there, the open bug reports, links to the staff
                      channels; and its Bugs sub-tab: every bug report staff may read (the title,
                      what happened, steps, how often, the version), answered from here with Fixed,
                      Need more info or Can't reproduce, the same as the buttons in #bug-inbox
  Developer (and up)  the Developer sub-tab (app_dev.py)
  the creator         Creator tools (app_owner.py)

GD Quiet's helper checks the role again for each request (cloudflare/src/community.js).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any

import online_api
from app_helpers import AppPart
from diagnostics import log
from updater import APP_VERSION

STAFF_BUGS_URL = f"{online_api.API_BASE}/v1/staff/bugs"
STAFF_ANSWER_URL = f"{online_api.API_BASE}/v1/staff/bugs/{{id}}/answer"
UA = f"GDQuiet/{APP_VERSION}"
ANSWERS = ("fixed", "info", "norepro")


class StaffMixin(AppPart):
    _staff_open_bugs: int | None = None    # (how many are open, from the last look: for the Staff home)

    def _staff_access(self) -> dict[str, bool]:
        """Which parts of the Staff tab show: by the roles in the GD Quiet Discord (a higher one
        shows the lower ones' parts too), and the creator's own account."""
        status = self._discord_status()
        owner = bool(self._is_owner())
        developer = bool(status.get("developer")) or owner
        staff = bool(status.get("staff")) or developer
        # (Remembered for Inspect, which is read as GD Quiet opens: app_dev.dev_inspect_on.)
        account = self.auth.user_id() or ""
        with self.cfg_lock:
            kept = str(self.cfg.get("dev_role_for") or "")
        want = account if developer else ("" if status or owner or not account else kept)
        if want != kept:
            self._set_cfg_quietly("dev_role_for", want)
        return {"staff": staff, "developer": developer, "owner": owner}

    def _staff_call(self, url: str, body: Any = None) -> dict[str, Any]:
        if not self._staff_access()["staff"]:
            raise RuntimeError("The Staff tab is for staff in the GD Quiet Discord.")
        if not online_api.allowed():
            raise RuntimeError("GD Quiet's online helper is switched off (Settings).")
        token = self.auth.access_token()
        if not token:
            raise RuntimeError("Sign in with Discord again (Settings › Discord account).")
        headers = {"Authorization": f"Bearer {token}", "User-Agent": UA}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            try:
                said = json.loads(exc.read().decode("utf-8")).get("error")
            except Exception:
                said = None
            raise RuntimeError(str(said or f"GD Quiet's helper said {exc.code}")) from exc

    def staff_bugs(self, show_all: Any = False) -> dict[str, Any]:
        """The bug reports (open ones, or all with show_all)."""
        try:
            data = self._staff_call(STAFF_BUGS_URL + ("?show=all" if show_all is True else ""))
        except Exception as exc:
            return {"ok": False, "message": str(exc), "bugs": [], "answers": []}
        bugs = [b for b in data.get("bugs") or [] if isinstance(b, dict)]
        if show_all is not True:
            self._staff_open_bugs = len(bugs)
        return {"ok": True, "message": "", "bugs": bugs, "answers": data.get("answers") or [], "at": time.time()}

    def staff_bug_answer(self, bug_id: Any, status: Any, text: Any = "") -> dict[str, Any]:
        """Answer a bug report: the player sees it in GD Quiet (and by DM if they were signed in)."""
        bid, status, text = str(bug_id or ""), str(status or ""), str(text or "").strip()[:800]
        if len(bid) != 36 or any(c not in "0123456789abcdef-" for c in bid) or status not in ANSWERS:
            return {"ok": False, "message": "That answer didn't make sense."}
        try:
            result = self._staff_call(STAFF_ANSWER_URL.format(id=bid), {"status": status, "text": text})
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
        log().info("Staff: answered a bug report (%s)", status)
        return {"ok": True, "message": "Answered. The player sees it in GD Quiet" + (" and by DM." if result.get("dm") else ".")}

    def _staff_state(self) -> dict[str, Any]:
        access = self._staff_access()
        return {**access, "open_bugs": self._staff_open_bugs if access["staff"] else None}
