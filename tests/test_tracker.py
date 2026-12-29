"""The Tracker add-on (addons/tracker): your levels in a Google Sheet. What gets written, the sign-in,
syncing on its own, and the move from the tab it was up to 8.7.3. No network: Google is a stand-in."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "addons" / "tracker"
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(FOLDER / "app"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401
from _helpers import make_app  # noqa: E402

import addons  # noqa: E402
import backup  # noqa: E402
import config  # noqa: E402
import i18n_strings as I  # noqa: E402
import rules  # noqa: E402
import trk_sheets as ss  # noqa: E402
import trk_tracker  # noqa: E402

# The header row of the developer's own sheet (typos and line breaks included).
THEIR_HEADER = ["Level", "Best from 0  \n(link video if \npossible)", "StartPOS Best\n (link video if \npossible)",
                "Attempts ", "DIfficulity ", "Status", "Rated (top #)\nWebsite  "]
OPTS = {"add": "played", "best": True, "startpos": True, "attempts": True, "difficulty": True}


def level(key, name, **kw):
    base = {"key": key, "name": name, "level_id": None, "best": None, "sp_start": None, "attempts": 0,
            "gd_attempts": None, "difficulty": None, "beaten": False}
    base.update(kw)
    return base


def writes(plan):
    return {d["range"].split("!")[1]: d["values"][0][0] if len(d["values"][0]) == 1 else d["values"][0] for d in plan["data"]}


class ColumnTests(unittest.TestCase):
    def test_reads_the_developers_sheet(self) -> None:
        self.assertEqual(ss.find_columns(THEIR_HEADER), {"name": 0, "best": 1, "startpos": 2, "attempts": 3, "difficulty": 4})

    def test_reads_the_template(self) -> None:
        self.assertEqual(ss.find_columns(ss.HEADERS), {"name": 0, "best": 1, "startpos": 2, "attempts": 3, "difficulty": 4})

    def test_links(self) -> None:
        sid = "1yctPNsiqAxUNnNMZz3czLxL7GlgHnUabOMxBrHpAYqo"
        self.assertEqual(ss.parse_sheet_id(f"https://docs.google.com/spreadsheets/d/{sid}/edit?usp=sharing"), sid)
        self.assertEqual(ss.parse_sheet_id(sid), sid)
        self.assertIsNone(ss.parse_sheet_id("https://example.com/nope"))


class PlanTests(unittest.TestCase):
    def test_a_new_level_goes_under_the_last_one(self) -> None:
        rows = [["Stereo Madness", 100, "-", 79, "Easy", "Finished", "-"], ["", "", "", "", "", "Not ready", "-"]]
        lv = level("id:1", "Bloodbath", best=42.5, sp_start=30, attempts=12, difficulty="extreme_demon")
        plan = ss.plan_sync(THEIR_HEADER, rows, [lv], OPTS, {}, "Sam")
        self.assertEqual(writes(plan), {"A3": "Bloodbath", "B3": 42.5, "C3": "30-100", "D3": 12, "E3": "Extreme 😈"})
        self.assertEqual(plan["added"], 1)

    def test_numbers_only_go_up_and_text_is_left_alone(self) -> None:
        rows = [["Bloodbath", 60, "https://youtu.be/x", 5000, "Extreme 😈"]]
        lv = level("id:1", "bloodbath", best=42.0, sp_start=10, attempts=50, gd_attempts=4000, difficulty="insane_demon")
        plan = ss.plan_sync(THEIR_HEADER, rows, [lv], OPTS, {}, "Sam")
        self.assertEqual(plan["data"], [])            # lower best, link in StartPOS, lower count, own difficulty

    def test_raises_best_and_startpos(self) -> None:
        rows = [["Bloodbath", 30, "40-100", "", ""]]
        lv = level("id:1", "Bloodbath", best=55.0, sp_start=25.0, difficulty="extreme_demon")
        self.assertEqual(writes(ss.plan_sync(THEIR_HEADER, rows, [lv], OPTS, {}, "Sam")),
                         {"B2": 55, "C2": "25-100", "E2": "Extreme 😈"})

    def test_attempts_are_added_to_a_count_you_typed(self) -> None:
        rows = [["Clubstep", 100, "55-100", 2417, "Demon"]]
        first = ss.plan_sync(THEIR_HEADER, rows, [level("id:2", "Clubstep", attempts=10)], OPTS, {}, "Sam")
        self.assertEqual(first["data"], [])          # first time: GD Quiet starts counting from your number
        again = ss.plan_sync(THEIR_HEADER, rows, [level("id:2", "Clubstep", attempts=25)], OPTS, first["memory"], "Sam")
        self.assertEqual(writes(again), {"D2": 2432})   # 15 new attempts

    def test_gd_s_own_count_wins_when_higher(self) -> None:
        rows = [["Clubstep", 100, "", 2417, "Demon"]]
        plan = ss.plan_sync(THEIR_HEADER, rows, [level("id:2", "Clubstep", attempts=3, gd_attempts=2500)], OPTS, {}, "Sam")
        self.assertEqual(writes(plan), {"D2": 2500})

    def test_which_levels_get_a_row(self) -> None:
        levels = [level("a", "Played", best=5.0), level("b", "Never played"),
                  level("c", "A demon", attempts=3, difficulty="hard_demon"), level("d", "Beaten", best=100.0, beaten=True)]
        names = lambda mode: [c["level"] for c in ss.plan_sync(["Level"], [], levels, {**OPTS, "add": mode}, {}, "x")["changes"]]  # noqa: E731
        self.assertEqual(names("played"), ["Played", "A demon", "Beaten"])
        self.assertEqual(names("demons"), ["A demon"])
        self.assertEqual(names("beaten"), ["Beaten"])
        self.assertEqual(names("none"), [])

    def test_main_level_demons_are_plain_demon(self) -> None:
        self.assertEqual(ss.sheet_difficulty({"difficulty": "hard_demon", "level_id": "14"}), "Demon")
        self.assertEqual(ss.sheet_difficulty({"difficulty": "hard_demon", "level_id": "999"}), "Hard 😈")
        self.assertEqual(ss.sheet_difficulty({"difficulty": "auto"}), "")

    def test_template_rows_past_the_formulas_get_them(self) -> None:
        plan = ss.plan_sync(ss.HEADERS, [], [level("a", "New", best=5.0)], OPTS, {}, "Levels", formulas_in=[])
        self.assertIn("F2:H2", " ".join(d["range"] for d in plan["data"]))

    def test_a_sheet_without_a_level_column(self) -> None:
        with self.assertRaises(ss.SheetsError):
            ss.plan_sync(["Name of thing", "Score"], [], [], OPTS, {}, "x")


class TemplateTests(unittest.TestCase):
    def test_no_ones_levels_in_it(self) -> None:
        values = ss.template_values()
        self.assertEqual(values[0], ss.HEADERS)
        self.assertTrue(all(row[:5] == ["", "", "", "", ""] for row in values[1:]))

    def test_the_status_formula_matches_the_original(self) -> None:
        status, rated, sort = ss.row_formulas(7)
        self.assertEqual(status, '=IF(B7=100, "Finished", IF(OR(C7="", C7="-", NOT(ISNUMBER(B7))), "Not ready", '
                                 'IFERROR(IF(VALUE(REGEXEXTRACT(TO_TEXT(C7), "\\d+")) <= B7, "Ready", "Not ready"), '
                                 'IF(VALUE(C7) <= B7, "Ready", "Not ready"))))')
        self.assertEqual(rated, '=IF(LEFT(LOWER(TRIM(E7)),7)="extreme", "", "-")')
        self.assertIn('"extreme 😈"', sort)

    def test_dropdown_has_every_difficulty(self) -> None:
        rule = next(r for r in ss.template_requests(0) if "setDataValidation" in r)["setDataValidation"]["rule"]
        self.assertEqual([v["userEnteredValue"] for v in rule["condition"]["values"]], ss.SHEET_DIFFICULTIES)


def wait_for(check, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return bool(check())


class FakeGoogle(ss.Google):
    """Google Sheets in memory: the developer's sheet's layout, a few rows."""

    def __init__(self) -> None:
        super().__init__("tok")
        self.rows = [THEIR_HEADER, ["Stereo Madness", "100", "-", "79", "Easy", "Finished", "-"],
                     ["Clubstep", "100", "55-100", "2417", "Demon", "Finished", "-"]]
        self.written: list = []
        self.fails: Exception | None = None

    def values(self, sheet_id, rng, render="FORMATTED_VALUE"):
        if self.fails is not None:
            raise self.fails
        if render == "FORMULA":
            # Like the real sheet: the formulas go on past the last level.
            return [r[:5] + ["=IF(...)", "=IF(...)", "=LET(...)"] for r in self.rows[1:]] + \
                [["", "", "", "", "", "=IF(...)", "=IF(...)", "=LET(...)"]] * 20
        return self.rows

    def write(self, sheet_id, data):
        self.written.extend(data)


SHEET = {"tracker_sheet_id": "s" * 44, "tracker_sheet_title": "My levels", "tracker_tab": "Sam", "tracker_enabled": True}
LEVELS = {
    "id:14": {"name": "Clubstep", "level_id": "14", "best_percent": 100.0, "attempts": 5, "difficulty": "hard_demon"},
    "id:99": {"name": "Bloodbath (99)", "level_id": "99", "best_percent": 12.0, "attempts": 30, "difficulty": "extreme_demon"},
}


class AddonCase(unittest.TestCase):
    """The add-on in a GD Quiet of its own, with nothing that reaches Google or a browser."""

    def setUp(self) -> None:
        env = patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp(), addons.DEV_DIR_ENV: str(FOLDER)})
        env.start()
        self.addCleanup(env.stop)
        addons.reset()
        self.addCleanup(addons.reset)
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.part = self.app._addon_parts["tracker"]
        self.api = self.web_ui.WebApi(self.app)
        self.opened: list[str] = []
        browser = patch.object(trk_tracker.webbrowser, "open", side_effect=self.opened.append)
        browser.start()
        self.addCleanup(browser.stop)

    def connect(self, **cfg: Any) -> FakeGoogle:
        """Signed in, with a sheet: the stand-in Google it now talks to."""
        google = FakeGoogle()
        self.app.cfg["tracker_google_scope"] = trk_tracker.FILES
        self.app._set_secret("google_refresh_enc", google.refresh_token)
        self.part._google = google
        with self.app.cfg_lock:
            self.app.cfg.update(json.loads(json.dumps({**SHEET, "level_profiles": LEVELS, **cfg})))
        return google

    def idle(self) -> None:
        self.assertTrue(wait_for(lambda: not self.part.busy), self.part.busy)


class AddonTests(AddonCase):
    def test_the_manifest(self) -> None:
        manifest = json.loads((FOLDER / "addon.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["id"], manifest["entry"], manifest["tab"]["page"]), ("tracker", "trk_tracker", "tracker"))
        self.assertNotIn("beta", manifest, "it was in GD Quiet itself from 7.1.0 to 8.7.3")
        self.assertTrue(addons.safe_svg(manifest["tab"]["icon"]))
        self.assertEqual(addons.problems, {})

    def test_off_until_turned_on(self) -> None:
        self.assertIs(trk_tracker.DEFAULTS["tracker_enabled"], False)
        self.assertIs(self.app.cfg["tracker_enabled"], False)

    def test_startpos_best_and_copies(self) -> None:
        with self.app.cfg_lock:
            self.app.cfg["level_profiles"] = {
                "id:1": {"name": "Bloodbath", "level_id": "1", "best_percent": 40.0, "attempts": 9},
                "bloodbath startpos": {"name": "Bloodbath Startpos", "best_percent": 100.0},
            }
        self.app._note_startpos_complete("id:1", 50.0)
        self.app._note_startpos_complete("bloodbath startpos", 31.2)
        self.app._note_startpos_complete("id:1", 60.0)            # higher: not a better start
        levels = self.part.levels()
        self.assertEqual([lv["name"] for lv in levels], ["Bloodbath"])   # the copy feeds its level
        self.assertEqual(levels[0]["sp_start"], 31.2)
        self.assertEqual(levels[0]["best"], 40.0)

    def test_a_startpos_copy_without_its_level_still_gets_that_levels_row(self) -> None:
        with self.app.cfg_lock:
            self.app.cfg["level_profiles"] = {"sonic wave startpos": {"name": "Sonic Wave Startpos", "best_percent": 100.0}}
        self.app._note_startpos_complete("sonic wave startpos", 44.0)
        self.assertEqual([(lv["name"], lv["best"], lv["sp_start"]) for lv in self.part.levels()], [("Sonic Wave", None, 44.0)])

    def test_the_pages_3d_board_gets_your_best_levels(self) -> None:
        with self.app.cfg_lock:
            self.app.cfg["level_profiles"] = {
                f"id:{i}": {"name": f"Level {i}", "level_id": str(i), "best_percent": float(i * 10), "attempts": i}
                for i in range(1, 11)} | {
                "id:99": {"name": "Beaten one", "level_id": "99", "gd_best": 100.0, "gd_attempts": 4000},
                "id:98": {"name": "Never got far", "level_id": "98", "attempts": 3}}
        t = self.api.addon_call("tracker", "state", [])
        self.assertEqual(len(t["top"]), 8, "the board's eight bars")
        self.assertEqual([lv["name"] for lv in t["top"][:3]], ["Beaten one", "Level 10", "Level 9"], "best first")
        self.assertEqual((t["top"][0]["beaten"], t["top"][0]["attempts"]), (True, 4000), "the game's own count")
        self.assertNotIn("Never got far", [lv["name"] for lv in t["top"]], "no best yet: no bar")
        self.assertEqual((t["levels_total"], t["levels_beaten"]), (12, 2), "Level 10 (100%) is beaten too")

    def test_page_never_sees_or_sets_the_sign_in(self) -> None:
        self.app._set_secret("google_refresh_enc", "refresh-token")
        self.assertNotIn("google_refresh_enc", self.api.get_state(False, True)["cfg"])
        self.assertNotIn("tracker_memory", self.api.get_state(False, True)["cfg"])
        self.api.set_setting("google_refresh_enc", "evil")
        self.assertEqual(self.app._secret("google_refresh_enc"), "refresh-token")
        self.api.set_setting("tracker_sheet_id", "x" * 40)
        self.assertEqual(self.app.cfg["tracker_sheet_id"], "")
        t = self.api.addon_call("tracker", "state", [])
        self.assertTrue(t["connected"])
        self.assertNotIn("refresh-token", repr(t))
        # Its choices, only as one of their own answers.
        self.api.set_setting("tracker_add", "demons")
        self.api.set_setting("tracker_when", "whenever")
        self.assertEqual((self.app.cfg["tracker_add"], self.app.cfg["tracker_when"]), ("demons", "after_level"))
        for inside in ("sync", "levels", "sync_by_itself", "close", "_client"):
            self.assertNotIn(inside, self.part.PAGE_METHODS)

    def test_the_sign_in_and_which_sheet_it_is_stay_on_this_pc(self) -> None:
        """The privacy page says so: nothing about your sheets is sent to GD Quiet's developer."""
        self.connect()
        for _with_and_without_the_addon in range(2):
            self.assertLessEqual(set(trk_tracker._ITS_SHEET), set(backup.THIS_PC_KEYS))
            for sent in (backup.cloud_settings(self.app.cfg), backup.shareable_config(self.app.cfg)):
                self.assertNotIn("s" * 44, json.dumps(sent))
                self.assertNotIn("My levels", json.dumps(sent))
            addons.reset()
        self.assertNotIn("s" * 44, self.app.get_diagnostics())

    def test_a_reset_keeps_the_sheet_and_puts_the_choices_back(self) -> None:
        self.connect(tracker_add="demons", tracker_fill_best=False, tracker_memory={"id:14": {"attempts": 5}}, tracker_last_sync=5.0)
        self.app.reset_defaults()
        cfg = self.app.cfg
        self.assertEqual((cfg["tracker_sheet_id"], cfg["tracker_tab"], cfg["tracker_memory"], cfg["tracker_last_sync"]),
                         ("s" * 44, "Sam", {"id:14": {"attempts": 5}}, 5.0))
        self.assertEqual(self.app._secret("google_refresh_enc"), "tok")
        self.assertEqual((cfg["tracker_enabled"], cfg["tracker_add"], cfg["tracker_fill_best"]), (False, "played", True))


