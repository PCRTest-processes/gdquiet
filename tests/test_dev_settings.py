"""The Staff tab (app_staff.py): by the role in the GD Quiet Discord, Staff see the Staff home and its
Bugs sub-tab, the Developer role sees Developer too, the creator sees Creator tools. There's no
setting for any of it on this PC (developer settings used to be switched on by right-clicking
Settings)."""

from __future__ import annotations

import io
import json
import re
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import app_dev  # noqa: E402
import app_staff  # noqa: E402
import config  # noqa: E402
import online_api  # noqa: E402
from diagnostics import log  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "app" / "ui"


class Resp:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.data).encode()


class StaffAccessTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, obs_ws_password_enc="secret-blob", deck_token="tok", rules_webhook_enc="")
        self.web_ui, self.app, self.done = make_app(cfg)
        self.addCleanup(self.done)
        self.api = self.web_ui.WebApi(self.app)
        self.status: dict = {}
        self.owner = False
        for p in (patch.object(self.app, "_discord_status", side_effect=lambda: dict(self.status)),
                  patch.object(self.app, "_is_owner", side_effect=lambda: self.owner),
                  patch.object(self.app.auth, "user_id", return_value="uuid-1")):
            p.start()
            self.addCleanup(p.stop)

    def test_no_setting_any_more(self) -> None:
        self.assertNotIn("dev_settings", config.DEFAULT_CONFIG)
        self.api.set_setting("dev_settings", True)
        self.assertFalse(self.api.get_dev_info()["ok"], "a setting can't open it: only the role")

    def test_each_role_sees_its_parts_and_the_ones_below(self) -> None:
        no = {"staff": False, "developer": False, "owner": False, "status": False}
        self.assertEqual(self.app._staff_access(), no)
        self.status = {"member": True, "staff": True}
        self.assertEqual(self.app._staff_access(), {**no, "staff": True})
        self.status = {"member": True, "developer": True}
        self.assertEqual(self.app._staff_access(), {**no, "staff": True, "developer": True}, "Developer shows Staff too")
        self.status = {"member": True, "admin": True}
        self.assertEqual(self.app._staff_access(), {**no, "staff": True, "status": True}, "an Administrator: the Status page, as the helper allows")
        self.status, self.owner = {}, True
        self.assertEqual(self.app._staff_access(), {**no, "staff": True, "developer": True, "owner": True},
                         "the creator's account: Developer and Creator tools (the Status page goes by the helper's check)")
        self.assertEqual(self.api.get_state()["staff"]["owner"], True)

    def test_the_developer_tab_by_role_without_secrets(self) -> None:
        self.assertFalse(self.api.get_dev_info()["ok"])
        self.status = {"member": True, "staff": True}
        self.assertFalse(self.api.get_dev_info()["ok"], "Staff alone don't see Developer")
        self.status = {"member": True, "staff": True, "developer": True}
        log().info("dev tab test line")
        info = self.api.get_dev_info()
        self.assertTrue(info["ok"])
        self.assertTrue(any("dev tab test line" in line for line in info["log"]))
        shown = json.loads(info["settings"])
        self.assertEqual(shown["obs_ws_password_enc"], "(hidden)")
        self.assertEqual(shown["deck_token"], "(hidden)")
        self.assertNotIn("secret-blob", info["settings"])

    def test_inspect_is_for_the_account_the_role_was_seen_on(self) -> None:
        self.assertFalse(app_dev.dev_inspect_on({"dev_role_for": "uuid-1", "dev_inspect": True}, ""))
        self.assertFalse(app_dev.dev_inspect_on({"dev_role_for": "uuid-1", "dev_inspect": False}, "uuid-1"))
        self.assertFalse(app_dev.dev_inspect_on({"dev_role_for": "uuid-2", "dev_inspect": True}, "uuid-1"))
        self.assertTrue(app_dev.dev_inspect_on({"dev_role_for": "uuid-1", "dev_inspect": True}, "uuid-1"))
        self.status = {"member": True, "developer": True}
        self.app._staff_access()
        self.assertEqual(self.app.cfg["dev_role_for"], "uuid-1", "remembered for the next start")
        self.status = {}
        self.app._staff_access()
        self.assertEqual(self.app.cfg["dev_role_for"], "uuid-1", "not known yet (offline): kept")
        self.status = {"member": True}
        self.app._staff_access()
        self.assertEqual(self.app.cfg["dev_role_for"], "", "the role is gone: so is Inspect")


class StaffBugsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, self.done = make_app()
        self.addCleanup(self.done)
        self.sent = []
        self.answer: object = {"bugs": [], "answers": []}
        for p in (patch.object(self.app, "_discord_status", return_value={"member": True, "staff": True}),
                  patch.object(self.app, "_is_owner", return_value=False),
                  patch.object(online_api, "allowed", return_value=True),
                  patch.object(self.app.auth, "user_id", return_value="uuid-1"), patch.object(self.app.auth, "access_token", return_value="tok"),
                  patch.object(app_staff.urllib.request, "urlopen", side_effect=self.urlopen)):
            p.start()
            self.addCleanup(p.stop)

    def urlopen(self, req, timeout=15):
        self.sent.append((req.get_method(), req.full_url, json.loads(req.data) if req.data else None, req.headers.get("Authorization")))
        if isinstance(self.answer, Exception):
            raise self.answer
        return Resp(self.answer)

    def test_the_bug_list(self) -> None:
        self.answer = {"bugs": [{"id": "x", "summary": "Mutes late"}], "answers": [{"id": "fixed", "label": "Fixed"}]}
        res = self.app.staff_bugs()
        self.assertEqual((res["ok"], len(res["bugs"])), (True, 1))
        self.assertEqual(self.sent[-1][1], app_staff.STAFF_BUGS_URL)
        self.assertEqual(self.sent[-1][3], "Bearer tok")
        self.assertEqual(self.app._staff_state()["open_bugs"], 1, "the Staff home shows how many are open")
        self.app.staff_bugs(True)
        self.assertEqual(self.sent[-1][1], app_staff.STAFF_BUGS_URL + "?show=all")

    def test_answering_one(self) -> None:
        bid = "11111111-2222-4333-8444-555555555555"
        self.answer = {"ok": True, "dm": True}
        res = self.app.staff_bug_answer(bid, "info", "Which mute %?")
        self.assertEqual(res["message"], "Answered. The player sees it in GD Quiet and by DM.")
        self.assertEqual(self.sent[-1][1:3], (app_staff.STAFF_ANSWER_URL.format(id=bid), {"status": "info", "text": "Which mute %?"}))
        self.assertFalse(self.app.staff_bug_answer("../x", "info", "x")["ok"])
        self.assertFalse(self.app.staff_bug_answer(bid, "maybe", "x")["ok"])
        self.answer = urllib.error.HTTPError("u", 400, "no", {}, io.BytesIO(b'{"error":"Say a few words for the player."}'))
        self.assertEqual(self.app.staff_bug_answer(bid, "info", "")["message"], "Say a few words for the player.")

    def test_applications(self) -> None:
        self.answer = {"apps": [{"id": "aaaa1111bbbb2222", "kind": "beta", "can_decide": True}], "admin": False}
        res = self.app.staff_applications()
        self.assertEqual((res["ok"], res["admin"], len(res["apps"])), (True, False, 1))
        self.assertEqual(self.sent[-1][1], app_staff.STAFF_APPS_URL)
        self.answer = {"ok": True}
        self.assertIn("Approved", self.app.staff_decide("aaaa1111bbbb2222", True)["message"])
        self.assertEqual(self.sent[-1][1:3], (app_staff.STAFF_DECIDE_URL.format(id="aaaa1111bbbb2222"), {"approve": True}))
        self.assertFalse(self.app.staff_decide("../x", True)["ok"])
        self.assertFalse(self.app.staff_decide("aaaa1111bbbb2222", "yes")["ok"])

    def test_beta_testing_overview(self) -> None:
        import app_addons

        releases = [{"tag_name": "v1.0.0-savebackup", "assets": [], "body": "<!-- gdquiet-addon " + json.dumps(
            {"id": "savebackup", "name": "Save backup", "beta": True, "beta_reason": "Untested", "progress": {"reviewed": True}}) + " -->"}]
        with patch.object(self.app, "_addon_releases", return_value=releases), \
                patch.object(app_addons, "catalog", return_value={"savebackup": {"name": "Save backup", "version": "1.0.0", "beta": True,
                                                                                 "beta_reason": "Untested", "progress": {"reviewed": True}}}):
            self.app._addon_confidence = {"needed": 3, "addons": {"savebackup": {"total": 1}},
                                          "tests": {"savebackup": {"works": 3, "broken": 1, "needed": 3}}}
            res = self.app.staff_tests()
        row = res["addons"][0]
        self.assertEqual((row["name"], row["works"], row["broken"], row["confidence"]), ("Save backup", 3, 1, 1))
        self.assertTrue(next(st for st in row["steps"] if st["id"] == "tested")["done"], "enough testers: the Tested step is done")

    def test_the_status_page_is_for_the_developer_role(self) -> None:
        res = self.app.staff_status()
        self.assertFalse(res["ok"])
        self.assertIn("Administrators", res["message"])
        self.assertEqual(self.sent, [], "Staff alone: nothing asked")
        with patch.object(self.app, "_discord_status", return_value={"member": True, "staff": True, "developer": True}):
            self.assertFalse(self.app.staff_status()["ok"], "the Developer role alone isn't enough")
        with patch.object(self.app, "_discord_status", return_value={"member": True, "staff": True, "admin": True}):
            self.answer = {"configured": True, "components": [{"id": "c1", "name": "Windows app"}], "incidents": []}
            self.assertTrue(self.app.staff_status()["ok"])
            self.answer = {"ok": True, "id": "inc1"}
            res = self.app.staff_incident({"name": "Updates fail", "message": "Some can't update", "status": "INVESTIGATING",
                                           "impact": "PARTIALOUTAGE", "components": ["c1"], "notify": False})
            self.assertTrue(res["ok"], res)
            self.assertEqual(self.sent[-1][1], app_staff.INCIDENT_URL)
            self.assertEqual(self.sent[-1][2]["statuses"], [{"id": "c1", "status": "PARTIALOUTAGE"}])
            self.app.staff_incident({"id": "inc1", "message": "Cause found", "status": "IDENTIFIED", "impact": "DEGRADEDPERFORMANCE", "components": ["c1"]})
            self.assertEqual(self.sent[-1][2]["statuses"], [], "an update keeps each part as it is (a major outage stays one)")
            self.app.staff_incident({"id": "inc1", "message": "Fixed in 8.6.1", "status": "RESOLVED", "components": ["c1"]})
            self.assertEqual(self.sent[-1][1], app_staff.INCIDENT_UPDATE_URL.format(id="inc1"))
            self.assertEqual(self.sent[-1][2]["statuses"], [{"id": "c1", "status": "OPERATIONAL"}], "resolved: the parts back to working")
            self.assertFalse(self.app.staff_incident({"name": "x", "message": "", "status": "INVESTIGATING"})["ok"])
            self.assertFalse(self.app.staff_incident({"name": "x", "message": "y", "status": "MAYBE"})["ok"])
            self.assertFalse(self.app.staff_flag("windows-app", "broken")["ok"])

    def test_not_staff_nothing_is_asked(self) -> None:
        with patch.object(self.app, "_discord_status", return_value={"member": True}):
            res = self.app.staff_bugs()
        self.assertFalse(res["ok"])
        self.assertEqual(self.sent, [])


