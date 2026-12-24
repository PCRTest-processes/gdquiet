"""GD Quiet: the Staff tab, for the GD Quiet Discord's staff (their roles there decide it, nothing on
this PC does):

  Staff (and up)      the Staff tab: who you are there, the open bug reports; Bugs: every bug report
                      staff may read (the title, what happened, steps, how often, the version, and
                      the conversation with the player), answered from here with Fixed, Need more
                      info or Can't reproduce, the same as the buttons in #bug-inbox; Applications:
                      Staff and Beta Tester applications, approved or denied as in #applications
                      (Staff ones only by an Administrator); Beta testing: each beta add-on's tests
                      and confidence, and what it still needs to leave beta
  Developer (and up)  the Developer sub-tab (app_dev.py)
  Administrator       Status page: the public status page's incidents and parts' flags, posted and
                      updated from here (an Administrator of the server or its owner, as GD Quiet's
                      helper checks: a role's name alone could be made by anyone who manages roles)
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
STAFF_APPS_URL = f"{online_api.API_BASE}/v1/staff/applications"
STAFF_DECIDE_URL = f"{online_api.API_BASE}/v1/staff/applications/{{id}}/decide"
STATUS_URL = f"{online_api.API_BASE}/v1/admin/status"
INSTATUS_URL = f"{online_api.API_BASE}/v1/admin/instatus"
INCIDENT_URL = f"{online_api.API_BASE}/v1/admin/instatus/incident"
INCIDENT_UPDATE_URL = f"{online_api.API_BASE}/v1/admin/instatus/incident/{{id}}/update"
INCIDENT_STATUSES = ("INVESTIGATING", "IDENTIFIED", "MONITORING", "RESOLVED")
IMPACTS = ("OPERATIONAL", "DEGRADEDPERFORMANCE", "PARTIALOUTAGE", "MAJOROUTAGE", "UNDERMAINTENANCE")
FLAGS = ("working", "problems", "down")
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
        staff = bool(status.get("staff")) or developer or bool(status.get("admin"))
        # The status page: what GD Quiet's helper allows (an Administrator there, or its owner).
        status_page = bool(status.get("admin"))
        # (Remembered for Inspect, which is read as GD Quiet opens: app_dev.dev_inspect_on.)
        account = self.auth.user_id() or ""
        with self.cfg_lock:
            kept = str(self.cfg.get("dev_role_for") or "")
        want = account if developer else ("" if status or owner or not account else kept)
        if want != kept:
            self._set_cfg_quietly("dev_role_for", want)
        return {"staff": staff, "developer": developer, "owner": owner, "status": status_page}

    def _staff_call(self, url: str, body: Any = None, need: str = "staff") -> dict[str, Any]:
        if not self._staff_access()[need]:
            raise RuntimeError("That's for Administrators of the GD Quiet Discord." if need == "status"
                               else "The Staff tab is for staff in the GD Quiet Discord.")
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

    # ---- applications ----

    def staff_applications(self, show_all: Any = False) -> dict[str, Any]:
        try:
            data = self._staff_call(STAFF_APPS_URL + ("?show=all" if show_all is True else ""))
        except Exception as exc:
            return {"ok": False, "message": str(exc), "apps": []}
        return {"ok": True, "message": "", "apps": [a for a in data.get("apps") or [] if isinstance(a, dict)], "admin": bool(data.get("admin"))}

    def staff_decide(self, app_id: Any, approve: Any) -> dict[str, Any]:
        aid = str(app_id or "")
        if not (8 <= len(aid) <= 40 and aid.isalnum()) or not isinstance(approve, bool):
            return {"ok": False, "message": "That didn't make sense."}
        try:
            self._staff_call(STAFF_DECIDE_URL.format(id=aid), {"approve": approve})
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
        log().info("Staff: %s an application", "approved" if approve else "denied")
        return {"ok": True, "message": "Approved: they get the role and a message." if approve else "Denied: they're told, and can apply again in 7 days."}

    # ---- beta testing ----

    def staff_tests(self) -> dict[str, Any]:
        """Each beta add-on: Beta Testers' "works on my PC", the staff's confidence, the steps left."""
        if not self._staff_access()["staff"]:
            return {"ok": False, "message": "The Staff tab is for staff in the GD Quiet Discord.", "addons": []}
        from app_addons import beta_steps, catalog

        found = catalog(self._addon_releases())
        loading = self._addon_confidence is None
        # (Fetched in the background and kept fresh, as on the Add-ons tab.)
        confidence = self._addons_confidence()
        needed = int(confidence.get("needed") or 3)
        rows = []
        for addon_id, latest in sorted(found.items(), key=lambda kv: str(kv[1].get("name") or kv[0]).lower()):
            if not latest.get("beta"):
                continue
            votes = (confidence.get("addons") or {}).get(addon_id) or {}
            tested = (confidence.get("tests") or {}).get(addon_id) or {}
            progress = dict(latest.get("progress") or {})
            if int(tested.get("works") or 0) >= int(tested.get("needed") or 3):
                progress["tested"] = True
            total = int(votes.get("total") or 0)
            steps, step = beta_steps(True, True, progress, total, needed)
            rows.append({"id": addon_id, "name": str(latest.get("name") or addon_id), "version": str(latest.get("version") or ""),
                         "reason": str(latest.get("beta_reason") or ""), "steps": steps, "step": step,
                         "works": int(tested.get("works") or 0), "broken": int(tested.get("broken") or 0),
                         "tests_needed": int(tested.get("needed") or 3), "confidence": total, "confidence_needed": needed})
        return {"ok": True, "message": "Loading the tests... press Refresh in a moment." if loading else "" if rows else "No beta add-ons right now.",
                "addons": rows}

    # ---- the status page (Developer) ----

    def staff_status(self) -> dict[str, Any]:
        """The status page's parts and incidents, and GD Quiet's own flags for each part."""
        try:
            page = self._staff_call(INSTATUS_URL, need="status")
            flags = self._staff_call(STATUS_URL, need="status")
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
        return {"ok": True, "message": page.get("error") or "", "configured": bool(page.get("configured", True)),
                "components": page.get("components") or [], "incidents": page.get("incidents") or [],
                "flags": flags.get("components") or []}

    def staff_incident(self, form: Any) -> dict[str, Any]:
        """A new incident on the public status page, or an update to one (form["id"])."""
        f = form if isinstance(form, dict) else {}
        status = str(f.get("status") or "")
        impact = str(f.get("impact") or "")
        parts = [str(p)[:60] for p in (f.get("components") or []) if isinstance(p, str)][:20]
        incident = str(f.get("id") or "")
        if incident and status != "RESOLVED":
            parts = []   # (an update keeps each part as it is: only resolving puts them back to working)
        body = {"name": str(f.get("name") or "").strip()[:120], "message": str(f.get("message") or "").strip()[:2000],
                "status": status, "notify": f.get("notify") is True,
                "statuses": [{"id": p, "status": "OPERATIONAL" if status == "RESOLVED" else impact} for p in parts]}
        if status not in INCIDENT_STATUSES or (status != "RESOLVED" and parts and impact not in IMPACTS):
            return {"ok": False, "message": "Pick a status, and how bad it is for the parts it affects."}
        if not body["message"] or (not incident and not body["name"]):
            return {"ok": False, "message": "A title (for a new incident) and a message for players are needed."}
        if incident and not incident.replace("-", "").replace("_", "").isalnum():
            return {"ok": False, "message": "That incident wasn't found."}
        try:
            self._staff_call(INCIDENT_UPDATE_URL.format(id=incident) if incident else INCIDENT_URL, body, need="status")
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
        log().info("Staff: status page %s (%s)", "updated" if incident else "incident posted", status)
        return {"ok": True, "message": "Posted on the status page, and in the GD Quiet Discord's status channel."}

    def staff_flag(self, component: Any, status: Any, message: Any = "") -> dict[str, Any]:
        """GD Quiet's own flag for a part (working, problems, down): the status message in the
        server, and the part's health check (down makes the status page's monitor say down too)."""
        if str(status or "") not in FLAGS:
            return {"ok": False, "message": "Working, problems or down?"}
        try:
            self._staff_call(STATUS_URL, {"component": str(component or "")[:40], "status": str(status),
                                          "message": str(message or "").strip()[:300]}, need="status")
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
        return {"ok": True, "message": "Saved."}

    def _staff_state(self) -> dict[str, Any]:
        access = self._staff_access()
        return {**access, "open_bugs": self._staff_open_bugs if access["staff"] else None}
