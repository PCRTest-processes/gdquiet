"""Friends in the GD Quiet Discord (app_friends.py): their messages, /goal and /remind, the Friends
panel, and GD Quiet Watcher showing messages while GD Quiet is closed (friend_watch.py). Never online:
the server's answers are made up here, and no window opens."""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import _isolation  # noqa: E402,F401
from _helpers import BASE_CONFIG, make_app  # noqa: E402

import app_friends as F  # noqa: E402
import background as B  # noqa: E402
import backup  # noqa: E402
import friend_watch as W  # noqa: E402
import live_line  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAGE_TESTS = Path(__file__).resolve().parent / "page"
MESSAGE = {"id": "a1", "kind": "message", "at": 1_798_000_000, "from": "11", "name": "Friend one", "text": "gg on that run"}
REMIND = {"id": "a2", "kind": "remind", "at": 1_798_000_000, "text": "try the drop practice"}
NOBODY = {"friends": [], "requests": [], "sent": [], "blocked": []}


class AppCase(unittest.TestCase):
    def setUp(self) -> None:
        cfg = {**BASE_CONFIG, "level_profiles": {"clubstep": {"name": "Clubstep", "level_id": "14", "best_percent": 62}}}
        self.web_ui, self.app, done = make_app(cfg)
        self.addCleanup(done)
        self.calls: list = []
        self.answers: dict = {}
        self.app.auth = SimpleNamespace(user_id=lambda: "u1", access_token=lambda **k: "tok")
        self.app._signed_in_token = lambda: "tok"
        self.app._link_call = self.link
        self.app.get_state = lambda *a, **k: {}
        self.told: list = []
        self.app.tell_player = lambda text, *args, **k: self.told.append((text.format(*args), k)) or ""
        self.noted: list = []
        self.app._notify = lambda kind, title, text, *args, **k: self.noted.append((title, text.format(*args)))

    def link(self, url, body=None, token=None, timeout=12.0, method=""):
        path = url.split(".com", 1)[1]
        self.calls.append((path, body, method))
        answer = self.answers.get(path.split("?")[0], {})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def inbox(self, *items, **more) -> None:
        self.answers["/v1/inbox"] = {"items": list(items), "requests": 0, "friends": 0, **more}
        self.app._inbox_check(True)


