"""Make GD Quiet yours: which tabs show, light or dark, beta or not (asked once, kept with
the Discord account too)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import app_features  # noqa: E402
import auth  # noqa: E402

PAGE = (APP_DIR / "ui" / "index.html").read_text(encoding="utf-8")


class ChoiceTests(unittest.TestCase):
    def test_which_tabs_hide(self) -> None:
        every = {t for tabs in app_features.FEATURE_SECTIONS.values() for t in tabs}
        self.assertEqual(set(app_features.tabs_to_hide("simple", [], True)), every)
        self.assertEqual(app_features.tabs_to_hide("everything", [], True), [])
        self.assertEqual(app_features.tabs_to_hide("everything", [], False), sorted(app_features.BETA_TABS))
        custom = set(app_features.tabs_to_hide("custom", ["discord", "levels"], True))
        self.assertNotIn("deafen", custom)
        self.assertNotIn("platformer", custom)
        self.assertIn("heart", custom)
        for keep in ("overview", "apps", "mixer", "capture", "memory", "settings"):   # the muting itself never hides
            self.assertNotIn(keep, app_features.tabs_to_hide("simple", [], False))

    def test_every_tab_named_is_on_the_page(self) -> None:
        for tab in {t for tabs in app_features.FEATURE_SECTIONS.values() for t in tabs} | set(app_features.BETA_TABS) - {"headphones", "lab"}:   # (the beta add-on's own)
            self.assertIn(f'data-page="{tab}"', PAGE, tab)
        for section in app_features.FEATURE_SECTIONS:
            self.assertIn(f'<input type="checkbox" value="{section}"', PAGE, section)

    def test_a_whole_answer_only(self) -> None:
        good = {"layout": "custom", "sections": ["heart", "nope", "heart"], "theme": "light", "beta": False}
        self.assertEqual(app_features.clean_choices(good), {"layout": "custom", "sections": ["heart"], "theme": "light", "beta": False})
        self.assertEqual(app_features.clean_choices(dict(good, layout="simple"))["sections"], [])
        for bad in (None, [], dict(good, layout="x"), dict(good, theme="neon"), dict(good, beta="yes")):
            self.assertIsNone(app_features.clean_choices(bad))


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)

    def test_asked_until_answered_then_applied(self) -> None:
        self.assertFalse(self.api.get_state(False, True)["features"]["picked"])     # (old installs too: asked once)
        self.api.save_feature_choices({"layout": "simple", "theme": "light"})          # not a whole answer
        self.assertFalse(self.app.cfg["features_picked"])
        self.api.save_feature_choices({"layout": "custom", "sections": ["levels"], "theme": "light", "beta": True})
        cfg = self.app.cfg
        self.assertTrue(cfg["features_picked"])
        self.assertEqual(cfg["theme"], "light")
        self.assertFalse(cfg["beta_updates"])                   # (only the Beta tabs: never beta updates)
        self.assertNotIn("startpos", cfg["hidden_tabs"])
        self.assertEqual(cfg["ui_tabs"], "ultimate")                                   # (Practice and Goals show)
        self.assertNotIn("levels", cfg["hidden_tabs"])
        self.assertIn("heart", cfg["hidden_tabs"])
        self.assertTrue(self.api.get_state(False, True)["features"]["picked"])

    def test_kept_with_the_account_and_used_on_another_pc(self) -> None:
        saved: dict = {}
        with patch.object(self.app.auth, "user_id", return_value="user-1"), \
                patch.object(type(self.app.auth), "signed_in", new_callable=lambda: property(lambda _s: True)), \
                patch.object(self.app, "_features_to_account", side_effect=lambda v: saved.update({app_features.ACCOUNT_KEY: v})):
            self.api.save_feature_choices({"layout": "everything", "theme": "dark", "beta": False})
        self.assertEqual(saved[app_features.ACCOUNT_KEY]["layout"], "everything")
        # Another PC: signs in, and the answer there is used instead of asking.
        web_ui, other, done = make_app()
        self.addCleanup(done)
        with patch.object(other.auth, "user_id", return_value="user-1"), \
                patch.object(other.auth, "fetch_account_data", return_value=(True, saved[app_features.ACCOUNT_KEY])):
            other._features_checked_for = "user-1"
            other._features_check_account("user-1")                                # (what the background check does)
            state = other.get_state(False, True)
        self.assertTrue(state["features"]["picked"])
        self.assertTrue(other.cfg["features_picked"])
        self.assertEqual(other.cfg["hidden_tabs"], sorted(app_features.BETA_TABS))

    def test_no_to_beta_hides_the_beta_tabs_and_leaves_beta_updates_alone(self) -> None:
        self.app.cfg["beta_updates"] = True
        self.api.save_feature_choices({"layout": "everything", "theme": "dark", "beta": False})
        self.assertTrue(self.app.cfg["beta_updates"])
        self.assertEqual(self.app.cfg["hidden_tabs"], sorted(app_features.BETA_TABS))

    def test_never_over_an_answer_the_account_already_has(self) -> None:
        self.app.cfg.update({"features_picked": True, "feature_layout": "simple", "theme": "dark"})
        pushed = []
        with patch.object(self.app.auth, "user_id", return_value="user-1"), \
                patch.object(self.app, "_features_to_account", side_effect=pushed.append):
            for account in ((True, {"layout": "everything", "theme": "light", "beta": True}),   # another PC's answer
                            (False, None)):                                                       # couldn't ask
                self.app._features_checked_for = "user-1"
                with patch.object(self.app.auth, "fetch_account_data", return_value=account):
                    self.app._features_check_account("user-1")
                self.app.get_state(False, True)
            self.assertEqual(pushed, [])
            self.app._features_account = ("user-1", True, None)                                   # nothing there yet
            self.app.get_state(False, True)
        self.assertEqual(pushed[0]["layout"], "simple")

    def test_signed_out_it_offers_to_sign_in(self) -> None:
        with patch.object(type(self.app.auth), "configured", new_callable=lambda: property(lambda _s: True)):
            self.assertTrue(self.api.get_state(False, True)["features"]["can_sign_in"])


class AccountDataTests(unittest.TestCase):
    def test_saved_in_the_users_own_metadata(self) -> None:
        a = auth.DiscordAuth(Path(__import__("tempfile").mkdtemp()) / "s.bin")
        a._session = {"access_token": "t", "refresh_token": "r", "expires_at": 9e12,
                      "user": {"id": "u", "user_metadata": {"name": "player", "avatar_url": "x"}}}
        sent = {}

        def fake_post(url, key, body, bearer=None, method="POST"):
            sent.update(url=url, body=body, bearer=bearer, method=method)
            return {"id": "u", "user_metadata": {"name": "player", "avatar_url": "x", **body["data"]}}

        with patch("auth.supabase_settings", return_value=("https://x.supabase.co", "anon")), \
                patch("auth._post_json", side_effect=fake_post), patch("auth.save_session"):
            self.assertTrue(a.save_account_data("gdquiet_features", {"layout": "simple"}))
        self.assertEqual((sent["url"], sent["method"], sent["bearer"]), ("https://x.supabase.co/auth/v1/user", "PUT", "t"))
        self.assertEqual(sent["body"], {"data": {"gdquiet_features": {"layout": "simple"}}})
        self.assertEqual(a.account_data("gdquiet_features"), {"layout": "simple"})
        self.assertEqual(a.account_data("name"), "player")                       # Discord's own fields kept

    def test_fetched_fresh_from_the_account(self) -> None:
        a = auth.DiscordAuth(Path(__import__("tempfile").mkdtemp()) / "s.bin")
        a._session = {"access_token": "t", "refresh_token": "r", "expires_at": 9e12, "user": {"id": "u", "user_metadata": {}}}

        class Reply:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def read(self):
                return b'{"id": "u", "user_metadata": {"gdquiet_features": {"layout": "simple"}}}'

        with patch("auth.supabase_settings", return_value=("https://x.supabase.co", "anon")), \
                patch("auth.urllib.request.urlopen", return_value=Reply()) as get, patch("auth.save_session"):
            self.assertEqual(a.fetch_account_data("gdquiet_features"), (True, {"layout": "simple"}))
        self.assertEqual(get.call_args.args[0].full_url, "https://x.supabase.co/auth/v1/user")
        self.assertEqual(a.account_data("gdquiet_features"), {"layout": "simple"})
        with patch("auth.supabase_settings", return_value=("https://x.supabase.co", "anon")), \
                patch("auth.urllib.request.urlopen", side_effect=OSError("offline")):
            self.assertEqual(a.fetch_account_data("gdquiet_features"), (False, None))

    def test_signed_out_nothing_is_sent(self) -> None:
        a = auth.DiscordAuth(Path(__import__("tempfile").mkdtemp()) / "s.bin")
        with patch("auth._post_json") as post:
            self.assertFalse(a.save_account_data("gdquiet_features", {}))
        post.assert_not_called()
        self.assertIsNone(a.account_data("gdquiet_features"))


if __name__ == "__main__":
    unittest.main()
