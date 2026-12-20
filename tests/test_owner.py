"""Settings > Creator tools: only for the developer's Discord account, with nothing secret in
GD Quiet (the admin key is read from the developer's own file, and only sent to the helper)."""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import app_owner  # noqa: E402

KEY = "test-admin-key-not-real-0123456789"


def account(username: str) -> dict:
    return {"configured": True, "status": "signed_in", "message": "", "user": {"username": username, "display_name": username}}


def fake_get_json(asked: list):
    def get(url, headers=None, timeout=0):
        asked.append((url, dict(headers or {})))
        if url.endswith("/health"):
            return {"ok": True, "latest": "v9.0.1", "checks": {"database": "ok"}}
        if url.endswith("/v1/status"):
            return {"flagged": [], "incidents": []}
        if "/v1/releases" in url:
            return [
                {"tag_name": "v9.0.2-beta.1", "prerelease": True, "published_at": "2026-12-20T18:00:00Z",
                 "assets": [{"name": "GDQuiet-Beta-9.0.1.zip"}, {"name": "GDQuiet-Setup.exe", "digest": "sha256:abcdef0123456789"}]},
                {"tag_name": "v9.0.1", "prerelease": False, "published_at": "2026-12-20T17:00:00Z",
                 "assets": [{"name": "GDQuiet-App.zip"}, {"name": "GDQuiet-Patch-9.0.0.zip"}, {"name": "GDQuiet-Setup.exe"}]},
            ]
        if url.endswith("/actions/runs?per_page=8"):
            return {"workflow_runs": [{"name": "Tests", "status": "completed", "conclusion": "success",
                                       "html_url": "https://github.com/PCRTest-processes/gdquiet/actions/runs/1"}]}
        if "/pulls" in url:
            return [{"number": 7, "title": "Bump av", "user": {"login": "dependabot[bot]"}, "html_url": "x"}]
        if url.endswith("/v1/admin/summary"):
            return {"totals": {"installs_7d": 12, "reports_7d": 2}, "reports": [{"id": "abcd1234", "kind": "crash"}] * 15,
                    "versions": [], "daily": [1] * 30}
        return {"open_issues_count": 3, "stargazers_count": 5, "forks_count": 0, "full_name": "x"}
    return get


class OwnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        self.home = Path(tempfile.mkdtemp())
        patcher = patch.dict(os.environ, {"USERPROFILE": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app._owner_cache = None

    def sign_in(self, username: str) -> None:
        p = patch.object(self.app.auth, "to_state", return_value=account(username))
        p.start()
        self.addCleanup(p.stop)

    def test_only_the_developers_account_sees_it(self) -> None:
        self.assertFalse(self.app.get_state(False, True)["owner"])          # signed out
        self.assertEqual(self.api.get_owner_info(), {"owner": False})
        self.sign_in("someone_else")
        self.assertFalse(self.app.get_state(False, True)["owner"])
        with patch.object(app_owner.webbrowser, "open") as opened:
            self.assertFalse(self.api.owner_open("repo"))
        opened.assert_not_called()

    def test_the_developer_gets_everything_and_the_key_stays_out_of_it(self) -> None:
        self.sign_in("CousKody")                                               # (any capitals)
        (self.home / ".gdquiet-admin-key").write_text(f"  {KEY}\n", encoding="utf-8")
        asked: list = []
        with patch.object(app_owner, "get_json", fake_get_json(asked)):
            info = self.api.get_owner_info(True)
            again = self.api.get_owner_info(False)                             # cached: not asked again
        self.assertTrue(self.app.get_state(False, True)["owner"])
        self.assertTrue(info["owner"])
        self.assertEqual(info["local"]["version"], self.web_ui.APP_VERSION)
        self.assertTrue(info["local"]["admin_key"])
        self.assertEqual([r["tag"] for r in info["releases"]], ["v9.0.2-beta.1", "v9.0.1"])
        self.assertEqual((info["releases"][0]["has_app"], info["releases"][0]["beta_pack"]), (False, "GDQuiet-Beta-9.0.1.zip"))
        self.assertEqual(info["releases"][1]["patches"], ["GDQuiet-Patch-9.0.0.zip"])
        self.assertEqual(info["runs"][0]["conclusion"], "success")
        self.assertEqual(info["repo"]["open_issues_count"], 3)
        self.assertEqual(info["admin"]["totals"]["installs_7d"], 12)
        self.assertEqual(len(info["admin"]["reports"]), 10)                   # only what the tab shows
        self.assertNotIn("daily", info["admin"])
        self.assertEqual(again["releases"], info["releases"])
        self.assertEqual(len(asked), 7)                                        # one fetch, seven requests
        sent_key = [h for url, h in asked if h.get("Authorization")]
        self.assertEqual(sent_key, [{"Authorization": f"Bearer {KEY}"}])
        self.assertTrue(all(url.startswith(app_owner.API_BASE) for url, h in asked if h.get("Authorization")))
        self.assertNotIn(KEY, repr(info))                                      # never handed to the page
        self.assertNotIn(KEY, repr(self.app.get_state(False, False)))

    def test_without_the_key_file_no_reports_are_asked_for(self) -> None:
        self.sign_in("couskody")
        asked: list = []
        with patch.object(app_owner, "get_json", fake_get_json(asked)):
            info = self.api.get_owner_info(True)
        self.assertFalse(info["local"]["admin_key"])
        self.assertNotIn("admin", info)
        self.assertFalse(any("admin" in url for url, _h in asked))

    def test_one_failing_part_doesnt_stop_the_rest(self) -> None:
        self.sign_in("couskody")
        get = fake_get_json([])

        def flaky(url, headers=None, timeout=0):
            if "api.github.com" in url:
                raise RuntimeError("HTTP 403")
            return get(url, headers, timeout)

        with patch.object(app_owner, "get_json", flaky):
            info = self.api.get_owner_info(True)
        self.assertEqual(info["runs"], {"error": "HTTP 403"})
        self.assertTrue(info["health"]["ok"])

    def test_only_its_own_links_and_folders_open(self) -> None:
        self.sign_in("couskody")
        with patch.object(app_owner.webbrowser, "open") as opened, patch.object(app_owner.os, "startfile", create=True) as started:
            self.assertTrue(self.api.owner_open("actions"))
            self.assertTrue(self.api.owner_open("https://github.com/PCRTest-processes/gdquiet/releases/tag/v9.0.1"))
            self.assertFalse(self.api.owner_open("https://example.com/download.exe"))
            self.assertFalse(self.api.owner_open("https://github.com/someone/else"))
            self.assertFalse(self.api.owner_open("C:\\Windows\\System32\\cmd.exe"))
            self.assertTrue(self.api.owner_open("data"))                       # GD Quiet's settings folder
        self.assertEqual([c.args[0] for c in opened.call_args_list],
                         [app_owner.OWNER_LINKS["actions"], "https://github.com/PCRTest-processes/gdquiet/releases/tag/v9.0.1"])
        self.assertEqual(len(started.call_args_list), 1)

    def test_install_a_released_version(self) -> None:
        self.sign_in("couskody")
        with patch.object(app_owner, "get_json", fake_get_json([])):
            self.api.get_owner_info(True)
        with patch.object(self.app, "_restart_for_packs") as restart, \
                patch.object(app_owner, "launcher_path", return_value=Path("C:/x/GDQuiet.exe")):
            self.api.owner_install("v9.0.2-beta.1")                           # only a beta pack: not from here
            restart.assert_not_called()
            self.assertIn("Beta updates", self.app._footer_message)
            self.api.owner_install("v9.0.1")
        restart.assert_called_once()
        self.assertEqual(restart.call_args.kwargs["target_tag"], "v9.0.1")


class OwnerPageTests(unittest.TestCase):
    def test_the_tab_is_hidden_until_the_app_says_so_and_stays_english(self) -> None:
        html = (APP_DIR / "ui" / "index.html").read_text(encoding="utf-8")
        nav = re.search(r'<button[^>]*id="nav-owner"[^>]*>', html).group(0)
        self.assertIn("hidden", nav)
        self.assertIn("data-no-i18n", nav)
        self.assertRegex(html, r'<section class="view" id="view-owner" data-no-i18n>')
        js = (APP_DIR / "ui" / "app-owner.js").read_text(encoding="utf-8")
        for ident in re.findall(r'\$\("([a-z0-9-]+)"\)', js):
            self.assertIn(f'id="{ident}"', html, ident)
        for kind in re.findall(r'data-own-open="([a-z_]+)"', html):
            self.assertTrue(kind in app_owner.OWNER_LINKS or kind in ("data", "local", "app_log", "launcher_log"), kind)
        self.assertIn('"owner"]', (APP_DIR / "ui" / "app-nav.js").read_text(encoding="utf-8"))

    def test_no_secret_in_the_code(self) -> None:
        src = (APP_DIR / "app_owner.py").read_text(encoding="utf-8")
        self.assertNotIn("ADMIN_KEY =", src)
        self.assertIn(".gdquiet-admin-key", src)
        self.assertNotIn("workers.dev", src)


if __name__ == "__main__":
    unittest.main()