class InboxTests(AppCase):
    def test_a_message_is_kept_shown_calmly_and_said_to_have_arrived(self) -> None:
        self.inbox(MESSAGE)
        self.assertEqual(self.told, [("Friend one: gg on that run", {"overlay": False, "calm": True})])
        self.assertEqual(self.app.cfg["friend_inbox"][0]["text"], "gg on that run")
        self.assertEqual(self.calls[-1][:2], ("/v1/inbox/done", {"ids": ["a1"]}))
        self.inbox(MESSAGE)   # (saying so had failed: the server still has it)
        self.assertEqual(len(self.told), 1)
        self.assertEqual(self.calls[-1][:2], ("/v1/inbox/done", {"ids": ["a1"]}))

    def test_one_the_watcher_showed_is_only_kept(self) -> None:
        self.inbox({**MESSAGE, "shown": True})
        self.assertEqual((self.told, len(self.app.cfg["friend_inbox"])), ([], 1))

    def test_switched_off_friends_are_told_it_cant_be_shown(self) -> None:
        self.app.cfg["friend_messages"] = False
        self.inbox(MESSAGE)
        self.assertIn("popups=0", self.calls[0][0])
        self.assertEqual(self.told, [])
        self.assertEqual(len(self.app.cfg["friend_inbox"]), 1)

    def test_a_reminder(self) -> None:
        self.inbox(REMIND)
        self.inbox(REMIND)   # (still waiting its turn: told once, and the server keeps it)
        self.assertEqual([t for t, _ in self.told], ["Reminder: try the drop practice"])
        self.assertFalse([c for c in self.calls if c[0] == "/v1/inbox/done"])
        self.told[0][1]["shown"]()
        self.assertEqual(self.app._inbox_at, float("-inf"))
        self.inbox(REMIND)
        self.assertEqual(self.calls[-1][:2], ("/v1/inbox/done", {"ids": ["a2"]}))
        self.assertEqual(len(self.told), 1)
        self.app.cfg["popup_on"] = False
        self.inbox({**REMIND, "id": "a3"})
        self.assertEqual(self.noted, [("Reminder", "try the drop practice")])
        self.assertEqual([(m["kind"], m["new"]) for m in self.app.cfg["friend_inbox"]], [("remind", True)] * 2, "in the inbox too, once each")

    def test_one_that_cant_be_read_keeps_nothing_back(self) -> None:
        self.inbox({"id": "bad", "kind": "goal", "days": "soon"}, "junk", MESSAGE)
        self.assertEqual(len(self.told), 1)
        self.assertEqual(self.calls[-1][1], {"ids": ["bad", "a1"]})

    def test_a_new_request_is_said_once(self) -> None:
        self.answers["/v1/friends"] = {**NOBODY, "requests": [{"id": "12", "name": "Friend two"}]}
        self.inbox(requests=1)
        self.inbox(requests=1)
        self.assertEqual([t for t, _ in self.noted], ["Friend request"])
        self.assertIn("Friend two", self.noted[0][1])

    def test_how_often_it_asks(self) -> None:
        asked: list = []
        self.app._inbox_check = asked.append
        self.app._inbox_at = time.monotonic()
        with patch.object(F.online_api, "allowed", return_value=True):
            self.app._play_now = SimpleNamespace(going=False)
            self.app._inbox_tick()
            self.assertEqual(asked, [])
            self.app._play_now = SimpleNamespace(going=True)
            self.app._inbox_tick()        # just opened: right away
            self.app._inbox_tick()
            self.assertEqual(asked, [True])
            self.app._inbox_at -= 100     # nobody to hear from: no hurry
            self.app._inbox_tick()
            self.assertEqual(len(asked), 1)
            self.app._friends_count = 1
            self.app._inbox_tick()
            self.assertEqual(len(asked), 2)
            self.app.auth = SimpleNamespace(user_id=lambda: None)
            self.app._inbox_at = float("-inf")
            self.app._inbox_tick()
            self.assertEqual(len(asked), 2)


    def test_with_a_line_it_asks_when_the_line_says_so(self) -> None:
        asked: list = []
        self.app._inbox_check = asked.append
        self.app._play_now, self.app._friends_count = SimpleNamespace(going=False), 3
        self.app._inbox_line = line = SimpleNamespace(open=True, follow=lambda who, key: followed.append(who))
        followed: list = []
        with patch.object(F.online_api, "allowed", return_value=True):
            self.app._inbox_at = time.monotonic() - 1000
            self.app._inbox_tick()
            self.assertEqual((asked, followed), ([], ["u1"]))
            self.app._inbox_at = float("-inf")     # (what the line does)
            self.app._inbox_tick()
            self.app._inbox_tick()
            self.assertEqual(asked, [False])
            self.app._inbox_popups = True
            self.app.cfg["friend_messages"] = False   # its switch: the server hears it right away
            self.app._inbox_tick()
            self.assertEqual(len(asked), 2)
            self.app._inbox_popups = False
            self.app._inbox_check = lambda playing: 1 / 0
            self.app._inbox_at = float("-inf")
            with self.assertRaises(ZeroDivisionError):
                self.app._inbox_tick()
            self.app._inbox_check = asked.append
            self.app._inbox_at -= 400              # it couldn't ask: not only in half an hour
            self.app._inbox_tick()
            self.assertEqual(len(asked), 3)
            self.app.auth = SimpleNamespace(user_id=lambda: None, access_token=lambda: None)
            self.app._inbox_tick()
        self.assertEqual((followed[-1], line.open), ("", True))


