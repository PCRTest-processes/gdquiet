"""Settings > Creator tools: only for the developer's Discord account, with nothing secret in
GD Quiet (the admin key is read from the developer's own file, and only sent to the helper)."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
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
    def get(url, headers=None, timeout=0, **_kw):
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
        if url.endswith("/v1/admin/go-back"):
            return {"on": False, "newest": "v9.0.1", "versions": ["v9.0.0"]}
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
        self.assertEqual(len(asked), 8)                                        # one fetch, eight requests
        self.assertEqual(info["go_back"]["versions"], ["v9.0.0"])
        sent_key = [h for url, h in asked if h.get("Authorization")]
        self.assertEqual(sent_key, [{"Authorization": f"Bearer {KEY}"}] * 2)   # (the summary, and going back)
        self.assertTrue(all(url.startswith(app_owner.API_BASE) for url, h in asked if h.get("Authorization")))
        self.assertNotIn(KEY, repr(info))                                      # never handed to the page
        self.assertNotIn(KEY, repr(self.app.get_state(False, False)))

    def test_going_back_is_approved_only_with_the_account_and_the_key(self) -> None:
        with patch.object(app_owner, "get_json") as get:
            self.assertFalse(self.api.owner_go_back("v9.0.0", "v9.0.1", "x")["ok"])     # signed out
            self.sign_in("someone_else")
            (self.home / ".gdquiet-admin-key").write_text(KEY, encoding="utf-8")
            self.assertFalse(self.api.owner_go_back("v9.0.0", "v9.0.1", "x")["ok"])     # the key, another account
            get.assert_not_called()
        self.sign_in("couskody")
        with patch.object(app_owner, "get_json") as get:                       # its bare name in the console: nothing changes
            self.assertFalse(self.api.owner_go_back()["ok"])
            self.assertFalse(self.api.owner_go_back("v9.0.0")["ok"])
            get.assert_not_called()
        self.app._owner_cache = {"owner": True}
        on = {"on": {"good": "v9.0.0", "bad": "v9.0.1"}, "newest": "v9.0.1"}
        with patch.object(app_owner, "get_json", return_value=on) as get, patch.object(app_owner, "mark_on_github", return_value="") as mark:
            self.assertEqual(self.api.owner_go_back("v9.0.0", "v9.0.1", "It crashes."), {"ok": True, "note": "", **on})
            self.assertEqual(get.call_args.args, (app_owner.GO_BACK_URL,))
            self.assertEqual(get.call_args.kwargs["send"], {"from": "v9.0.1", "to": "v9.0.0", "message": "It crashes."})
            mark.assert_called_once_with("v9.0.0", "v9.0.1", True)
            self.assertIsNone(self.app._owner_cache)                           # the next look asks again
            self.assertTrue(self.api.owner_go_back_off()["ok"])
            self.assertEqual(get.call_args.kwargs["send"], {"off": True})
            mark.assert_called_with("v9.0.0", "v9.0.1", False, "v9.0.1")
            mark.return_value = "no gh"                                        # GitHub didn't work:
            said = self.api.owner_go_back("v9.0.0", "v9.0.1", "")
            self.assertTrue(said["ok"])                                        # on anyway, and it says so
            self.assertIn("no gh", said["note"])
            get.reset_mock()
            self.assertFalse(self.api.owner_go_back_off()["ok"])             # never off here and still marked there
            self.assertEqual([c.kwargs.get("send") for c in get.call_args_list], [None])
        with patch.object(app_owner, "get_json", side_effect=RuntimeError("HTTP 400: No such version")):
            said = self.api.owner_go_back("v1.0.0", "v9.0.1", "")
        self.assertEqual(said, {"ok": False, "error": "HTTP 400: No such version"})

    def test_the_broken_versions_are_marked_on_github_too(self) -> None:
        def ask(held: bool, marked: tuple = (), code: int = 0, **kw):
            tags = ["v9.0.2", "v9.0.1", "v9.0.0", "v8.9.9", "v9.0.1-lights", "installer"]
            releases = [{"tag_name": t, "prerelease": t in marked or t.endswith("lights")} for t in tags]
            with patch.object(app_owner, "get_json", return_value=releases), patch.object(app_owner.shutil, "which", return_value="gh"), \
                    patch.object(app_owner.subprocess, "run") as run:
                run.return_value.returncode, run.return_value.stderr = code, "not\nsigned in"
                said = app_owner.mark_on_github("v8.9.9", "v9.0.1", held, **kw)
            return said, [c.args[0][3:-2] for c in run.call_args_list]

        both = ("v9.0.1", "v9.0.0")
        self.assertEqual(ask(True), ("", [["v9.0.1", "--prerelease=true"], ["v9.0.0", "--prerelease=true"], ["v8.9.9", "--latest"]]))
        self.assertEqual(ask(True, both), ("", []))                            # already
        self.assertEqual(ask(False, both, newest="v9.0.1"), ("", [["v9.0.1", "--prerelease=false"], ["v9.0.0", "--prerelease=false"], ["v9.0.1", "--latest"]]))
        self.assertEqual(ask(False, both, newest="v9.0.2"), ("", [["v9.0.1", "--prerelease=false"], ["v9.0.0", "--prerelease=false"]]))   # the fix stays the newest
        self.assertEqual(ask(False, newest="v9.0.1"), ("", []))                # never marked: nothing needed
        # A week of add-ons later they're on another page of GitHub's list; and one that's gone never blocks switching off.
        pages = [[{"tag_name": f"v1.0.{i}-lights", "prerelease": True} for i in range(100)],
                 [{"tag_name": "v9.0.1", "prerelease": True}, {"tag_name": "v8.9.9"}]]
        with patch.object(app_owner, "get_json", side_effect=lambda url, **_kw: pages[int(url.rsplit("=", 1)[1]) - 1]), \
                patch.object(app_owner.shutil, "which", return_value="gh"), patch.object(app_owner.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertEqual(app_owner.mark_on_github("v8.9.9", "v9.0.1", False, "v9.0.2"), "")
            self.assertEqual([c.args[0][3] for c in run.call_args_list], ["v9.0.1"])
        with patch.object(app_owner, "get_json", return_value=[]):
            self.assertEqual(app_owner.mark_on_github("v8.9.9", "v9.0.1", False), "")
            self.assertIn("isn't on GitHub", app_owner.mark_on_github("v8.9.9", "v9.0.1", True))
        self.assertEqual(ask(True, code=1), ("v9.0.1: not signed in", [["v9.0.1", "--prerelease=true"]]))

    def test_a_version_held_back_can_still_be_installed_here(self) -> None:
        import launcher

        self.assertEqual((app_owner.LAUNCHER_API_DOWN, app_owner.LAUNCHER_API_SKIP_S), (launcher.API_DOWN_FILE, launcher.API_SKIP_S))
        self.sign_in("couskody")
        (self.home / ".gdquiet-admin-key").write_text(KEY, encoding="utf-8")
        get, held = fake_get_json([]), {"tag_name": "v9.0.5", "published_at": "2026-12-22T00:00:00Z", "assets": [{"name": "GDQuiet-App.zip"}]}
        back = {"on": {"good": "v9.0.1", "bad": "v9.0.5"}, "newest": "v9.0.5", "held": [held]}
        with patch.object(app_owner, "get_json", lambda url, **kw: json.loads(json.dumps(back)) if url == app_owner.GO_BACK_URL else get(url, **kw)):
            info = self.api.get_owner_info(True)
        self.assertEqual([(r["tag"], r.get("held", False)) for r in info["releases"]], [("v9.0.5", True), ("v9.0.2-beta.1", False), ("v9.0.1", False)])
        local = Path(tempfile.mkdtemp())
        with patch.dict(os.environ, {"LOCALAPPDATA": str(local)}), patch.object(app_owner, "launcher_path", return_value=Path("x")), \
                patch.object(self.app, "_restart_for_packs") as restart:
            self.api.owner_install("v9.0.1")
            self.app._updating = False
            self.assertTrue(launcher._api_down_path().parent == local / "GDQuiet" and not launcher._api_down_path().exists())
            self.api.owner_install("v9.0.5")
            self.app._updating = False
            self.assertEqual([c.kwargs["target_tag"] for c in restart.call_args_list], ["v9.0.1", "v9.0.5"])
            noted = float(launcher._api_down_path().read_text(encoding="utf-8"))
            self.assertTrue(0 < launcher.API_SKIP_S - (time.time() - noted) <= 300)     # the launcher asks GitHub, for 5 minutes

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

        def flaky(url, headers=None, timeout=0, **kw):
            if "api.github.com" in url:
                raise RuntimeError("HTTP 403")
            return get(url, headers, timeout, **kw)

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


class ConsoleTests(unittest.TestCase):
    """Staff > Staff console (app_staff_console.py): the developer's commands, and py (full access)
    only on their PC. Everyone's console is another one: test_console.py."""

    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        self.home = Path(tempfile.mkdtemp())
        patcher = patch.dict(os.environ, {"USERPROFILE": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def sign_in(self, username: str) -> None:
        p = patch.object(self.app.auth, "to_state", return_value=account(username))
        p.start()
        self.addCleanup(p.stop)

    def run_cmd(self, line: str) -> dict:
        got = self.api.staff_console(line)
        out = got["out"]
        while got.get("run") and not got["done"]:
            got = self.api.staff_console_more(got["run"], got["at"])
            out += got["out"]
        return {"ok": got["ok"], "out": out.removesuffix("\n")}

    def test_only_for_the_developer(self) -> None:
        self.assertFalse(self.run_cmd("help")["ok"])
        self.sign_in("someoneelse")
        self.assertIn("Developer role", self.run_cmd("version")["out"])

    def test_the_developer_role_too_but_full_access_only_with_the_key(self) -> None:
        self.sign_in("someoneelse")
        with patch.object(self.app, "_discord_status", return_value={"member": True, "developer": True, "staff": True, "perks": ["history"]}):
            self.assertTrue(self.run_cmd("version")["ok"])
            self.assertIn("admin key file", self.run_cmd("py 1 + 1")["out"], "py stays on the developer's own PC")
            staff = self.run_cmd("staff")["out"]
            self.assertIn('"developer": true', staff)
            perks = self.run_cmd("perks")["out"]
            self.assertIn("✓ history", perks)
            self.assertIn("  accent", perks, "not had: no tick")

    def test_the_staff_tab_commands(self) -> None:
        self.sign_in("couskody")
        with self.app.cfg_lock:
            self.app.cfg["deck_token"] = "secret-token"
        found = self.run_cmd("search deck")["out"]
        self.assertIn('"deck_token": "(hidden)"', found)
        self.assertNotIn("secret-token", found)
        self.assertIn("No settings", self.run_cmd("search zzzznothing")["out"])
        self.assertIn("Type what to look for", self.run_cmd("search")["out"])
        self.assertIn(self.run_cmd("notifications")["out"][:2], ('No', '[\n'))
        with patch("online_api.get_json", return_value={"ok": True, "latest": "v8.6.3"}):
            self.assertIn('"latest": "v8.6.3"', self.run_cmd("server")["out"])
            self.assertIn("3 answers", self.run_cmd("ping 3")["out"])
        for name in ("staff", "perks", "server", "ping", "challenge", "history", "search", "notifications"):
            self.assertIn(name, self.run_cmd("help")["out"])

    def test_commands(self) -> None:
        self.sign_in("couskody")
        out = self.run_cmd("help")["out"]
        for name in ("version", "state", "cfg", "log", "py", "mutes"):
            self.assertIn(name, out)
        self.assertIn('"app"', self.run_cmd("version")["out"])
        self.assertEqual(self.run_cmd("state cfg.theme")["out"], '"dark"')
        nope = self.run_cmd("nope")
        self.assertFalse(nope["ok"])
        self.assertIn("Unknown command: nope. Type help for the list.", nope["out"])
        self.assertIn(nope["out"], self.run_cmd("timeit nope")["out"])
        self.assertIn("MainThread", self.run_cmd("threads")["out"])
        self.assertIn("loaded", self.run_cmd("addons")["out"])

    def test_cfg_hides_secrets_and_sets_like_the_page(self) -> None:
        self.sign_in("couskody")
        self.app.cfg["remote_token"] = "s3cret-value"
        self.assertNotIn("s3cret-value", self.run_cmd("cfg")["out"])
        self.assertIn("(hidden)", self.run_cmd("cfg remote_token")["out"])
        (self.home / ".gdquiet-admin-key").write_text("k" * 40, encoding="utf-8")
        self.assertNotIn("s3cret-value", self.run_cmd("cfg")["out"], "never in the whole list, the owner's either")
        self.assertIn("s3cret-value", self.run_cmd("cfg remote_token")["out"], "but there when the owner asks for it")
        self.assertEqual(self.run_cmd("cfg theme = light")["out"], 'theme = "light"')
        self.assertEqual(self.app.cfg["theme"], "light")
        self.run_cmd("cfg theme = neon")                                   # not a choice: turned down
        self.assertEqual(self.app.cfg["theme"], "light")
        self.assertIn("No setting", self.run_cmd("cfg nonsense = 1")["out"])

    def test_py_needs_the_admin_key_file_on_this_pc(self) -> None:
        self.sign_in("couskody")
        self.assertIn("admin key file", self.run_cmd("py 1 + 1")["out"])
        (self.home / ".gdquiet-admin-key").write_text("k" * 40, encoding="utf-8")
        self.assertEqual(self.run_cmd("py 1 + 1")["out"], "2")
        self.assertEqual(self.run_cmd("py app.current_want_mute")["out"], "False")
        self.assertEqual(self.run_cmd("py x = 5; print(x * 2)")["out"], "10")
        self.assertEqual(self.run_cmd("py x")["out"], "5")                    # (kept between commands)
        self.assertIn("ZeroDivisionError", self.run_cmd("py 1 / 0")["out"])
        self.assertIn("SyntaxError", self.run_cmd("py def (")["out"])

    def test_many_more_commands(self) -> None:
        self.sign_in("couskody")
        (self.home / ".gdquiet-admin-key").write_text("k" * 40, encoding="utf-8")
        with patch.object(self.app, "_game_open", return_value=False):
            status = self.run_cmd("status")["out"]
        self.assertIn('"watching"', status)
        self.assertEqual(self.run_cmd("watch off")["out"], "Watching off.")
        self.assertFalse(self.app.cfg["watch_enabled"])
        self.assertIn("Mute % now 62", self.run_cmd("pct 62")["out"])
        self.app.cfg["level_profiles"] = {"id:1": {"name": "Bloodbath", "level_id": "1", "enabled": True, "mute_at_percent": 70.0}}
        self.assertIn("Bloodbath", self.run_cmd("levels blood")["out"])
        self.assertEqual(self.run_cmd("rules")["out"], "No rules.")
        self.assertIn("m", self.run_cmd("uptime")["out"])
        self.assertIn("MB", self.run_cmd("gc")["out"])
        self.assertIn('"settings"', self.run_cmd("paths")["out"])
        self.assertEqual(self.run_cmd("theme light")["out"], "theme = 'light'")
        self.assertIn("ms)", self.run_cmd("timeit version")["out"])
        self.assertIn("No add-on called headphones", self.run_cmd("addon headphones get_headphones")["out"])
        for name in ("account", "remote", "discord", "goals", "snapshots", "audio"):
            self.assertTrue(self.run_cmd(name)["ok"], name)

    def test_full_access_commands_need_the_key_file(self) -> None:
        self.sign_in("couskody")
        for line in ("js 1+1", "api get_state", "restart", "py 1", "timeit py 1", "timeit api get_state", "status & py 1"):
            self.assertIn("admin key file", self.run_cmd(line)["out"], line)          # (time can't run one for you)
        (self.home / ".gdquiet-admin-key").write_text("k" * 40, encoding="utf-8")
        self.assertIn('"addons"', self.run_cmd("api get_addon_store")["out"])          # any page method, like the page
        self.assertIn("No page method", self.run_cmd("api _secret")["out"])
        self.assertIn("Type the command itself", self.run_cmd("api staff_console \"help\"")["out"])   # (never hangs)
        self.assertIn("window isn't open", self.run_cmd("js 1+1")["out"])

    def test_what_the_page_lists_beside_it(self) -> None:
        self.assertEqual(self.api.get_staff_console(), {"on": False}, "nothing for anyone else")
        self.sign_in("couskody")
        listed = self.api.get_staff_console()
        self.assertTrue(listed["on"])
        forms = [use for group in listed["commands"] for use, _what in group["forms"]]
        for use in ("status", "watch on", "watch off", "mute", "unmute", "cfg [key]", "cfg <key> = <value>"):
            self.assertIn(use, forms, "each way to type it on its own, so it can be put in the box")
        self.assertNotIn("py <python>", forms, "what they can't run isn't listed")
        self.assertEqual(listed["methods"], [])
        self.assertFalse([use for use in forms if "|" in use])
        self.assertTrue(all(what for group in listed["commands"] for _use, what in group["forms"]))
        helped = self.run_cmd("help")["out"]
        for name in {use.split()[0] for group in listed["commands"] if group["group"] != "Windows" for use, _what in group["forms"]}:
            self.assertIn(name, helped)

    def test_log(self) -> None:
        self.sign_in("couskody")
        import config

        path = config.app_data_dir() / "gdquiet.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("one\nmuted at 50%\nthree\n", encoding="utf-8")
        self.assertEqual(self.run_cmd("log 2")["out"], "muted at 50%\nthree")
        self.assertEqual(self.run_cmd("log muted")["out"], "muted at 50%")


class OwnerFixTests(unittest.TestCase):
    """The code review's findings: errors that looked like "None", Install under a pack,
    Install during an update, and admin key files saved by PowerShell."""

    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        self.home = Path(tempfile.mkdtemp())
        for p in (patch.dict(os.environ, {"USERPROFILE": str(self.home)}),
                  patch.object(self.app.auth, "to_state", return_value=account("couskody"))):
            p.start()
            self.addCleanup(p.stop)
        self.app._owner_cache = None

    def http_error(self, code: int, body: bytes):
        import io
        import urllib.error

        def opener(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, code, "error", {}, io.BytesIO(body))
        return opener

    def test_an_error_answer_raises_with_what_it_said(self) -> None:
        with patch.object(app_owner.urllib.request, "urlopen",
                          self.http_error(403, b'{"message": "API rate limit exceeded for 1.2.3.4."}')):
            with self.assertRaises(RuntimeError) as err:
                app_owner.get_json("https://api.github.com/repos/x/y/actions/runs")
        self.assertIn("HTTP 403: API rate limit exceeded", str(err.exception))
        # Only the helper's health check is data even when it says 503.
        with patch.object(app_owner.urllib.request, "urlopen", self.http_error(503, b'{"ok": false, "checks": {"files": "down"}}')):
            self.assertEqual(app_owner.get_json("https://x/health", error_body_is_data=True)["ok"], False)

    def test_a_rate_limited_github_shows_as_an_error_not_as_none(self) -> None:
        good = fake_get_json([])

        def limited(url, headers=None, timeout=0, **kw):
            if "api.github.com" in url:
                raise RuntimeError("HTTP 403: API rate limit exceeded")
            if "/v1/releases" in url:
                return {"error": "not a list"}        # something odd from the helper
            return good(url, headers, timeout, **kw)

        with patch.object(app_owner, "get_json", limited):
            info = self.api.get_owner_info(True)
        for part in ("runs", "pulls", "repo"):
            self.assertEqual(info[part], {"error": "HTTP 403: API rate limit exceeded"}, part)
        self.assertEqual(info["releases"], {"error": "unexpected answer for the releases"})
        js = (APP_DIR / "ui" / "app-owner.js").read_text(encoding="utf-8")
        for part in ("d.runs", "d.pulls", "d.repo", "d.releases", "d.status"):
            self.assertIn(f"ownErr({part})", js)

    def test_install_refuses_the_version_under_an_active_pack(self) -> None:
        with patch.object(app_owner, "get_json", fake_get_json([])):
            self.api.get_owner_info(True)
        state = {"active": True, "version": "9.0.2-beta.1", "running_base": "9.0.1", "patch": {"active": False}}
        with patch.dict(app_owner.beta_overlay.state, state), \
                patch.object(self.app, "_restart_for_packs") as restart, \
                patch.object(app_owner, "launcher_path", return_value=Path("C:/x/GDQuiet.exe")):
            self.assertEqual(self.app._owner_local()["under_pack"], "9.0.1")
            self.api.owner_install("v9.0.1")
        restart.assert_not_called()
        self.assertIn("bring the pack straight back", self.app._footer_message)
        self.assertIn("l.under_pack", (APP_DIR / "ui" / "app-owner.js").read_text(encoding="utf-8"))   # (its button hidden)

    def test_install_waits_for_an_update_already_running_and_marks_one(self) -> None:
        with patch.object(app_owner, "get_json", fake_get_json([])):
            self.api.get_owner_info(True)
        with patch.object(self.app, "_restart_for_packs") as restart, \
                patch.object(app_owner, "launcher_path", return_value=Path("C:/x/GDQuiet.exe")):
            self.app._updating = True
            self.api.owner_install("v9.0.1")
            restart.assert_not_called()
            self.assertIn("already running", self.app._footer_message)
            self.app._updating = False
            seen = []
            restart.side_effect = lambda *a, **k: seen.append(self.app._updating)
            self.api.owner_install("v9.0.1")
        self.assertEqual(seen, [True])          # marked as updating before the restart starts

    def test_key_files_saved_by_powershell_or_notepad_are_read(self) -> None:
        path = self.home / ".gdquiet-admin-key"
        for data in (KEY.encode("utf-16"),                       # Windows PowerShell's > and Out-File
                     b"\xef\xbb\xbf" + KEY.encode() + b"\r\n",    # UTF-8 with a BOM
                     f"  {KEY}\n".encode()):
            path.write_bytes(data)
            self.assertEqual(app_owner.read_admin_key(), KEY)
        for bad in (b"\xff\xfe\x00\xd8", b"key with \xe9 in it", b"", "κλειδί".encode()):
            path.write_bytes(bad)
            self.assertEqual(app_owner.read_admin_key(), "")
        path.write_bytes(KEY.encode("utf-16"))
        asked: list = []
        with patch.object(app_owner, "get_json", fake_get_json(asked)):
            info = self.api.get_owner_info(True)        # (it raised UnicodeDecodeError: stuck on Loading…)
        self.assertTrue(info["local"]["admin_key"])
        self.assertIn({"Authorization": f"Bearer {KEY}"}, [h for _u, h in asked])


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
