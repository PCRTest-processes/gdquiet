"""GD Replay (app/replay.py, app/app_replay.py): when it shows, and the year's numbers."""

from __future__ import annotations

import base64
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import replay  # noqa: E402


def at(day: str, hour: int, minute: int = 0, second: int = 0) -> float:
    y, m, d = (int(x) for x in day.split("-"))
    return time.mktime((y, m, d, hour, minute, second, 0, 0, -1))


class YearTests(unittest.TestCase):
    def test_shown_from_december_1_to_january_7(self) -> None:
        self.assertIsNone(replay.replay_year(_dt.date(2026, 11, 30)))
        self.assertEqual(replay.replay_year(_dt.date(2026, 12, 1)), 2026)
        self.assertEqual(replay.replay_year(_dt.date(2026, 12, 31)), 2026)
        self.assertEqual(replay.replay_year(_dt.date(2027, 1, 1)), 2026)
        self.assertEqual(replay.replay_year(_dt.date(2027, 1, 7)), 2026)
        self.assertIsNone(replay.replay_year(_dt.date(2027, 1, 8)))
        self.assertIsNone(replay.replay_year(_dt.date(2027, 6, 15)))


class BuildTests(unittest.TestCase):
    def test_nothing_played_this_year_is_empty(self) -> None:
        self.assertEqual(replay.build_replay(2026, {}, {}), {"year": 2026, "empty": True})
        old = {"a": {"name": "Old", "runs": [], "days": {"2025-05-01": [40.0, 30, 0]}}}
        self.assertTrue(replay.build_replay(2026, old, {})["empty"])

    def year(self) -> dict:
        runs = {
            # Played a lot, beaten on its third day (a demon).
            "dl": {"name": "Deadlocked", "runs": [[0, 13, at("2026-03-02", 21)], [0, 13, at("2026-03-02", 21, 1)], [0, 13, at("2026-03-02", 21, 2)],
                                                  [0, 13, at("2026-03-02", 21, 3)], [0, 100, at("2026-03-04", 21, 30)]],
                   "days": {"2026-03-02": [40.0, 300, 0], "2026-03-03": [80.0, 200, 0], "2026-03-04": [100.0, 120, 1]}},
            # Its start position copy: runs count for Deadlocked, and its 100% from 70% is never a beat.
            "dl-sp": {"name": "Deadlocked Startpos", "runs": [[70, 100, at("2026-03-03", 22)]], "days": {"2026-03-03": [100.0, 50, 1]}},
            # Close, never beaten.
            "ed": {"name": "Electrodynamix", "runs": [[0, 5, at("2026-03-03", 20)]], "days": {"2026-03-03": [97.3, 80, 0]}},
            # Quick restarts at 2%: not a nemesis.
            "st": {"name": "Stereo Madness", "runs": [[0, 2, at("2026-03-05", 9, s)] for s in range(0, 40, 10)],
                   "days": {"2026-03-05": [30.0, 5, 0]}},
            # Beaten before this year: not "beaten this year".
            "old": {"name": "Back On Track", "runs": [], "days": {"2025-12-01": [100.0, 10, 1], "2026-03-05": [100.0, 3, 1]}},
        }
        profiles = {
            "dl": {"name": "Deadlocked", "difficulty": "easy_demon", "stars": 10},
            "dl-sp": {"name": "Deadlocked Startpos"},
            "ed": {"name": "Electrodynamix", "difficulty": "insane"},
            "st": {"name": "Stereo Madness", "difficulty": "easy"},
            "old": {"name": "Back On Track", "difficulty": "easy"},
        }
        goals = [{"text": "Beat Deadlocked", "done_at": at("2026-03-04", 22)}, {"text": "Last year's", "done_at": at("2025-06-01", 12)}]
        return replay.build_replay(2026, runs, profiles, goals, {"max_bpm": 141, "name": "Deadlocked", "at": int(at("2026-03-04", 21))},
                                   {"dl-sp": "dl"})

    def test_the_year(self) -> None:
        s = self.year()
        self.assertFalse(s["empty"])
        self.assertEqual(s["runs"], 300 + 200 + 120 + 50 + 80 + 5 + 3)
        self.assertEqual(s["levels_played"], 4)   # (the start position copy isn't a level of its own)
        self.assertEqual(s["most_played"]["name"], "Deadlocked")
        self.assertEqual(s["most_played"]["runs"], 670)
        self.assertEqual(s["days_played"], 4)
        self.assertEqual(s["busiest_day"], {"day": "2026-03-03", "runs": 200 + 50 + 80})
        self.assertEqual(s["streak"], {"days": 4, "from": "2026-03-02", "to": "2026-03-05"})
        self.assertEqual(s["months"][2], s["runs"])
        self.assertNotIn("Deadlocked Startpos", s["names"])

    def test_beaten_demons_and_close_calls(self) -> None:
        s = self.year()
        # (Every level beaten, as the Levels tab knows it: Back On Track was beaten last year. The hardest first.)
        self.assertEqual([b["name"] for b in s["beaten"]], ["Deadlocked", "Back On Track"])
        self.assertEqual(s["beaten"][0]["beat_day"], "2026-03-04")   # (the day GD Quiet saw it, this year)
        self.assertEqual(s["beaten"][1]["beat_day"], "")
        self.assertEqual(s["demons_beaten"], 1)
        self.assertEqual(s["hardest_demon"]["name"], "Deadlocked")
        self.assertEqual(s["closest"]["name"], "Electrodynamix")
        self.assertEqual(s["closest"]["best"], 97.3)

    def test_the_nemesis_skips_quick_restarts(self) -> None:
        s = self.year()
        self.assertEqual(s["nemesis"], {"name": "Deadlocked", "percent": 13, "deaths": 4})
        self.assertEqual(s["death_bins"][2], 4)

    def test_a_leap_is_after_a_levels_first_day(self) -> None:
        s = self.year()
        # Deadlocked: 40 on its first day (only its first best), then 80, then 100.
        self.assertEqual(s["biggest_leap"], {"name": "Deadlocked", "from": 40.0, "to": 80.0, "leap": 40.0})

    def test_practice_goals_heart_and_when(self) -> None:
        s = self.year()
        self.assertEqual(s["practice_runs"], 1)   # (the copy's run from 70%)
        self.assertEqual([g["text"] for g in s["goals"]], ["Beat Deadlocked"])
        self.assertEqual(s["heart"]["max_bpm"], 141)
        self.assertEqual(s["peak_hour"], 21)
        self.assertEqual(s["personality"], "Evening grinder")
        self.assertEqual({d["difficulty"] for d in s["difficulties"]}, {"easy_demon", "insane", "easy"})

    def test_personality(self) -> None:
        h = [0] * 24
        h[2] = 9
        self.assertEqual(replay.personality(h), "Night owl")
        h[7] = 20
        self.assertEqual(replay.personality(h), "Early bird")