class GoalTests(AppCase):
    GOAL = {"id": "g1", "kind": "goal", "key": "", "name": "clubstep", "level_id": "", "target": 80, "days": 7}

    def test_it_goes_in_the_goals_and_the_bot_hears_when_its_reached(self) -> None:
        self.inbox(self.GOAL)
        goal = self.app.cfg["goals"][0]
        self.assertEqual((goal["level"], goal["target"], goal["discord"]), ("clubstep", 80.0, "g1"))
        self.assertTrue(goal["deadline"])
        self.assertEqual(self.noted[0][0], "Goal from Discord")
        told: list = []
        self.app._discord_goal_reached = lambda g: told.append(g["discord"])
        self.app._goals_check("clubstep")
        self.assertEqual(told, [])
        self.app.cfg["level_profiles"]["clubstep"]["best_percent"] = 84
        self.app._goals_check("clubstep")
        self.app._goals_check("clubstep")
        self.assertEqual(told, ["g1"])

    def test_telling_the_bot_until_it_heard(self) -> None:
        reached = lambda: [c[1] for c in self.calls if c[0] == "/v1/goals/reached"]   # noqa: E731
        self.inbox(self.GOAL)
        self.assertEqual(reached(), [])
        self.app.cfg["level_profiles"]["clubstep"]["best_percent"] = 84
        self.app._inbox_at = 5.0
        self.app._goals_check("clubstep")
        self.assertEqual(self.app._inbox_at, float("-inf"))   # (at the next look, a moment later)
        self.answers["/v1/goals/reached"] = OSError("no internet")
        self.inbox()
        self.answers["/v1/goals/reached"] = {"ok": True}
        self.inbox()
        self.inbox()
        self.assertEqual(reached(), [{"id": "g1"}] * 2)

    def test_its_date_counts_from_when_it_was_set(self) -> None:
        import datetime
        self.inbox({**self.GOAL, "at": time.time() - 5 * 86400})
        self.assertEqual(self.app.cfg["goals"][0]["deadline"], (datetime.date.fromtimestamp(time.time() - 5 * 86400) + datetime.timedelta(days=7)).isoformat())

    def test_a_level_thats_not_here(self) -> None:
        self.inbox({**self.GOAL, "name": "Bloodbath"})
        self.assertFalse(self.app.cfg.get("goals"))
        self.assertIn("couldn't be added", self.noted[0][1])


class PanelTests(AppCase):
    def test_the_lists_and_acting_on_them(self) -> None:
        self.answers["/v1/friends"] = {**NOBODY, "requests": [{"id": "12", "name": "Friend two", "at": 1}]}
        self.answers["/v1/friends/accept"] = {**NOBODY, "friends": [{"id": "12", "name": "Friend two", "at": 1}]}
        with patch.object(F.online_api, "allowed", return_value=True):
            self.assertEqual(self.app.get_friends()["requests"], [{"id": "12", "name": "Friend two"}])
            view = self.app.friend_act("accept", "12")
        self.assertEqual((view["friends"][0]["name"], view["requests"], view["error"]), ("Friend two", [], ""))
        asked = len(self.calls)
        self.app.friend_act("delete", "12")
        self.app.friend_act("accept", "../x")
        self.assertEqual(len(self.calls), asked)

    def test_blocking_takes_their_messages_away(self) -> None:
        self.inbox(MESSAGE, {**MESSAGE, "id": "b", "from": "99"})
        self.app.friend_act("block", "11")
        self.assertEqual([m["from"] for m in self.app.cfg["friend_inbox"]], ["99"])

    def test_messages_never_leave_this_pc_or_reach_the_page_with_the_settings(self) -> None:
        self.inbox(MESSAGE)
        private = {"friend_inbox", "inbox_had", "background_messages_key_enc", "background_messages"}
        self.assertLessEqual(private, set(backup.THIS_PC_KEYS))
        self.assertLessEqual(private - {"background_messages"}, set(self.app.PAGE_SKIPS_CFG))
        self.assertLessEqual(private - {"background_messages"}, set(self.app.PAGE_NEVER_SETS))


