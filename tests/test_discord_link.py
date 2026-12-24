"""GD Quiet and its Discord linked further (app_discord_link.py): roles from your levels, DMs,
Ask for help and Suggest something, the weekly challenge, and your roles on the account card."""

from __future__ import annotations

import io
import json
import sys
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import _isolation  # noqa: E402,F401
from _helpers import BASE_CONFIG, make_app  # noqa: E402

import app_discord_link as L  # noqa: E402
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


def http_error(code: int, said: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x", code, "no", {}, io.BytesIO(json.dumps({"error": said}).encode()))


class PureTests(unittest.TestCase):
    def test_the_hardest_demon_beaten(self) -> None:
        profiles = {
            "a": {"difficulty": "extreme_demon", "gd_best": 43.5},                # not beaten
            "b": {"difficulty": "hard_demon", "best_percent": 100},
            "c": {"difficulty": "insane", "gd_best": 100},                       # not a demon
            "d": {"difficulty": "medium_demon", "gd_best": 100, "best_percent": 12},
            "e": "junk",
        }
        self.assertEqual(L.hardest_demon(profiles), "hard_demon")
        self.assertEqual(L.hardest_demon({"x": {"difficulty": "insane", "gd_best": 100}}), "")
        self.assertEqual(L.hardest_demon({}), "")

    def test_progress_only_counts_runs_from_the_start_in_its_time(self) -> None:
        runs = [[0, 80, 50.0],      # before it started
                [0, 40, 110.0], [0, 72.5, 120.0],
                [40, 100, 130.0],   # from a start position: not counted
                [1, 30, 140.0], [0, 99, 300.0]]   # (after it ended)
        self.assertEqual(L.progress_since(runs, 100.0, 200.0), (72.5, 3))
        self.assertEqual(L.progress_since([], 0, 1), (0.0, 0))


class LinkTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(BASE_CONFIG)
        cfg["level_profiles"] = {"id:10565740": {"name": "Bloodbath", "level_id": "10565740", "difficulty": "extreme_demon", "gd_best": 100}}
        self.web_ui, self.app, done = make_app(cfg)
        self.addCleanup(done)
        self.told = []
        self.sent = []
        self.answers: dict[str, object] = {}
        for p in (patch.object(self.app, "_notify", side_effect=lambda kind, title, text, *a, **k: self.told.append((kind, title, text))),
                  patch.object(online_api, "enabled", return_value=True), patch.object(online_api, "allowed", return_value=True),
                  patch.object(self.app.auth, "user_id", return_value="uuid-1"), patch.object(self.app.auth, "access_token", return_value="tok"),
                  patch.object(self.app, "_installed_addons", return_value={"lights": "1.0.3", "race": "1.0.0"}),
                  patch.object(L.urllib.request, "urlopen", side_effect=self.urlopen)):
            p.start()
            self.addCleanup(p.stop)

    def urlopen(self, req, timeout=10):
        body = json.loads(req.data.decode()) if req.data else None
        self.sent.append((req.get_method(), req.full_url, body, req.headers.get("Authorization")))
        answer = self.answers.get((req.get_method(), req.full_url), self.answers.get(req.full_url, {"ok": True}))
        if isinstance(answer, Exception):
            raise answer
        return Resp(answer)

    def posts(self, url: str) -> list:
        return [s[2] for s in self.sent if s[1] == url and s[0] == "POST"]

    # ---- roles and DMs
    def test_what_the_server_is_told_and_when(self) -> None:
        self.answers[L.LINK_URL] = {"ok": True, "member": True, "roles": ["Staff", "GD Quiet User"], "demon_role": ""}
        self.app._link_sync()
        self.assertEqual(self.posts(L.LINK_URL), [{"demon_role": False, "hardest_demon": "", "dm_addons": False, "dm_races": False, "addons": [], "profile_color": "",
                                                       "dm_help": False, "dm_challenge": False, "dm_updates": False, "dm_news": False}],
                         "signed in: GD Quiet User, nothing else asked for")
        self.app._link_sync()
        self.assertEqual(len(self.posts(L.LINK_URL)), 1, "nothing changed: not sent again")
        with self.app.cfg_lock:
            self.app.cfg["discord_demon_role"] = True
            self.app.cfg["discord_dm_addons"] = True
        self.app._link_sync()
        self.assertEqual(self.posts(L.LINK_URL)[-1], {"demon_role": True, "hardest_demon": "extreme_demon", "dm_addons": True,
                                                       "dm_races": False, "addons": ["lights", "race"], "profile_color": "",
                                                       "dm_help": False, "dm_challenge": False, "dm_updates": False, "dm_news": False})
        self.assertEqual(self.app._discord_roles(), ["Staff", "GD Quiet User"])
        with patch.object(self.app.auth, "user_id", return_value=None):
            self.app._link_sync(force=True)
        self.assertEqual(len(self.posts(L.LINK_URL)), 2, "signed out: nothing sent")

    def test_a_failure_waits_before_trying_again(self) -> None:
        self.answers[L.LINK_URL] = http_error(500, "oops")
        self.app._link_sync()
        self.app._link_sync()
        self.assertEqual(len(self.posts(L.LINK_URL)), 1)

    def test_signing_out_takes_the_roles_back(self) -> None:
        self.app._link_sync()
        with patch.object(self.app, "_discord_unlink") as unlink, patch.object(self.app.auth, "sign_out"):
            self.app.discord_sign_out()
        unlink.assert_called_once()
        with patch.object(L.threading, "Thread", side_effect=lambda target, **k: type("T", (), {"start": lambda self: target()})()):
            self.app._discord_unlink()
        self.assertEqual(self.posts(L.UNLINK_URL), [{}])
        self.assertEqual([s[3] for s in self.sent if s[1] == L.UNLINK_URL], ["Bearer tok"], "with the token from before signing out")
        self.assertEqual(self.app._link_sent, "", "sent again at the next sign-in")

    # ---- help
    def test_asking_for_help_and_the_answers(self) -> None:
        self.answers[("POST", L.HELP_URL)] = {"ok": True, "id": "700001", "url": "https://discord.com/channels/1585122650479665274/700001"}
        self.answers[("GET", L.HELP_URL)] = {"threads": [{"id": "700001", "title": "It doesn't mute Spotify", "answers": []}]}
        res = self.app.help_ask("It doesn't mute Spotify", "It keeps playing past 80%.", True)
        self.assertTrue(res["ok"], res)
        asked = self.posts(L.HELP_URL)[0]
        self.assertEqual(asked["title"], "It doesn't mute Spotify")
        self.assertEqual(sorted(asked["info"]), ["addons", "app", "windows"])
        self.assertEqual(asked["info"]["addons"], "lights 1.0.3, race 1.0.0")
        self.assertEqual(self.app.cfg["help_seen"], {"700001": 0})
        # The answers come in: a notification for each new one from someone else.
        thread = {"id": "700001", "title": "It doesn't mute Spotify", "answers": []}
        self.answers[("GET", L.HELP_URL)] = {"threads": [thread]}
        self.app._help_check(force=True)
        self.assertEqual(self.told, [])
        thread["answers"] = [{"you": False, "name": "Kit", "text": "Is Spotify in Apps to mute?"}]
        self.app._help_check(force=True)
        self.assertEqual(self.told, [("help", "An answer to \"It doesn't mute Spotify\"", "Kit: Is Spotify in Apps to mute?")])
        thread["answers"].append({"you": True, "name": "", "text": "Yes"})
        self.app._help_check(force=True)
        self.assertEqual(len(self.told), 1, "your own answer isn't news")
        self.assertEqual(self.app._help_state()["threads"][0]["answers"][-1]["text"], "Yes")
        # Answering back.
        self.answers[L.HELP_REPLY_URL.format(id="700001")] = {"ok": True}
        self.assertTrue(self.app.help_answer("700001", "It's ticked")["ok"])
        self.assertEqual(self.posts(L.HELP_REPLY_URL.format(id="700001")), [{"text": "It's ticked"}])
        self.assertFalse(self.app.help_answer("../x", "hi")["ok"])

    def test_this_answered_it(self) -> None:
        self.answers[("POST", L.HELP_SOLVED_URL.format(id="700001"))] = {"ok": True}
        self.answers[("GET", L.HELP_URL)] = {"threads": [{"id": "700001", "title": "Q", "answers": [{"you": False, "name": "Kit", "text": "Try this"}], "solved": True}]}
        res = self.app.help_solved("700001")
        self.assertEqual(res["message"], "Marked as answered. Thanks!")
        self.assertTrue(res["help"]["threads"][0]["solved"])
        self.assertFalse(self.app.help_solved("x/../1")["ok"])

    def test_the_perks_given_without_boosting(self) -> None:
        with patch.object(self.app, "_discord_status", return_value={"member": True, "gifted": True, "perks": ["online_saves"]}):
            state = self.app.get_state()
            self.assertEqual((state["discord_booster"], state["discord_gifted"], state["gift_banner"]), (False, True, True))
            self.assertFalse(self.app.dismiss_gift_banner()["gift_banner"], "Got it: gone for this account")
            self.assertEqual(self.app.cfg["gift_banner_hidden"], "uuid-1")
        with patch.object(self.app, "_discord_status", return_value={"member": True}):
            self.assertFalse(self.app.get_state()["gift_banner"])

    def test_boosting_shows_and_unlocks_the_theme(self) -> None:
        import web_ui

        self.assertIn("booster", web_ui.THEMES)
        with patch.object(self.app, "_discord_status", return_value={"member": True, "booster": True, "perks": ["online_saves"]}):
            state = self.app.get_state()
        self.assertEqual((state["discord_booster"], state["discord_perks"]), (True, ["online_saves"]))
        self.web_ui.WebApi(self.app).set_setting("theme", "booster")
        self.assertEqual(self.app.cfg["theme"], "booster", "kept: the page shows Dark for anyone not boosting")

    def test_no_questions_asked_here_nothing_to_look_for(self) -> None:
        self.app._help_check()
        self.assertEqual(self.sent, [])

    def test_what_the_helper_says_is_shown(self) -> None:
        self.answers[("POST", L.HELP_URL)] = http_error(429, "That's 3 questions today.")
        self.assertEqual(self.app.help_ask("Title here", "More text here please")["message"], "That's 3 questions today.")
        with patch.object(self.app.auth, "user_id", return_value=None):
            res = self.app.help_ask("Title here", "More text here please")
        self.assertFalse(res["ok"])
        self.assertIn("Sign in with Discord", res["message"])

    # ---- suggestions
    def test_a_suggestion_with_its_tag(self) -> None:
        self.answers[("GET", L.SUGGEST_URL)] = {"tags": [{"id": "81", "name": "Feature"}]}
        self.answers[("POST", L.SUGGEST_URL)] = {"ok": True, "url": "u"}
        self.assertEqual(self.app.suggest_tags(), [{"id": "81", "name": "Feature"}])
        self.assertTrue(self.app.suggest_send("Dark overlay", "A darker look for the overlay", "81")["ok"])
        self.assertEqual(self.posts(L.SUGGEST_URL), [{"title": "Dark overlay", "text": "A darker look for the overlay", "tag": "81"}])

    # ---- the weekly challenge
    def test_the_weekly_challenge(self) -> None:
        now = time.time()
        self.answers[L.CHALLENGE_URL] = {"now": now, "challenge": {"id": 3, "level": "Clubstep", "level_id": "14", "starts_at": now - 3600,
                                                                    "ends_at": now + 86400, "over": False, "standings": [{"name": "Bo", "best": 100, "attempts": 90, "you": False}]}}
        runs = [[0, 30, now - 7200], [0, 55.5, now - 600], [0, 20, now - 300]]
        with patch.object(self.app, "_levels_state", return_value=[{"key": "id:14", "level_id": "14", "name": "Clubstep"}]), \
                patch.object(self.app.run_stats, "runs_of", return_value=runs):
            self.app._challenge_check(force=True)
            self.assertEqual(self.posts(L.CHALLENGE_BEST_URL), [], "not turned on: nothing sent")
            state = self.app._challenge_state()
            self.assertEqual(state["mine"], {"best": 55.5, "attempts": 2}, "only the runs since it started")
            self.assertEqual((state["level"], state["joined"], state["have_level"]), ("Clubstep", False, True))
            with self.app.cfg_lock:
                self.app.cfg["challenge_join"] = True
            self.app._challenge_check()
            self.assertEqual(self.posts(L.CHALLENGE_BEST_URL), [{"id": 3, "best": 55.5, "attempts": 2}])
            self.app._challenge_send()
            self.assertEqual(len(self.posts(L.CHALLENGE_BEST_URL)), 1, "the same numbers: not again")
        self.assertEqual(self.app._challenge_state()["mine"], {"best": 55.5, "attempts": 2}, "kept a few seconds (asked 4 times a second)")
        self.app._challenge_view = (float("-inf"), None)
        self.assertIsNone(self.app._challenge_state()["mine"], "the level isn't saved here")

    def test_no_challenge(self) -> None:
        self.answers[L.CHALLENGE_URL] = {"challenge": None}
        self.app._challenge_check(force=True)
        self.assertIsNone(self.app._challenge_state())

    # ---- the page
    def test_the_state_carries_it(self) -> None:
        state = self.app.get_state()
        for key in ("discord_roles", "help", "challenge"):
            self.assertIn(key, state)
        self.assertEqual(state["help"], {"signed_in": True, "threads": []})


if __name__ == "__main__":
    unittest.main()