class CopyAndEarlierYearTests(unittest.TestCase):
    def test_a_copy_of_a_level_not_played_this_year_stays_a_level_of_its_own(self) -> None:
        runs = {
            "bb": {"name": "Bloodbath", "runs": [], "days": {"2025-05-01": [40.0, 30, 0]}},
            "bb-sp": {"name": "Bloodbath Startpos", "runs": [[60, 80, at("2026-02-01", 20)]], "days": {"2026-02-01": [80.0, 12, 0]}},
        }
        s = replay.build_replay(2026, runs, {}, startpos={"bb-sp": "bb"})
        self.assertFalse(s["empty"])
        self.assertEqual(s["runs"], 12)
        self.assertEqual(s["first_run"]["name"], "Bloodbath Startpos")
        self.assertIsNone(s["closest"])   # (a copy is never a close call)
        self.assertEqual(s["beaten"], [])

    def test_a_copy_filed_under_another_copy_stays_a_level_of_its_own(self) -> None:
        runs = {
            "a": {"name": "Sonic Wave Startpos", "runs": [[50, 60, at("2026-04-02", 21)]], "days": {"2026-04-02": [60.0, 5, 0]}},
            "b": {"name": "Sonic Wave Startpos 2", "runs": [[70, 80, at("2026-04-02", 22)]], "days": {"2026-04-02": [80.0, 4, 0]}},
        }
        s = replay.build_replay(2026, runs, {}, startpos={"a": "", "b": "a"})
        self.assertFalse(s["empty"])
        self.assertEqual(s["runs"], 9)
        self.assertEqual(s["levels_played"], 0)   # (copies aren't levels of their own)
        self.assertEqual(s["last_run"]["name"], "Sonic Wave Startpos 2")

    def test_a_level_beaten_in_an_earlier_year_is_never_unbeaten(self) -> None:
        runs = {"bb": {"name": "Bloodbath", "runs": [[0, 91, at("2026-03-01", 20)]],
                       "days": {"2025-08-01": [100.0, 50, 1], "2026-03-01": [91.0, 400, 0]}}}
        s = replay.build_replay(2026, runs, {"bb": {"name": "Bloodbath", "difficulty": "extreme_demon"}})
        self.assertIsNone(s["closest"])
        self.assertIsNone(s["grind"])
        self.assertTrue(s["most_played"]["ever"])
        self.assertTrue(s["top"][0]["ever"])
        self.assertEqual([b["name"] for b in s["beaten"]], ["Bloodbath"])   # (beaten, last year: no day)
        self.assertEqual(s["beaten"][0]["beat_day"], "")