class SignInTests(AddonCase):
    def test_a_sign_in_for_every_spreadsheet_isnt_used_again(self) -> None:
        """Up to 1.0.0 it could open all of them: given back, and the sheet stays set for connecting again."""
        for drive in ("", "drive-token"):
            with self.subTest(drive=drive), patch.object(ss, "revoke") as revoke:
                self.connect(tracker_google_scope="")
                self.app._set_secret("svb_drive_refresh_enc", drive)
                part = trk_tracker.Tracker(self.app)
                self.addCleanup(part.close)
                t = part.state()
                self.assertEqual((t["connected"], t["sheet"]["id"]), (False, "s" * 44))
                self.assertIn("Connect Google again", t["status"])
                self.assertEqual(self.app._secret("google_refresh_enc"), "")
                # (Google may take back Save backup's Google Drive with it.)
                self.assertEqual(wait_for(lambda: revoke.called, 0.3 if drive else 5), not drive)
        self.connect()
        with patch.object(ss, "revoke") as revoke:
            part = trk_tracker.Tracker(self.app)
            self.addCleanup(part.close)
            self.assertTrue(part.state()["connected"], "the new kind stays")
            self.assertFalse(revoke.called)

    def signed_in(self) -> None:
        with patch.object(ss, "sign_in", return_value="r"):
            self.part.connect()
            self.assertTrue(wait_for(lambda: self.part._signing_in is None))

    def test_connecting_then_a_sheet_comes_next(self) -> None:
        self.signed_in()
        self.assertTrue(self.part.state()["connected"])
        self.assertFalse(self.app.cfg["tracker_enabled"], "nothing to update yet")
        self.assertIn("make a sheet", self.part.status)

    def test_reconnecting_google_turns_it_on_again(self) -> None:
        self.connect()
        with patch.object(ss, "revoke"):
            self.part.disconnect()
        self.assertFalse(self.app.cfg["tracker_enabled"])
        info = {"title": "My levels", "tabs": [{"id": 0, "title": "Notes"}, {"id": 1, "title": "Sam"}]}
        with patch.object(ss, "pick", return_value=("r2", "s" * 44)) as pick, patch.object(ss.Google, "sheet_info", return_value=info):
            self.part.connect()
            self.idle()
        self.assertEqual(pick.call_args.args[2], "s" * 44, "Google's page shows just the sheet it had")
        self.assertTrue(self.app.cfg["tracker_enabled"])
        self.assertEqual((self.app._secret("google_refresh_enc"), self.app.cfg["tracker_tab"]), ("r2", "Sam"))
        self.assertEqual(self.app.cfg["tracker_google_scope"], trk_tracker.FILES)
        self.assertIn("keeps your sheet updated again", self.part.status)

    def test_disconnect_forgets_and_revokes(self) -> None:
        self.connect()
        with patch.object(ss, "revoke") as revoke:
            self.api.addon_call("tracker", "disconnect", [])
            self.assertTrue(wait_for(lambda: revoke.called))
        revoke.assert_called_once_with("tok")
        self.assertEqual(self.app._secret("google_refresh_enc"), "")
        self.assertFalse(self.app.cfg["tracker_enabled"])
        self.assertEqual(self.app.cfg["tracker_sheet_id"], "s" * 44, "still set, for when you connect again")

    def test_cancelling(self) -> None:
        with patch.object(ss, "sign_in", side_effect=lambda _open, cancel: cancel.wait(5) and "" or self.stop()):
            self.part.connect()
            self.assertTrue(self.part.state()["signing_in"])
            self.assertIs(self.part.connect()["signing_in"], True, "one at a time")
            self.part.cancel_sign_in()
            self.assertTrue(wait_for(lambda: self.part._signing_in is None))
        self.assertEqual(self.part.status, "Sign-in cancelled.")
        self.assertFalse(self.part.state()["connected"])

    def stop(self) -> str:
        raise ss.SheetsError("Sign-in cancelled.")

    def test_not_set_up_says_so(self) -> None:
        with patch.object(ss, "client_settings", return_value=("", "")):
            with self.assertRaises(ss.SheetsError):
                ss.sign_in(lambda url: None, threading.Event())
            self.assertFalse(self.part.state()["configured"])

    def test_an_idle_connection_doesnt_hold_up_googles_answer(self) -> None:
        self.assertTrue(ss._Callback.timeout and ss._Callback.timeout <= 60)

    def test_the_whole_sign_in_with_googles_page_answered(self) -> None:
        """Google's page sends the answer to the listener on 127.0.0.1; the code is traded in with PKCE."""
        import urllib.parse
        import urllib.request

        asked: list[dict[str, str]] = []

        def tokens(url: str, fields: dict[str, str]) -> dict[str, Any]:
            asked.append({"url": url, **fields})
            return {"refresh_token": "lasting", "scope": ss.SCOPE}

        def browser(url: str) -> None:
            query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            self.assertEqual((query["scope"], query["code_challenge_method"], query["access_type"]), (ss.SCOPE, "S256", "offline"))
            self.assertRegex(query["redirect_uri"], r"^http://127\.0\.0\.1:\d+$")
            back = urllib.parse.urlencode({"code": "c0de", "state": query["state"], "scope": ss.SCOPE})
            threading.Thread(target=lambda: pages.append(urllib.request.urlopen(f"{query['redirect_uri']}/?{back}", timeout=5).read().decode()),
                             daemon=True).start()

        pages: list[str] = []
        with patch.object(ss, "client_settings", return_value=("client", "secret")), patch.object(ss, "_form_post", side_effect=tokens):
            self.assertEqual(ss.sign_in(browser, threading.Event()), "lasting")
        self.assertEqual((asked[0]["url"], asked[0]["code"], asked[0]["grant_type"]), (ss.TOKEN_URL, "c0de", "authorization_code"))
        self.assertTrue(asked[0]["code_verifier"])
        self.assertTrue(wait_for(lambda: pages))
        self.assertIn("Almost done", pages[0])
        self.assertEqual(ss.SCOPE, "https://www.googleapis.com/auth/drive.file", "only the sheets it makes or you pick")

    def test_picking_a_sheet_on_googles_page(self) -> None:
        import urllib.parse
        import urllib.request

        asked: list[dict[str, str]] = []
        answer = {"code": "c0de", "scope": ss.SCOPE, "picked_file_ids": "p" * 44}

        def browser(url: str) -> None:
            query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            asked.append(query)
            back = urllib.parse.urlencode({**answer, "state": query["state"]})
            threading.Thread(target=lambda: urllib.request.urlopen(f"{query['redirect_uri']}/?{back}", timeout=5).read(), daemon=True).start()

        with patch.object(ss, "client_settings", return_value=("client", "secret")), \
                patch.object(ss, "_form_post", return_value={"refresh_token": "lasting", "scope": ss.SCOPE}):
            self.assertEqual(ss.pick(browser, threading.Event(), "p" * 44), ("lasting", "p" * 44))
            self.assertEqual(ss.pick(browser, threading.Event()), ("lasting", "p" * 44))
            answer["picked_file_ids"] = ""
            with self.assertRaisesRegex(ss.SheetsError, "No sheet was picked"):
                ss.pick(browser, threading.Event())
        self.assertEqual({(q["scope"], q["prompt"], q["trigger_onepick"]) for q in asked}, {(ss.SCOPE, "consent", "true")})
        self.assertEqual([(q.get("file_ids"), q.get("mimetypes")) for q in asked[:2]], [("p" * 44, None), (None, ss.SHEET_TYPE)])


