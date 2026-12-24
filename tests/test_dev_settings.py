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
        self.assertEqual(self.app._staff_access(), {"staff": False, "developer": False, "owner": False})
        self.status = {"member": True, "staff": True}
        self.assertEqual(self.app._staff_access(), {"staff": True, "developer": False, "owner": False})
        self.status = {"member": True, "developer": True}
        self.assertEqual(self.app._staff_access(), {"staff": True, "developer": True, "owner": False}, "Developer shows Staff too")
        self.status, self.owner = {}, True
        self.assertEqual(self.app._staff_access(), {"staff": True, "developer": True, "owner": True}, "the creator sees all of it")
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
        for page in ("staffbugs", "dev", "owner"):
            self.assertRegex(nav, rf'<button[^>]*data-page="{page}"[^>]*data-parent="staff"[^>]*\bhidden\b')
        self.assertRegex(nav, r'<button[^>]*data-page="staff"[^>]*\bhidden\b')
        for view in ("view-staff", "view-staffbugs", "view-dev", "view-owner"):
            self.assertIn(f'id="{view}"', self.html)
        nav_js = (UI / "app-nav.js").read_text(encoding="utf-8")
        self.assertIn('staff: ["staffbugs", "dev", "owner"]', nav_js)
        self.assertIn('settings: ["recording", "backup", "report"]', nav_js)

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