class LevelsTabNumbersTests(unittest.TestCase):
    """The levels' numbers are the Levels tab's: Geometry Dash's own (all time, play with GD Quiet
    closed too) when read, else GD Quiet's count; Settings > Best % and attempts picks."""

    PROFILES = {
        "dl": {"name": "Deadlocked", "level_id": "3001", "difficulty": "easy_demon", "gd_attempts": 5200, "gd_best": 100.0, "attempts": 900, "best_percent": 100.0},
        "bb": {"name": "Bloodbath", "level_id": "10565740", "difficulty": "extreme_demon", "gd_attempts": 8100, "gd_best": 87.0, "attempts": 400, "best_percent": 40.0},
        "ed": {"name": "Electrodynamix", "level_id": "13", "difficulty": "insane", "gd_attempts": 610, "gd_best": 96.0},
        "cs": {"name": "Clubstep", "level_id": "14", "difficulty": "hard_demon", "gd_attempts": 2300, "gd_best": 100.0},
        "bb-sp": {"name": "Bloodbath Startpos", "level_id": "999", "gd_attempts": 700, "gd_best": 100.0},
        "none": {"name": "Never played", "level_id": "77", "gd_attempts": 0, "gd_best": 0.0},
    }

    def test_with_no_runs_at_all_it_uses_the_levels_tab(self) -> None:
        s = replay.build_replay(2026, {}, self.PROFILES, startpos={"bb-sp": "bb"})
        self.assertFalse(s["empty"])
        self.assertEqual(s["attempts"], 5200 + 8100 + 610 + 2300 + 700)
        self.assertEqual(s["runs"], 0)
        self.assertEqual(s["levels_played"], 4)   # (the copy counts for Bloodbath; the unplayed one isn't there)
        self.assertEqual(s["most_played"]["name"], "Bloodbath")
        self.assertEqual(s["most_played"]["runs"], 8100 + 700)
        self.assertEqual([b["name"] for b in s["beaten"]], ["Clubstep", "Deadlocked"])   # (the hardest first; never the copy)
        self.assertEqual(s["demons_beaten"], 2)
        self.assertEqual(s["hardest_demon"]["name"], "Clubstep")
        self.assertEqual(s["closest"]["name"], "Electrodynamix")
        self.assertEqual(s["grind"]["name"], "Bloodbath")
        self.assertEqual(s["days_played"], 0)
        self.assertIsNone(s["peak_hour"])

    def test_counted_by_gd_quiet_uses_its_own_counts(self) -> None:
        s = replay.build_replay(2026, {}, self.PROFILES, use_game=False)
        self.assertEqual(s["attempts"], 900 + 400)
        self.assertEqual(s["levels_played"], 2)
        self.assertEqual(s["most_played"]["name"], "Deadlocked")
        self.assertEqual(s["closest"], None)   # (Bloodbath at 40% isn't close)

    def test_the_same_numbers_as_the_levels_tab(self) -> None:
        from app_levels import LevelsMixin

        samples = list(self.PROFILES.values()) + [{"attempts": 5, "best_percent": 12.5}, {"gd_attempts": True, "attempts": 3}, {}]
        for prof in samples:
            for use_game in (True, False):
                with self.subTest(prof=prof, use_game=use_game):
                    tab = LevelsMixin._level_stats_for_display(prof, use_game)
                    ours = replay.level_stats(prof, use_game)
                    self.assertEqual((ours["best"], ours["attempts"]), (tab["best"], tab["attempts"]))


@unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
class IntroLevelTests(unittest.TestCase):
    def test_the_cube_never_touches_a_spike_or_a_block_side(self) -> None:
        root = APP_DIR.parent
        out = subprocess.run(["node", str(root / "tests" / "replay_runner_check.js"), str(APP_DIR / "ui" / "app-replay-world.js")],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("FAIL", out.stdout)


PAGE_TESTS = APP_DIR.parent / "tests" / "page"
READY = shutil.which("node") is not None and (PAGE_TESTS / "node_modules" / "jsdom").is_dir()


@unittest.skipUnless(READY or os.environ.get("CI"), "Node.js and tests/page's jsdom aren't installed (npm ci --prefix tests/page)")
class PageTests(unittest.TestCase):
    """The Replay itself, used in a fake browser (tests/page/replay.mjs)."""

    def test_it_goes_forward_and_only_the_back_button_goes_back(self) -> None:
        self.assertTrue(READY, "On GitHub the page tests must run: the workflow installs Node's jsdom (npm ci --prefix tests/page)")
        stats = BuildTests("test_the_year").year()
        _web_ui, app, done = make_app()
        try:
            app._replay_year = lambda: 2026
            state = json.loads(json.dumps(app.get_state(True, True), default=str))
        finally:
            done()
        state["replay_year"] = 2026
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.json"
            path.write_text(json.dumps({"state": state, "replay": {"available": True, "year": 2026, "stats": stats}}), encoding="utf-8")
            out = subprocess.run(["node", str(PAGE_TESTS / "replay.mjs"), str(APP_DIR / "ui" / "index.html"), str(path)],
                                 cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        saw = result["saw"]
        first, second, third = saw["slides"][:3]
        self.assertEqual((first, second, third), ("intro", "runs", "days"))
        self.assertEqual(saw["first"], ["intro", ["intro"], True])
        self.assertEqual(saw["taps"], 1, "one part to click, all over the stage")
        self.assertEqual(saw["clicked"], ["days", ["days"], False], "a click goes on, at the far left too")
        self.assertEqual(saw["tab_again"], ["days", True], "its tab clicked again doesn't start it over")
        self.assertEqual(saw["came_back"], "days")
        self.assertEqual(saw["newer"], ["days", "4,321"], "newer numbers are shown, on the slide it was at")
        self.assertEqual((saw["back"], saw["back_to_start"], saw["arrow"]), ("runs", ["intro", True], "runs"))
        self.assertEqual((saw["held"], saw["let_go"]), ([True, True], [False, "runs"]))
        self.assertEqual((saw["paused"], saw["moved_on"]), (True, [False, False, "days"]))
        self.assertEqual((saw["count_start"], saw["count_end"]), (["4,321", "0"], "4,321"))
        self.assertEqual(saw["last"], ["outro", ["outro"]])
        self.assertEqual(saw["picture"], [["save_replay_picture", "data:image/png;base64,AAAA"], "Saved", False, "outro"])
        self.assertIn("4,321", saw["drawn"])
        self.assertIn(stats["most_played"]["name"], saw["drawn"])
        self.assertEqual(saw["back_from_last"], saw["slides"][-2])
        self.assertEqual(saw["pace"], [[0, False, 1, False], [1, True, 0.6, False], [2, True, 0.6, True], [2, True, 0.6, True]])


class PictureTests(unittest.TestCase):
    PNG = b"\x89PNG\r\n\x1a\n" + b"made up"

    def test_only_a_picture_is_saved_and_only_where_the_player_says(self) -> None:
        _web_ui, app, done = make_app()
        self.addCleanup(done)
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        app._replay_year = lambda: 2026
        good = "data:image/png;base64," + base64.b64encode(self.PNG).decode()
        bad = [None, "", 5, "data:text/html;base64,PGI+", "data:image/png;base64,%%%",
               "data:image/png;base64," + base64.b64encode(b"MZ not a picture").decode(), good + "A" * app.PICTURE_MAX]
        with patch.object(app, "_file_dialog", return_value=str(folder / "mine")) as ask:
            for what in bad:
                self.assertEqual(app.save_replay_picture(what), {"ok": False})
            ask.assert_not_called()
            self.assertEqual(app.save_replay_picture(good), {"ok": True, "name": "mine.png"})
            self.assertEqual(ask.call_args.kwargs["save_filename"], "GD Replay 2026.png")
        self.assertEqual((folder / "mine.png").read_bytes(), self.PNG)
        with patch.object(app, "_file_dialog", return_value=None):
            self.assertEqual(app.save_replay_picture(good), {"ok": False, "cancelled": True})
        with patch.object(app, "_file_dialog", return_value=str(folder / "no such folder" / "x.png")):
            self.assertEqual(app.save_replay_picture(good), {"ok": False})
        self.assertEqual([p.name for p in folder.iterdir()], ["mine.png"])


class SmoothTests(unittest.TestCase):
    """What moves in the Replay has to be something the graphics chip moves by itself. A blur that changes, or a
    background, a width or a clip that moves, is drawn again on every frame: 8.8.0's Replay froze for up to a
    second that way."""

    CSS = (APP_DIR / "ui" / "styles.css").read_text(encoding="utf-8")
    # The rings filling up (small, once) and the glitching number (a few jumps a second, not every frame).
    ALSO = {"rp-ringfill": {"stroke-dasharray"}, "rp-glitch": {"text-shadow"}}

    def test_only_what_costs_nothing_is_animated(self) -> None:
        found = re.findall(r"@keyframes (rp-[\w-]+)\{((?:[^{}]*\{[^{}]*\})+)\s*\}", self.CSS)
        self.assertGreater(len(found), 35)
        self.assertEqual(len(found), self.CSS.count("@keyframes rp-"))
        for name, body in found:
            props = {p.strip() for block in re.findall(r"\{([^{}]*)\}", body) for p in re.findall(r"(?:^|;)\s*([\w-]+)\s*:", block)}
            self.assertLessEqual(props, {"transform", "opacity"} | self.ALSO.get(name, set()), name)

    def test_no_blur_on_the_page(self) -> None:
        rules = [(sel, body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", self.CSS, flags=re.S)) if ".rp-" in sel]
        self.assertGreater(len(rules), 200)
        for sel, body in rules:
            self.assertNotRegex(body, r"(^|[;\s-])filter\s*:", sel.strip())


class AppTests(unittest.TestCase):
    def test_get_replay_in_and_out_of_its_weeks(self) -> None:
        _web_ui, app, done = make_app()
        try:
            app._replay_year = lambda: None
            self.assertEqual(app.get_replay(), {"available": False})
            app._replay_year = lambda: 2026
            out = app.get_replay()
            self.assertTrue(out["available"])
            self.assertEqual(out["year"], 2026)
            self.assertIn("empty", out["stats"])
        finally:
            done()

    def test_heart_rate_only_with_its_terms_accepted(self) -> None:
        _web_ui, app, done = make_app()
        try:
            app._replay_year = lambda: 2026
            calls = []
            app.heart_store.exists = lambda: True
            app.heart_store.replay_summary = lambda a, b: calls.append((a, b)) or {"max_bpm": 150, "name": "X", "at": int(a) + 60}
            with app.cfg_lock:
                app.cfg["heart_rate_accepted"] = False
            app.get_replay()
            self.assertEqual(calls, [])
            app._replay_cache = None
            with app.cfg_lock:
                app.cfg["heart_rate_accepted"] = True
            app.get_replay()
            self.assertEqual(len(calls), 1)
        finally:
            done()

    def test_no_heart_rate_file_is_made_for_someone_who_never_used_it(self) -> None:
        import heart_rate

        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        _web_ui, app, done = make_app()
        try:
            app._replay_year = lambda: 2026
            app.heart_store = heart_rate.HeartRateStore(folder / "heart_rate.db")
            with app.cfg_lock:
                app.cfg["heart_rate_accepted"] = True
            out = app.get_replay()
            self.assertTrue(out["available"])
            self.assertFalse((folder / "heart_rate.db").exists())
        finally:
            done()


if __name__ == "__main__":
    unittest.main()