class SheetTests(AddonCase):
    def test_making_one_from_the_template(self) -> None:
        google = self.connect(**dict.fromkeys(("tracker_sheet_id", "tracker_sheet_title", "tracker_tab"), ""), tracker_enabled=False)
        google.rows = [ss.HEADERS]
        with patch.object(google, "create_from_template", return_value=("n" * 44, "link")) as make:
            self.part.create_sheet("  ")
            self.idle()
        make.assert_called_once_with("GD Quiet levels", "Levels")
        self.assertEqual((self.app.cfg["tracker_sheet_id"], self.app.cfg["tracker_tab"], self.app.cfg["tracker_enabled"]), ("n" * 44, "Levels", True))
        self.assertEqual(self.part.status, 'Made "GD Quiet levels" in your Google Drive. Synced: added 2 levels.')

    def test_connecting_one_you_have(self) -> None:
        google = self.connect(tracker_sheet_id="", tracker_tab="", tracker_enabled=False, tracker_memory={"id:14": {"attempts": 5}})
        self.part.use_sheet("not a link")
        self.assertEqual(self.part.status, "That doesn't look like a Google Sheets link.")
        info = {"title": "Our list", "tabs": [{"id": 0, "title": "Notes"}, {"id": 1, "title": "Sam's"}]}
        heads = {"'Notes'!1:1": [["To do"]], "'Sam''s'!1:1": [THEIR_HEADER]}
        with patch.object(google, "sheet_info", return_value=info), patch.object(google, "values", side_effect=lambda _id, rng: heads[rng]):
            self.part.use_sheet("https://docs.google.com/spreadsheets/d/" + "t" * 44 + "/edit#gid=0")
            self.idle()
            self.assertEqual(self.part.state()["sheet"], {"id": "t" * 44, "title": "Our list", "tab": "Sam's"}, "the first tab with a Level column")
            self.assertEqual(self.app.cfg["tracker_memory"], {}, "the counts were the other sheet's")
            self.assertEqual(self.part.state()["tabs"], ["Notes", "Sam's"])
            heads["'Sam''s'!1:1"] = [["Name of it"]]
            self.part.use_sheet("t" * 44)
            self.idle()
            self.assertIn('has a "Level" column', self.part.status)
            self.part.pick_tab("Notes")
            self.idle()
            self.assertEqual(self.app.cfg["tracker_tab"], "Notes", "the one you picked, whatever its first row says")

    def test_one_it_cant_open_yet_is_picked_on_googles_page(self) -> None:
        self.connect(tracker_sheet_id="", tracker_sheet_title="", tracker_tab="", tracker_enabled=False)
        info = {"title": "Our list", "tabs": [{"id": 1, "title": "Sam"}]}
        allowed: list[str] = []

        def sheet_info(_google: Any, sheet_id: str) -> dict[str, Any]:
            if sheet_id not in allowed:
                raise ss.SheetsError("no", 404)
            return info

        def pick(_open: Any, cancel: threading.Event, sheet_id: str = "") -> tuple[str, str]:
            t = self.part.state()
            shown.append((sheet_id, t["picking"], t["signing_in"]))
            if cancel.is_set() or not go:
                raise ss.SheetsError("Sign-in cancelled.")
            allowed.append("t" * 44)
            return go[0], "t" * 44

        shown: list[Any] = []
        go: list[str] = []
        with patch.object(ss.Google, "sheet_info", sheet_info), patch.object(ss.Google, "values", return_value=[THEIR_HEADER]), \
                patch.object(ss, "pick", side_effect=pick):
            self.part.use_sheet("https://docs.google.com/spreadsheets/d/" + "t" * 44 + "/edit")
            self.idle()
            self.assertEqual((self.part.status, self.app.cfg["tracker_sheet_id"]), ("Sign-in cancelled.", ""))
            self.assertTrue(self.part.state()["connected"], "still signed in")
            go.append("newer")
            self.part.use_sheet("t" * 44)
            self.idle()
            self.assertEqual((self.app.cfg["tracker_sheet_id"], self.app._secret("google_refresh_enc")), ("t" * 44, "newer"))
            self.part.use_sheet("t" * 44)   # (it can open it now: no page)
            self.idle()
            go[0] = ""                      # (no new sign-in came along: the one here stays)
            self.part.use_sheet("")
            self.idle()
        self.assertEqual(shown, [("t" * 44, True, True), ("t" * 44, True, True), ("", True, True)])
        self.assertEqual((self.part.state()["picking"], self.part.state()["signing_in"]), (False, False))
        self.assertEqual(self.app._secret("google_refresh_enc"), "newer")

    def test_a_different_sheet_and_opening_it(self) -> None:
        self.connect()
        self.part.open_sheet()
        self.assertEqual(self.opened, ["https://docs.google.com/spreadsheets/d/" + "s" * 44 + "/edit"])
        self.part.changes = [{"level": "Clubstep", "row": 3, "what": ["added"]}]
        t = self.part.forget_sheet()
        self.assertEqual((t["sheet"]["id"], t["enabled"], t["changes"]), ("", False, []))
        self.part.open_sheet()
        self.assertEqual(len(self.opened), 1, "none to open")