class EnvelopeTests(AppCase):
    """The inbox at the top of GD Quiet (app-inbox.js)."""

    def test_new_until_its_opened(self) -> None:
        self.app.cfg["friend_inbox"] = [{"from": "11", "name": "Friend one", "text": "from before 9.0.2", "at": 1}]
        self.assertEqual(self.app._inbox_state()[0], 0)
        self.inbox(MESSAGE, {"id": "g", "kind": "goal", "at": 5, "key": "clubstep", "name": "Clubstep", "target": 80})
        self.assertEqual(self.app._inbox_state()[0], 1, "a goal is one you set yourself")
        self.app._friends_list = {**NOBODY, "requests": [{"id": "12", "name": "Friend two"}]}
        before = self.app._inbox_state()
        self.assertEqual(before[0], 2)
        asked = len(self.calls)
        view = self.app.get_inbox(True)
        self.assertEqual([(m["kind"], m["new"]) for m in view["items"]], [("goal", False), ("message", True), ("message", False)])
        self.assertEqual(view["requests"], [{"id": "12", "name": "Friend two"}])
        self.assertEqual(self.app._inbox_state(), [1, before[1]], "read; the request still wants an answer")
        self.assertEqual(self.app.clear_friend_messages()["messages"], [])
        self.assertEqual([m["kind"] for m in self.app.cfg["friend_inbox"]], ["goal"])
        self.assertEqual((self.app.clear_inbox()["items"], len(self.app.clear_inbox()["requests"])), ([], 1))
        self.assertEqual(len(self.calls), asked, "never asked online")

    def test_the_last_thirty_and_signed_out(self) -> None:
        self.inbox(*[{**MESSAGE, "id": f"m{i}", "text": str(i)} for i in range(35)])
        self.assertEqual([m["text"] for m in self.app.cfg["friend_inbox"]], [str(i) for i in range(5, 35)])
        self.app.auth = SimpleNamespace(user_id=lambda: "", access_token=lambda **k: "")
        self.app._friends_list = {**NOBODY, "requests": [{"id": "12", "name": "Friend two"}]}
        self.assertEqual((self.app.get_inbox()["signed_in"], self.app.get_inbox()["requests"]), (False, []))

    @unittest.skipUnless(shutil.which("node") and (PAGE_TESTS / "node_modules" / "jsdom").is_dir(), "needs Node and jsdom (npm ci --prefix tests/page)")
    def test_on_the_page(self) -> None:
        del self.app.get_state
        older = [{**MESSAGE, "id": f"o{i}", "at": 1_797_000_000 + i, "text": f"older {i}"} for i in range(3)]
        self.inbox(*older)
        self.app.get_inbox(True)
        self.inbox(REMIND, {**MESSAGE, "text": "<i>gg</i> on that run"})
        self.app._friends_list = {**NOBODY, "requests": [{"id": "12", "name": "Friend two"}]}
        self.app.cfg.update(first_guide_done=True, features_picked=True)
        account = SimpleNamespace(user_id=lambda: "u1", access_token=lambda **k: "tok", to_state=lambda: {}, configured=True)
        self.app.auth = account
        data = {"state": self.app.get_state(True, True), "inbox": self.app.get_inbox()}
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "data.json").write_text(json.dumps(data, default=str), encoding="utf-8")
            out = subprocess.run(["node", str(PAGE_TESTS / "inbox.mjs"), str(ROOT / "app" / "ui" / "index.html"), str(Path(folder) / "data.json")],
                                 cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        saw = result["saw"]
        self.assertEqual(saw["closed"], [False, "2", "Inbox: 2 new", 0])
        self.assertEqual(saw["opened"], [True, [["Friend two", "Wants to be friends", True], ["Friend one", "<i>gg</i> on that run", True],
                                                ["Friend one", "older 2", False], ["Friend one", "older 1", False]], "See all", ["get_inbox", True]])
        self.assertEqual((saw["markup"], saw["badge"]), (0, "1"), "a message never becomes a part of the page; the request is still there to answer")
        self.assertEqual(saw["all"], [5, "Open Friends"])
        self.assertEqual(saw["live"], ["Wants to be friends", "hi", "<i>gg</i> on that run"])
        self.assertEqual(saw["answered"], [["friend_act", "accept", "12"], "Friend two"])
        self.assertEqual((saw["escape"], saw["again"], saw["click"]), (False, [0, ""], [True, False]))
        self.assertEqual(saw["cleared"], [0, False, True, "Open Friends"])
        self.assertEqual(saw["friends"], [False, True])


class CalmTests(unittest.TestCase):
    """A friend's message waits while you're far into a level; the others don't wait for it."""

    def test_reminders_are_never_pushed_out_by_other_messages(self) -> None:
        _web_ui, app, done = make_app()
        self.addCleanup(done)
        with patch.dict("os.environ"), patch("app_popup.threading.Thread"):
            __import__("os").environ.pop("GDQUIET_NO_POPUPS", None)
            for n in range(8):
                app.tell_player(f"reminder {n}", overlay=False, calm=True, shown=lambda: None)
            for n in range(9):
                app.tell_player(f"message {n}", overlay=False)
        texts = [m["text"] for m in app._popup_waiting]
        app._popup_waiting = []
        self.assertEqual(texts, [f"reminder {n}" for n in range(8)] + [f"message {n}" for n in range(3, 9)])

    def test_far(self) -> None:
        _web_ui, app, done = make_app()
        self.addCleanup(done)
        with patch.object(app, "_popup_nothing_played", return_value=True):
            self.assertFalse(app._popup_far())
        with patch.object(app, "_popup_nothing_played", return_value=False):
            app._last_percent_seen_at = time.monotonic()
            for percent, far in ((3.0, False), (19.0, False), (20.0, True), (97.0, True)):
                app._last_percent_value = percent
                self.assertEqual(app._popup_far(), far, percent)
            app._last_percent_seen_at = None   # (a level without a %, as platformers are)
            self.assertTrue(app._popup_far())


class WatcherSwitchTests(AppCase):
    def test_it_needs_the_watcher_and_gets_a_key_only_this_account_can_read(self) -> None:
        self.answers["/v1/inbox/key"] = {"key": "gdqm_" + "a" * 48}
        self.app.set_background_messages(True)
        self.assertFalse(self.app.cfg["background_messages"])
        self.app.cfg.update(background_on=True, background_terms=B.TERMS_VERSION)
        self.app.set_setting("background_messages", True)
        self.assertTrue(self.app.cfg["background_messages"])
        stored = self.app.cfg["background_messages_key_enc"]
        self.assertNotIn("gdqm_", stored + base64.b64decode(stored).decode("latin-1"))
        self.assertEqual(W.open_key(stored), "gdqm_" + "a" * 48)
        with patch.object(F.online_api, "allowed", return_value=True):
            self.app.set_setting("background_messages", False)
            for _ in range(100):
                if self.calls[-1][2] == "DELETE":
                    break
                time.sleep(0.02)
        self.assertEqual(self.calls[-1], ("/v1/inbox/key", None, "DELETE"))
        self.assertEqual((self.app.cfg["background_messages"], self.app.cfg["background_messages_key_enc"]), (False, ""))

    def test_the_key_is_read_whatever_types_others_gave_windows_functions(self) -> None:
        import ctypes

        from auth import _dpapi
        stored = base64.b64encode(_dpapi(b"gdqm_x", protect=True)).decode()
        shared = ctypes.windll.crypt32.CryptUnprotectData
        before, shared.argtypes = shared.argtypes, [ctypes.c_int] * 7
        try:
            self.assertEqual(W.open_key(stored), "gdqm_x")
        finally:
            shared.argtypes = before

    def test_no_key_means_its_not_on(self) -> None:
        self.app.cfg.update(background_on=True, background_terms=B.TERMS_VERSION)
        self.answers["/v1/inbox/key"] = OSError("Couldn't reach GD Quiet's server.")
        self.app.set_background_messages(True)
        self.assertFalse(self.app.cfg["background_messages"])


class FakeLine:
    def __init__(self) -> None:
        self.open, self.who = False, None

    def follow(self, who, key, now=None) -> None:
        self.who = who
        assert key() == who or not who

    def close(self) -> None:
        self.who = None


class FakeWindow:
    def __init__(self) -> None:
        self.rect = None
        self.shown: list = []

    def open(self, text, spot) -> bool:
        self.shown.append(text)
        self.rect = (0, 0, 1, 1)
        return True

    def pump(self) -> None:
        pass

    def close(self) -> None:
        self.rect = None


class WatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.calls: list = []
        self.answer = (200, {"items": [MESSAGE, REMIND]})
        self.heard: object = (200, {})

        def asked(method, path, key, body, version):
            self.calls.append((method, path, body))
            if isinstance(self.answer, Exception):
                raise self.answer
            if method == "POST" and isinstance(self.heard, Exception):
                raise self.heard
            return self.answer if method == "GET" else self.heard

        self.line = FakeLine()
        self.m = W.FriendMessages("9.9.9", asked, line=self.line)
        self.m.window = FakeWindow()
        self.m.key = "gdqm_x"
        spot = patch.object(W.popup, "find_spot", return_value=(0, 0, 1.0))
        spot.start()
        self.addCleanup(spot.stop)

    def test_shown_one_after_the_other_then_said_to_be_read(self) -> None:
        self.m.free = self.m.playing = True
        heard: list = []
        with patch.object(W.popup, "chime", lambda: heard.append(1)):
            self.m.step(0)
            self.m.step(1)
        self.assertEqual((self.m.window.shown, heard), (["Friend one: gg on that run"], [1]))
        self.m.step(3)
        self.assertEqual(len(self.calls), 1)      # (still up)
        self.m.window.rect = None                 # it went by itself
        self.m.step(9)
        self.assertEqual(self.calls[-1], ("POST", "/v1/inbox/done", {"ids": ["a1"]}))
        self.m.step(10)
        self.assertEqual(self.m.window.shown[-1], "try the drop practice")

    def test_on_the_games_screen_while_its_open(self) -> None:
        self.m.free = self.m.playing = True
        self.m.game, self.m.settings = lambda: 77, lambda: {"popup_screen": "ab"}
        with patch.object(W.popup, "window_of", side_effect=lambda pid: (pid, 0, 0, 0)):
            self.m.step(0)
            self.m.step(1)
            _text, game, over, pick = W.popup.find_spot.call_args[0]
            self.assertEqual((game(), over, pick.screen), ((77, 0, 0, 0), True, "ab"))
            self.m.playing = False
            self.assertIsNone(game())

    def test_a_reminder_waits_for_the_next_time_once_the_game_is_closed(self) -> None:
        self.answer = (200, {"items": [REMIND]})
        self.m.playing = True
        self.m.step(0)
        self.m.playing, self.m.free = False, True
        self.m.step(1)
        self.assertEqual((self.m.window.shown, self.m.waiting, [c[0] for c in self.calls]), ([], [], ["GET"]))

    def test_shown_once_even_if_the_server_doesnt_hear_it(self) -> None:
        self.answer, self.m.free = (200, {"items": [MESSAGE]}), True
        for self.heard in (OSError("no internet"), (500, None), (200, {})):
            for t in range(4):
                self.m.window.rect = None
                self.m.step(1000 * (len(self.calls) + 1) + t * 10)
        self.assertEqual(self.m.window.shown, ["Friend one: gg on that run"])
        self.assertEqual(self.m.untold, [])
        self.assertGreaterEqual([c[0] for c in self.calls].count("POST"), 3)

    def test_never_in_a_level(self) -> None:
        self.m.step(0)
        for t in range(1, 50):
            self.m.step(t)
        self.assertEqual(self.m.window.shown, [])
        self.m.free = True
        self.m.step(50)
        self.m.free = False                       # a level was opened right after it came up
        self.m.step(51)
        self.assertIsNone(self.m.window.rect)
        self.assertEqual([c[0] for c in self.calls], ["GET"])
        self.m.free = True
        self.m.step(52)
        self.assertEqual(self.m.window.shown, ["Friend one: gg on that run"] * 2)

    def test_how_often_and_when_it_stops(self) -> None:
        self.answer = (200, {"items": []})
        for t in range(0, 601, 10):
            self.m.step(t)
        self.assertEqual(len(self.calls), 3)      # (0, 300 and 600 s)
        self.m.playing = True
        for t in range(610, 731, 10):
            self.m.step(t)
        self.assertEqual(len(self.calls), 5)
        self.answer = OSError("no internet")
        self.m.step(1000)
        self.answer = (401, None)
        self.m.step(2000)
        self.assertEqual(len(self.calls), 7)
        for t in range(3000, 9000, 500):          # its key isn't known any more: never again
            self.m.step(t)
        self.assertEqual(len(self.calls), 7)

    def test_with_a_line_it_asks_when_the_line_says_so(self) -> None:
        self.answer, self.line.open = (200, {"items": []}), True
        self.m.playing = True
        for t in range(0, 1801, 10):
            self.m.step(t)
        self.assertEqual((len(self.calls), self.line.who), (2, "gdqm_x"))   # (0 and 1800 s)
        self.answer, self.m.free = (200, {"items": [MESSAGE]}), True
        self.m._new()
        self.m.step(1811)
        self.m.step(1811.5)
        self.assertEqual(self.m.window.shown, ["Friend one: gg on that run"])
        self.m.window.rect = None
        self.answer = OSError("no internet")                                # it couldn't ask: not only in half an hour
        self.m.step(1830)
        self.m._new()
        self.m.step(1831)
        before = len(self.calls)
        self.m.step(1900)
        self.assertGreater(len(self.calls), before)
        self.answer = (401, None)
        self.m._new()
        self.m.step(1901)
        self.m.step(1902)
        self.assertEqual(self.line.who, "")                                 # its key isn't known any more
        self.m.close()
        self.assertIsNone(self.line.who)

    def test_the_tests_never_go_online(self) -> None:
        with self.assertRaises(OSError):
            live_line.WebSocket("k", "x")
        with self.assertRaises(OSError):
            W.ask("GET", "/v1/inbox", "k")

    def test_the_watcher_only_has_it_with_the_switch_on(self) -> None:
        watcher = B.Background.__new__(B.Background)
        watcher.messages, watcher.reader, watcher.version, watcher._game_open = None, None, "9.9.9", False
        watcher._settings = {"background_messages": False, "background_messages_key_enc": "abc"}
        watcher._follow_messages()
        self.assertIsNone(watcher.messages)
        watcher._settings["background_messages"] = True
        watcher._follow_messages(False)
        self.assertIsNone(watcher.messages)
        followed: list = []
        with patch.object(W, "FriendMessages", return_value=SimpleNamespace(follow=lambda *a: followed.append(a))):
            watcher._follow_messages()
            watcher._game_open = True
            watcher._follow_messages()            # open, and it doesn't read the game: it can't know, so it waits
            watcher.reader = SimpleNamespace(in_level=True)
            watcher._follow_messages()
            watcher.reader = SimpleNamespace(in_level=False)
            watcher._follow_messages()
            watcher._follow_messages(False)
        self.assertEqual(followed, [("abc", False, True), ("abc", True, False), ("abc", True, False), ("abc", True, True), ("", True, True)])


if __name__ == "__main__":
    unittest.main()
