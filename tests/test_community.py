"""GD Quiet and its Discord server (app_community.py, with app_addons.py's Discord roles): news
from #announcements, the staff's answers to bug reports, sharing a level beaten, the
leaderboard switch, Beta Testers' "works on my PC", and being in the server."""

from __future__ import annotations

import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import _isolation  # noqa: E402,F401
from _helpers import BASE_CONFIG, make_app  # noqa: E402

import app_community  # noqa: E402
import online_api  # noqa: E402


class Resp:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.data).encode()


class CommunityTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(BASE_CONFIG)
        cfg["level_profiles"] = {"id:10565740": {"name": "Bloodbath", "level_id": "10565740", "difficulty": "extreme_demon",
                                                 "stars": 10, "gd_attempts": 4128, "gd_best": 100}}
        self.web_ui, self.app, done = make_app(cfg)
        self.addCleanup(done)
        from config import app_data_dir

        (app_data_dir() / app_community.BUG_REPORTS_FILE).unlink(missing_ok=True)   # (each test its own reports)
        self.told = []
        p = patch.object(self.app, "_notify", side_effect=lambda kind, title, text, *a, **k: self.told.append((kind, title, text)))
        p.start()
        self.addCleanup(p.stop)
        on = patch.object(online_api, "enabled", return_value=True)
        on.start()
        self.addCleanup(on.stop)

    # ---- news
    def test_news_only_whats_new_after_the_first_look(self) -> None:
        items = [{"id": "100", "text": "Server opened", "at": "x"}]
        with patch.object(online_api, "get_json", side_effect=lambda *a, **k: {"items": items}):
            self.app._check_news()
            self.assertEqual(self.told, [], "the first look only remembers what's there")
            self.assertEqual(self.app.cfg["news_seen"], "100")
            items = [{"id": "102", "text": "8.5.4 is out!\nFaster."}, {"id": "101", "text": "Beta testers wanted"}, {"id": "100", "text": "Server opened"}]
            self.app._check_news()
            self.assertEqual([t[2] for t in self.told], ["Beta testers wanted", "8.5.4 is out! Faster."], "oldest first")
            self.assertEqual({t[0] for t in self.told}, {"news"})
            self.app._check_news()
            self.assertEqual(len(self.told), 2, "not again")

    # ---- bug reports
    def test_your_bug_reports_and_answering_back(self) -> None:
        ref, token = "0123abcd-0000-4000-8000-000000000001", "b" * 48
        self.app._remember_bug_report(ref, token, "0123abcd", "Mutes late")
        sent = []
        talk = [{"who": "staff", "label": "Need more info", "text": "Which mute %?", "at": 1}]

        def urlopen(req, timeout=10):
            sent.append((req.get_method(), req.full_url, req.data, req.headers.get("Authorization")))
            if req.get_method() == "POST":
                talk.append({"who": "player", "label": "", "text": json.loads(req.data)["text"], "at": 2})
                return Resp({"ok": True, "messages": talk})
            return Resp({"status": "info", "label": "Need more info", "reply": "Which mute %?", "replied_at": 1, "messages": talk})

        with patch.object(app_community.urllib.request, "urlopen", side_effect=urlopen):
            mine = self.app.bug_reports()["reports"]
            self.assertEqual([(r["summary"], r["label"], r["answered"], r["reply"]) for r in mine], [("Mutes late", "Need more info", True, "Which mute %?")],
                             "the answer's text too (shown for reports answered before conversations were kept)")
            self.assertEqual(sent[-1][3], f"Bearer {token}", "the report's own token")
            res = self.app.bug_answer_back(ref, "  50%,\n set on the Overview  ")
            self.assertTrue(res["ok"], res)
            self.assertEqual(json.loads([x for x in sent if x[0] == "POST"][0][2]), {"text": "50%, set on the Overview"})
            self.assertEqual([m["who"] for m in res["reports"][0]["messages"]], ["staff", "player"])
            self.assertFalse(self.app.bug_answer_back("nope", "hi")["ok"])
            self.assertFalse(self.app.bug_answer_back(ref, "   ")["ok"])

    # ---- bug reports
    def test_the_staff_answer_to_a_bug_report(self) -> None:
        ref, token = "0123abcd-0000-4000-8000-000000000000", "a" * 48
        self.app._remember_bug_report(ref, token, "0123abcd", "Doesn't mute on Bloodbath")
        asked = []
        answer = {"status": "", "label": "", "reply": "", "replied_at": None}

        def urlopen(req, timeout=10):
            asked.append(req)
            return Resp(answer)

        with patch.object(app_community.urllib.request, "urlopen", side_effect=urlopen):
            self.app._check_bug_answers()
            self.assertEqual(self.told, [], "no answer yet")
            self.assertEqual(asked[0].get_header("Authorization"), "Bearer " + token)
            self.assertTrue(asked[0].full_url.endswith(f"/v1/bug/{ref}/reply"))
            answer.update(status="fixed", label="Fixed", reply="Fixed in 8.5.4", replied_at=1798070000)
            self.app._check_bug_answers()
            self.assertEqual(self.told, [("bug", "Your bug report: Fixed", "\"Doesn't mute on Bloodbath\": Fixed in 8.5.4")])
            self.app._check_bug_answers()
            self.assertEqual(len(self.told), 1, "the same answer: not again")

    def test_a_bug_report_says_who_sent_it_when_signed_in(self) -> None:
        sent = {}

        def post_json(url, body, ua, timeout_s=15.0, headers=None):
            sent["headers"] = headers
            return {"id": "0123abcd", "ref": "0123abcd-0000-4000-8000-000000000000", "token": "b" * 48}

        with patch.object(online_api, "post_json", side_effect=post_json), patch.object(online_api, "post_with_token"), \
                patch.object(online_api, "allowed", return_value=True), \
                patch.object(self.app.auth, "user_id", return_value="uuid-1"), patch.object(self.app.auth, "access_token", return_value="tok"):
            r = self.app.send_bug_report({"summary": "It crashed", "diagnostics": False})
        self.assertTrue(r["ok"])
        self.assertEqual(sent["headers"], {"X-GDQuiet-Account": "tok"})
        self.assertEqual(self.app._bug_reports()[-1]["ref"], "0123abcd-0000-4000-8000-000000000000", "kept, for the answer")

    # ---- sharing a level beaten
    def _share(self) -> list:
        posted = []

        def urlopen(req, timeout=15):
            posted.append(req)
            return Resp({"ok": True, "posted": True})

        self.app._active_level_key = "id:10565740"
        with patch.object(app_community.urllib.request, "urlopen", side_effect=urlopen), \
                patch.object(self.app.auth, "user_id", return_value="uuid-1"), patch.object(self.app.auth, "access_token", return_value="tok"), \
                patch.dict(os.environ, {k: v for k, v in os.environ.items() if k != "GDQUIET_NO_ONLINE_API"}, clear=True):
            self.app._community_level_complete()
            for _ in range(100):
                if posted or not any(t.name == "GDQuiet-Share" for t in __import__("threading").enumerate()):
                    break
                time.sleep(0.02)
            time.sleep(0.05)
        return posted

    def test_a_level_beaten_is_shared_only_when_turned_on(self) -> None:
        self.assertEqual(self._share(), [], "off by default")
        self.app.cfg["share_completions"] = True
        posted = self._share()
        self.assertEqual(len(posted), 1)
        body = json.loads(posted[0].data)
        self.assertEqual(body, {"level": "Bloodbath", "level_id": "10565740", "difficulty": "extreme_demon", "stars": 10, "attempts": 4128})
        self.assertEqual(posted[0].get_header("Authorization"), "Bearer tok")

    def test_only_full_runs_count_as_shared_completions(self) -> None:
        # (The hook sits next to the level_complete rule event: full runs only.)
        src = (Path(__file__).resolve().parent.parent / "app" / "app_rules.py").read_text(encoding="utf-8")
        self.assertIn('if event.get("full") is not False:\n                    self._community_level_complete()', src)

    def test_the_leaderboard_switch_is_kept_with_the_account(self) -> None:
        with patch.object(online_api, "allowed", return_value=True), \
                patch.object(self.app.auth, "user_id", return_value="uuid-1"), \
                patch.object(self.app.auth, "account_data", return_value=None), \
                patch.object(self.app.auth, "save_account_data", return_value=True) as save:
            self.app.set_setting("leaderboard_public", True)
            for _ in range(100):
                if save.called:
                    break
                time.sleep(0.02)
        save.assert_called_once_with("gdquiet_leaderboard", True)

    def test_turned_on_signed_out_it_follows_at_sign_in(self) -> None:
        with patch.object(self.app.auth, "user_id", return_value=None), \
                patch.object(self.app.auth, "save_account_data") as save:
            self.app.set_setting("leaderboard_public", True)
            self.assertIn("Sign in with Discord", self.app._footer_message)
            save.assert_not_called()
        # Signed in later: the community loop's sync brings the account in line (and only once).
        kept = {}
        with patch.object(online_api, "allowed", return_value=True), \
                patch.object(self.app.auth, "user_id", return_value="uuid-1"), \
                patch.object(self.app.auth, "account_data", side_effect=lambda k: kept.get(k)), \
                patch.object(self.app.auth, "save_account_data", side_effect=lambda k, v: kept.update({k: v}) or True) as save:
            self.app._sync_leaderboard()
            self.app._sync_leaderboard()
        self.assertEqual(kept, {"gdquiet_leaderboard": True})
        self.assertEqual(save.call_count, 1, "in line: not saved again")
        # A save that fails isn't tried again every minute.
        with patch.object(online_api, "allowed", return_value=True), \
                patch.object(self.app.auth, "user_id", return_value="uuid-2"), \
                patch.object(self.app.auth, "account_data", return_value=None), \
                patch.object(self.app.auth, "save_account_data", return_value=False) as save:
            self.app._sync_leaderboard()
            self.app._sync_leaderboard()
        self.assertEqual(save.call_count, 1)

    def test_right_after_windows_starts_too(self) -> None:
        # time.monotonic() counts from the PC's boot: with Start with Windows, GD Quiet opens a
        # minute in. "Never tried" must not look like "tried a moment ago".
        with patch.object(app_community.time, "monotonic", return_value=60.0), \
                patch.object(online_api, "allowed", return_value=True), \
                patch.object(self.app.auth, "user_id", return_value="uuid-1"), \
                patch.object(self.app.auth, "account_data", return_value=None), \
                patch.object(self.app.auth, "save_account_data", return_value=True) as save:
            self.app.cfg["leaderboard_public"] = True
            self.app._sync_leaderboard()
            save.assert_called_once()
            self.assertGreaterEqual(60.0 - self.app._community_last, app_community.COMMUNITY_CHECK_S, "the first news check isn't held back")

    def test_a_failed_role_check_waits_before_asking_again(self) -> None:
        import urllib.error

        import app_addons

        asked = []

        def urlopen(req, timeout=8):
            asked.append(req)
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

        env = {k: v for k, v in os.environ.items() if k != "GDQUIET_NO_DOWNLOADS"}
        with patch.dict(os.environ, env, clear=True), \
                patch.object(self.app.auth, "user_id", return_value="uuid-1"), \
                patch.object(self.app.auth, "access_token", return_value="tok"), \
                patch.object(app_addons.urllib.request, "urlopen", side_effect=urlopen):
            for _ in range(5):
                self.assertEqual(self.app._discord_status(), {})
                for _ in range(100):
                    if not self.app._addon_staff_busy:
                        break
                    time.sleep(0.02)
        self.assertEqual(len(asked), 1, "a 401 is kept as not known, for STAFF_FRESH_S, not asked every refresh")
        self.assertEqual(self.app._addon_staff, ("uuid-1", {}))

    # ---- Beta Testers and being in the server
    def test_beta_testers_test_and_get_beta_add_ons_once(self) -> None:
        account = "uuid-1"
        with patch.object(self.app.auth, "user_id", return_value=account):
            self.app._addon_staff = (account, {"staff": False, "beta_tester": True, "member": True})
            self.app._addon_staff_at = time.monotonic()
            self.app._beta_tester_on(account)
            self.assertTrue(self.app.cfg["addons_beta"])
            self.app.cfg["addons_beta"] = False          # turned off by hand: stays off
            self.app._beta_tester_on(account)
            self.assertFalse(self.app.cfg["addons_beta"])
            self.assertTrue(self.app.get_state(False, True)["discord_member"])
            sent = []

            def urlopen(req, timeout=10):
                if not req.full_url.endswith("/v1/addons/test"):
                    raise OSError("offline")   # (the add-on list, asked on the way)
                sent.append(req)
                return Resp({"ok": True, "tests": {"lights": {"works": 1, "broken": 0, "needed": 3, "votes": []}}})

            with patch.object(app_community.urllib.request, "urlopen", side_effect=urlopen), \
                    patch.object(self.app.auth, "access_token", return_value="tok"):
                self.app.addon_test("lights", True, "Hue works")
            body = json.loads(sent[0].data)
            self.assertEqual((body["addon"], body["works"], body["note"]), ("lights", True, "Hue works"))
            self.assertTrue(body["pc"]["windows"].startswith("Windows"))
            self.assertTrue(sent[0].full_url.endswith("/v1/addons/test"))
            self.assertIn("#beta-feedback", self.app._addon_message)
        # Not a tester: nothing sent.
        with patch.object(self.app.auth, "user_id", return_value="uuid-2"):
            self.app.addon_test("lights", True)
            self.assertIn("Beta Testers", self.app._addon_message)

    def test_the_rank_by_your_name(self) -> None:
        # The sidebar's badge: your top role in the GD Quiet Discord.
        with patch.object(self.app.auth, "user_id", return_value="uuid-1"):
            for status, rank in (({"developer": True, "staff": True, "member": True}, "developer"),
                                 ({"staff": True, "beta_tester": True, "member": True}, "staff"),
                                 ({"beta_tester": True, "member": True}, "beta_tester"),
                                 ({"member": True}, "member"),
                                 ({"member": False}, ""), ({}, "")):
                self.app._addon_staff = ("uuid-1", status)
                self.app._addon_staff_at = time.monotonic()
                self.assertEqual(self.app.get_state(False, True)["discord_rank"], rank, status)
        with patch.object(self.app.auth, "user_id", return_value=None):
            self.assertEqual(self.app.get_state(False, True)["discord_rank"], "", "signed out")

    def test_signed_out_nothing_is_known(self) -> None:
        with patch.object(self.app.auth, "user_id", return_value=None):
            self.assertIsNone(self.app.get_state(False, True)["discord_member"])
            self.assertEqual(self.app.get_state(False, True)["discord_invite"], "https://discord.gg/ZbeF56aUQJ")


if __name__ == "__main__":
    unittest.main()