class SyncTests(AddonCase):
    def test_sync_with_a_stand_in_google(self) -> None:
        g = self.connect()
        msg = self.part.sync(g)
        got = {d["range"]: d["values"][0][0] for d in g.written}
        self.assertEqual(got, {"'Sam'!A4": "Bloodbath", "'Sam'!B4": 12, "'Sam'!C4": "-", "'Sam'!D4": 30,
                               "'Sam'!E4": "Extreme 😈"})
        self.assertIn("added 1 level", msg)
        self.assertEqual(self.app.cfg["tracker_memory"]["id:14"], {"attempts": 5})
        g.written.clear()
        self.assertIn("would change 1 level", self.part.sync(g, dry_run=True))   # Bloodbath (sheet unchanged)
        self.assertEqual(g.written, [])

    def test_names_google_would_change_are_written_as_text(self) -> None:
        for name in ("007", "1e5", "May 5", "TRUE", "false", "=1+1", "+1", "-", "3/4", "#N/A", "'quoted"):
            self.assertEqual(ss._as_text(name), "'" + name)
        for name in ("Bloodbath", "Sonic Wave", "Ночь"):
            self.assertEqual(ss._as_text(name), name)
        lv = level("k", "007", level_id="1", best=40.0, attempts=3)
        opts = {"add": "played", "best": True, "startpos": False, "attempts": False, "difficulty": False}
        plan = ss.plan_sync(["Level", "Best"], [], [lv], opts, {}, "Sheet1")
        self.assertEqual(plan["data"][0]["values"], [["'007"]])
        # Read back (Google doesn't show the apostrophe): found, not added again.
        self.assertEqual(ss.plan_sync(["Level", "Best"], [["007", "40"]], [lv], opts, plan["memory"], "Sheet1")["added"], 0)

    def test_two_at_once_never_happen(self) -> None:
        """Both would have read the sheet before the other wrote its new rows, and added them twice."""
        google = self.connect(tracker_when="every_10")
        going, go_on = threading.Event(), threading.Event()
        real = google.values

        def slow(*args: Any, **kw: Any) -> Any:
            going.set()
            go_on.wait(5)
            return real(*args, **kw)

        with patch.object(google, "values", side_effect=slow) as asked:
            self.part.sync_now()
            self.assertTrue(going.wait(5))
            self.part.sync_now()
            self.part.preview()
            self.part.sync_by_itself(1000.0)
            self.assertEqual(asked.call_count, 1)
            go_on.set()
            self.idle()
        self.assertEqual([d["range"] for d in google.written if "!A" in d["range"]], ["'Sam'!A4"])
        self.assertTrue(self.part._begin("Syncing"))
        self.assertFalse(self.part._begin("Checking"))

    def test_a_no_from_google_is_said(self) -> None:
        google = self.connect()
        google.fails = ss.SheetsError("Your Google account can't edit that sheet. Use one you own or can edit.", 403)
        self.part.sync_now()
        self.idle()
        self.assertIn("can't edit that sheet", self.part.status)
        google.fails = ValueError("a bug")
        with self.assertLogs("gdquiet", level="WARNING"):
            self.part.preview()
            self.idle()
        self.assertEqual(self.part.status, "Something went wrong. Try again.")