class StaffPageTests(unittest.TestCase):
    html = (UI / "index.html").read_text(encoding="utf-8")
    js = (UI / "app-dev.js").read_text(encoding="utf-8")

    def test_the_staff_tab_holds_bugs_developer_and_creator_tools(self) -> None:
        nav = self.html[self.html.index("<nav>"):self.html.index("</nav>")]
        for page in ("staffbugs", "staffapps", "stafftests", "staffstatus", "dev", "staffconsole", "owner"):
            self.assertRegex(nav, rf'<button[^>]*data-page="{page}"[^>]*data-parent="staff"[^>]*\bhidden\b')
        self.assertRegex(nav, r'<button[^>]*data-page="staff"[^>]*\bhidden\b')
        for view in ("view-staff", "view-staffbugs", "view-staffapps", "view-stafftests", "view-staffstatus", "view-dev", "view-staffconsole", "view-owner"):
            self.assertIn(f'id="{view}"', self.html)
        nav_js = (UI / "app-nav.js").read_text(encoding="utf-8")
        self.assertIn('staff: ["staffbugs", "staffapps", "stafftests", "staffstatus", "dev", "staffconsole", "owner"]', nav_js)
        self.assertIn('settings: ["recording", "messages", "preload", "winter", "watcher", "backup", "report", "console"]', nav_js)
        its_button = nav[nav.index('data-page="staffconsole"'):].split("</button>")[0]
        self.assertIn("<span>Staff console</span>", its_button, "not to be taken for everyone's Console")

    def test_no_right_click_switch_any_more(self) -> None:
        self.assertNotIn('"contextmenu"', self.js)
        self.assertNotIn('id="nav-ctx"', self.html)
        self.assertNotIn("dev_settings", self.js)
        self.assertNotIn('id="dev-off"', self.html)

    def test_scripts_are_loaded_and_started(self) -> None:
        for name in ("app-dev.js", "app-staff.js", "app-nav.js"):
            self.assertIn(f'<script src="{name}"></script>', self.html)
        start = (UI / "app-start.js").read_text(encoding="utf-8")
        self.assertIn("devBind();", start)
        self.assertIn("staffBind();", start)

    def test_staff_tabs_are_not_in_the_sidebar_hide_list_or_settings_search(self) -> None:
        state_js = (UI / "app-state.js").read_text(encoding="utf-8")
        self.assertIn("!NAV_SETTINGS_PARTS.includes(b.dataset.page)", state_js)
        look = (UI / "app-look.js").read_text(encoding="utf-8")
        self.assertIn("!NAV_GROUPS.settings.includes(page)", look, "a Staff page's rows aren't found by searching Settings")


if __name__ == "__main__":
    unittest.main()