class OnItsOwnTests(AddonCase):
    """sync_by_itself(now): called every 15 s, with the time it is."""

    def setUp(self) -> None:
        super().setUp()
        self.in_level = False
        self.syncs: list[float] = []
        for p in (patch.object(self.app, "_in_level_now", side_effect=lambda: self.in_level),):
            p.start()
            self.addCleanup(p.stop)

    def run_at(self, *times: float) -> list[float]:
        """The ones of `times` it synced at."""
        done = []
        for now in times:
            before = self.count
            self.part.sync_by_itself(now)
            if self.count > before:
                done.append(now)
        return done

    def start(self, **cfg: Any) -> FakeGoogle:
        google = self.connect(**cfg)
        self.count = 0
        real = self.part.sync

        def counted(*args: Any, **kw: Any) -> str:
            self.count += 1
            return real(*args, **kw)

        p = patch.object(self.part, "sync", side_effect=counted)
        p.start()
        self.addCleanup(p.stop)
        return google

    def played(self, attempts: int) -> None:
        with self.app.cfg_lock:
            self.app.cfg["level_profiles"]["id:99"]["attempts"] = attempts

    def test_20_seconds_after_you_leave_a_level(self) -> None:
        self.start()
        self.in_level = True
        self.assertEqual(self.run_at(100, 115, 130), [])
        self.in_level = False
        self.assertEqual(self.run_at(145, 160, 175, 190), [175], "20 s out of it (looked at every 15), and once")
        self.assertEqual(self.part.status, "Synced: added 1 level.")
        self.assertEqual(self.run_at(5000), [], "nothing changed since")
        self.played(31)
        self.in_level = True
        self.assertEqual(self.run_at(5015), [], "back in a level")
        self.in_level = False
        self.assertEqual(self.run_at(5030, 5045, 5060), [5060])

    def test_every_10_minutes_in_a_level_too(self) -> None:
        self.start(tracker_when="every_10")
        self.in_level = True
        self.assertEqual(self.run_at(100), [100])
        self.played(31)
        self.assertEqual(self.run_at(115, 600, 699, 700), [700])
        self.assertEqual(self.run_at(1400), [], "only when something changed")

    def test_only_by_hand_off_or_not_connected(self) -> None:
        self.start(tracker_when="manual")
        self.assertEqual(self.run_at(100, 200, 900), [])
        with self.app.cfg_lock:
            self.app.cfg.update(tracker_when="every_10", tracker_enabled=False)
        self.assertEqual(self.run_at(1000), [])
        with self.app.cfg_lock:
            self.app.cfg.update(tracker_enabled=True, tracker_sheet_id="")
        self.assertEqual(self.run_at(1100), [])
        with self.app.cfg_lock:
            self.app.cfg.update(tracker_sheet_id="s" * 44)
        self.app._set_secret("google_refresh_enc", "")
        self.assertEqual(self.run_at(1200), [])

    def test_offline_it_tries_again_in_five_minutes(self) -> None:
        google = self.start()
        google.fails = ss.SheetsError("Couldn't reach Google. Check your internet.")
        self.assertEqual(self.run_at(100, 120, 135, 300, 419), [120])
        self.assertIn("Couldn't reach Google", self.part.status)
        google.fails = None
        self.assertEqual(self.run_at(421), [421])
        self.assertEqual(self.part.status, "Synced: added 1 level.")
        self.assertEqual(self.part.busy, "")

    def test_its_own_thread_does_it_and_stops_with_gd_quiet(self) -> None:
        self.assertTrue(any(t.name == "GDQuiet-Tracker" for t in threading.enumerate()))
        with patch.object(trk_tracker.Tracker, "CHECK_S", 0.01), patch.object(trk_tracker.Tracker, "sync_by_itself") as look:
            other = trk_tracker.Tracker(self.app)
            self.assertTrue(wait_for(lambda: look.called))
            other.close()
            self.assertTrue(wait_for(lambda: sum(t.name == "GDQuiet-Tracker" for t in threading.enumerate()) == 1), "stopped")


class RuleTests(AddonCase):
    def test_a_rule_can_sync_it(self) -> None:
        google = self.connect()
        out = self.app.save_rule({"name": "Sheet", "when": {"event": "new_best"}, "do": [{"do": "sync_tracker"}]})
        self.assertNotIn("error", out)
        self.assertIn("Sync my Tracker sheet", [a["label"] for a in self.app.get_rules()["actions"]])
        self.assertEqual(self.part.rule_action("sync_tracker", {}, {}), "Tracker syncing")
        self.idle()
        self.assertTrue(google.written)
        self.assertIsNone(self.part.rule_action("something_else", {}, {}), "not its own")
        self.assertTrue(self.app._rule_values()["tracker.connected"])
        self.app._set_secret("google_refresh_enc", "")
        self.assertEqual(self.part.rule_action("sync_tracker", {}, {}), "Tracker isn't connected")
        self.assertFalse(self.app._rule_values()["tracker.connected"])


class WithoutItTests(unittest.TestCase):
    """GD Quiet while the add-on isn't there (not installed yet, or removed)."""

    def test_its_settings_and_rules_are_kept(self) -> None:
        addons.reset()
        saved = {**config.DEFAULT_CONFIG, **SHEET, "tracker_add": "demons",
                 "rules": [{"id": "r1", "name": "Sheet", "enabled": True, "when": {"event": "new_best"}, "if": [], "do": [{"do": "sync_tracker"}]}]}
        _web_ui, app, done = make_app(json.loads(json.dumps(saved)))
        try:
            app._set_secret("google_refresh_enc", "tok")
            self.assertNotIn("sync_tracker", rules.ACTIONS)
            self.assertIs(app._rule_values()["tracker.connected"], False, "no one syncs, even if the sign-in is still here")
            self.assertEqual(app.cfg["rules"][0]["do"], [{"do": "sync_tracker"}])
            app.reset_defaults()
            self.assertEqual((app.cfg["tracker_sheet_id"], app.cfg["tracker_tab"]), ("s" * 44, "Sam"))
            self.assertEqual(app._secret("google_refresh_enc"), "tok")
            self.assertEqual(len(app.cfg["rules"]), 1)
        finally:
            done()

    def test_an_older_gd_quiet_keeps_its_own_tab(self) -> None:
        """8.7.3 and older have the tab built in: two at once would both write to the sheet."""
        with self.assertRaisesRegex(RuntimeError, "has the Tracker tab built in"):
            trk_tracker.make(SimpleNamespace(tracker_sync_now=lambda: None))


class MoveTests(unittest.TestCase):
    """8.8.0: the Tracker tab became this add-on. config.load_config moves the settings, once."""

    def load(self, saved: dict[str, Any] | None) -> dict[str, Any]:
        path = Path(tempfile.mkdtemp()) / "config.json"
        if saved is not None:
            path.write_text(json.dumps(saved), encoding="utf-8")
        with patch.object(config, "config_path", return_value=path):
            return config.load_config()

    def test_someone_new_hears_nothing(self) -> None:
        cfg = self.load(None)
        self.assertEqual((cfg["tracker_note"], cfg["tracker_moved"], cfg["hidden_tabs"]), (False, True, []))
        self.assertEqual(cfg.get("addons_wanted") or [], [])

    def test_someone_who_never_used_it(self) -> None:
        cfg = self.load({"hidden_tabs": ["heart", "tracker"], "tracker_tab_hidden_once": True, "tracker_sheet_id": "", "google_refresh_enc": "",
                         "addons_wanted": ["phone"]})
        self.assertEqual((cfg["tracker_note"], cfg["hidden_tabs"], cfg["addons_wanted"]), (False, ["heart"], ["phone"]))
        self.assertNotIn("tracker_tab_hidden_once", cfg)

    def test_someone_who_had_it_connected_gets_the_add_on(self) -> None:
        old = {"hidden_tabs": ["tracker"], "tracker_tab_hidden_once": True, **SHEET, "google_refresh_enc": "enc", "tracker_add": "demons",
               "tracker_memory": {"id:14": {"attempts": 5}}, "addons_wanted": ["phone", "lights"]}
        cfg = self.load(old)
        self.assertEqual((cfg["tracker_note"], cfg["addons_wanted"], cfg["hidden_tabs"]), (True, ["lights", "phone", "tracker"], []))
        kept = {k: v for k, v in old.items() if k.startswith(("tracker_", "google_")) and k != "tracker_tab_hidden_once"}
        self.assertEqual({k: cfg.get(k) for k in kept}, kept, "all of it as it was")
        for part in ({"tracker_sheet_id": "s"}, {"google_refresh_enc": "enc"}):
            self.assertTrue(self.load({"tracker_tab_hidden_once": True, **part})["tracker_note"], part)

    def test_a_rule_that_syncs_the_sheet_waits_for_the_add_on(self) -> None:
        addons.reset()
        rule = {"id": "r1", "name": "Sheet", "enabled": True, "when": {"event": "new_best"}, "if": [{"var": "tracker.connected", "op": "==", "value": True}],
                "do": [{"do": "sync_tracker"}, {"do": "sound"}]}
        cfg = self.load({"tracker_tab_hidden_once": True, **SHEET, "rules": [rule]})
        self.assertEqual([a["do"] for a in cfg["rules"][0]["do"]], ["sync_tracker", "sound"])
        self.assertEqual(cfg["rules"][0]["if"][0]["var"], "tracker.connected")
        _web_ui, app, done = make_app({**config.DEFAULT_CONFIG, "rules": cfg["rules"]})
        try:
            self.assertEqual(app._rules_unknown_actions(), ["sync_tracker"])
        finally:
            done()
        with patch.dict(os.environ, {addons.DEV_DIR_ENV: str(FOLDER)}):
            _web_ui, app, done = make_app({**config.DEFAULT_CONFIG, "rules": cfg["rules"]})
            try:
                self.assertEqual(app._rules_unknown_actions(), [], "back in use with the add-on")
            finally:
                done()
                addons.reset()

    def test_only_once(self) -> None:
        cfg = self.load({"tracker_tab_hidden_once": True, **SHEET})
        cfg.update(tracker_note=False, hidden_tabs=["tracker"], addons_wanted=[])   # ("Got it", its tab hidden, removed again)
        again = self.load(cfg)
        self.assertEqual((again["tracker_note"], again["hidden_tabs"], again["addons_wanted"]), (False, ["tracker"], []))

    def test_settings_brought_in_from_an_older_version_later(self) -> None:
        now = self.load(None)
        cfg = self.load({**now, "tracker_tab_hidden_once": True, "hidden_tabs": ["tracker"], **SHEET})
        self.assertEqual((cfg["tracker_note"], cfg["hidden_tabs"], cfg["addons_wanted"]), (True, [], ["tracker"]))

    def test_the_note_is_gone_once_its_in_use_or_got_it(self) -> None:
        addons.reset()
        web_ui, app, done = make_app({**config.DEFAULT_CONFIG, "tracker_note": True})
        try:
            self.assertIs(app.cfg["tracker_note"], True, "the add-on isn't here yet")
            web_ui.WebApi(app).set_setting("tracker_note", False)
            self.assertIs(app.cfg["tracker_note"], False)
        finally:
            done()
        with patch.dict(os.environ, {addons.DEV_DIR_ENV: str(FOLDER)}):
            _web_ui, app, done = make_app({**config.DEFAULT_CONFIG, "tracker_note": True})
            try:
                self.assertIs(app.cfg["tracker_note"], False)
            finally:
                done()
                addons.reset()


class LookTests(unittest.TestCase):
    css = (FOLDER / "ui" / "tracker.css").read_text(encoding="utf-8")

    def test_the_steps_numbers_are_by_their_names(self) -> None:
        """The app's own .step-n is placed in the corner of what it's in: all three were on top of each other there."""
        self.assertIn(".step-n{position:absolute;", (ROOT / "app" / "ui" / "styles.css").read_text(encoding="utf-8"))
        self.assertIn(".trk-head .step-n{position:static;", self.css)
        self.assertIn('head.append(hrEl("span", String(n), "step-n"), hrEl("span", title));', (FOLDER / "ui" / "tracker.js").read_text(encoding="utf-8"))

    def test_its_pickers_reach_the_edge(self) -> None:
        self.assertIn("#view-tracker .langrow{display:flex;flex-wrap:wrap}", self.css)
        self.assertIn("#view-tracker .langrow > :empty{display:none}", self.css)


class LanguageTests(unittest.TestCase):
    """Its page and messages in Spanish and Portuguese (ui/i18n; the stable's own words where it has them)."""

    def words(self, code: str) -> dict[str, str]:
        app = json.loads((ROOT / "languages" / f"{code}.json").read_text(encoding="utf-8"))
        return {**app, **json.loads((FOLDER / "ui" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))}

    def test_every_text_on_its_page(self) -> None:
        said = {text for kind in I.html_strings(FOLDER / "ui" / "view.html").values() for text in kind}
        self.assertGreater(len(said), 40)
        js = (FOLDER / "ui" / "tracker.js").read_text(encoding="utf-8")
        written = re.findall(r'(?:trkStep\(box, \d, |hrEl\("(?:span|div)", |hrButton\(|trkInput\(|[?:] )"((?:[^"\\]|\\.)*[A-Z](?:[^"\\]|\\.)*)"', js)
        written += re.findall(r'hrButton\([^?]+\? "([^"]+)" : "([^"]+)"', js)[0]
        self.assertGreater(len(written), 25)
        said |= {text.replace('\\"', '"') for text in written}
        for code in ("es", "pt"):
            words = self.words(code)
            self.assertEqual(sorted(text for text in said if text not in words), [], code)

    def test_every_message_it_says(self) -> None:
        source = "".join((FOLDER / "app" / name).read_text(encoding="utf-8") for name in ("trk_tracker.py", "trk_sheets.py"))
        said = set(re.findall(r'(?:self\.status = |return |SheetsError\()"((?:[^"\\]|\\.)+\.)"', source))
        self.assertGreater(len(said), 20)
        for code in ("es", "pt"):
            words = self.words(code)
            self.assertEqual(sorted(t for t in {s.replace('\\"', '"') for s in said} if t not in words), [], code)

    def test_it_never_says_another_thing_than_the_app_does(self) -> None:
        for code in ("es", "pt"):
            app = json.loads((ROOT / "languages" / f"{code}.json").read_text(encoding="utf-8"))
            own = json.loads((FOLDER / "ui" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))
            self.assertEqual({k: (own[k], app[k]) for k in own if k in app and app[k] != own[k]}, {}, code)


if __name__ == "__main__":
    unittest.main()
