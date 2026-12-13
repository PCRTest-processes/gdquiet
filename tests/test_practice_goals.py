"""The Practice tab (parts of a level) and the Goals tab."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401

import goals as G  # noqa: E402
from run_stats import RunStats  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402

DAY = 86400


class Clock:
    def __init__(self, t: float = 1_765_620_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


class RunTimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.clock = Clock()
        self.path = Path(self.dir.name) / "runs.json"
        self.stats = RunStats(self.path, clock=self.clock)

    def test_runs_keep_their_time_and_old_runs_still_load(self) -> None:
        self.stats.add("k", "L", 0, 40)
        self.stats.save()
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved["levels"]["k"]["runs"], [[0.0, 40.0, int(self.clock.t)]])
        saved["levels"]["k"]["runs"].append([10, 30])            # from before 7.5.0
        saved["levels"]["k"]["runs"].append([10, 30, "soon"])    # damaged time: kept without it
        self.path.write_text(json.dumps(saved))
        again = RunStats(self.path)
        self.assertEqual(again.runs_of("k"), [[0.0, 40.0, int(self.clock.t)], [10.0, 30.0], [10.0, 30.0]])
        self.assertIsNotNone(again.summary("k"))   # the 5% parts still work with both shapes


class SectionTests(RunTimeTests):
    def play(self, *runs: tuple[float, float], step: float = 60.0) -> None:
        for a, b in runs:
            self.stats.add("k", "L", a, b, completed=b >= 100)
            self.clock.t += step

    def test_tries_got_through_in_a_row(self) -> None:
        # From a start position at 60: tries at 62-78.
        self.play((60, 70), (60, 80), (60, 79), (60, 65), (60, 90), (60, 100))
        s = self.stats.section("k", 62, 78)
        self.assertEqual((s["tries"], s["passed"]), (6, 4))
        self.assertEqual(s["streak"], 2)
        self.assertEqual(s["best_streak"], 2)
        self.assertEqual(s["last"], [False, True, True, False, True, True])
        self.assertEqual(s["rate"], round(4 / 6, 3))

    def test_what_isnt_a_try(self) -> None:
        self.play((60, 61),        # died before the part
                  (80, 95),        # started past it
                  (62.5, 62.9),    # a respawn just inside it
                  (0, 85))         # from the start: only with with_full
        self.assertEqual(self.stats.section("k", 62, 78)["tries"], 0)
        self.assertEqual(self.stats.section("k", 62, 78, with_full=True)["tries"], 1)
        # A part from the start counts full runs anyway.
        self.assertEqual(self.stats.section("k", 0, 50)["tries"], 1)

    def test_days_session_and_after(self) -> None:
        self.play((60, 80), (60, 70))
        start_of_session = self.clock.t
        self.clock.t += DAY
        self.play((60, 80))
        s = self.stats.section("k", 62, 78, since=start_of_session)
        self.assertEqual([(d["tries"], d["passed"]) for d in s["days"]], [(2, 1), (1, 1)])
        self.assertEqual(s["session"], {"tries": 1, "passed": 1})
        self.assertEqual(s["today"], {"tries": 1, "passed": 1})
        self.assertEqual(self.stats.section("k", 62, 78, after=start_of_session)["tries"], 1)

    def test_goal_helpers(self) -> None:
        self.play((0, 40), (0, 67), (30, 100))
        self.assertEqual(self.stats.best_from_0("k"), 67.0)
        self.assertIsNone(self.stats.best_from_0("nope"))
        today = time.strftime("%Y-%m-%d")
        self.assertEqual(self.stats.runs_on(today), 3)
        self.assertEqual(self.stats.runs_on(today, "k"), 3)
        self.assertEqual(self.stats.runs_on(today, "nope"), 0)


class GoalLogicTests(unittest.TestCase):
    def src(self, best=0.0, runs=0, streak=0, today="2026-12-13"):
        return G.Sources(best=lambda k: best, runs_on=lambda d, k: runs, streak=lambda *a: streak, today=lambda: today)

    def test_making_goals(self) -> None:
        g = G.make_goal({"kind": "best", "level": "id:1", "target": "80"}, now=100, level_name=lambda k: "Bloodbath")
        self.assertEqual((g["kind"], g["target"], g["name"], g["created"], g["done_at"]), ("best", 80.0, "Bloodbath", 100, None))
        g = G.make_goal({"kind": "runs", "level": "", "target": 100})
        self.assertEqual((g["target"], g["met_days"]), (100, []))
        g = G.make_goal({"kind": "streak", "level": "id:1", "from": 62, "to": 78, "target": 10, "deadline": "2026-12-31"})
        self.assertEqual((g["from"], g["to"], g["deadline"], g["with_full"]), (62.0, 78.0, "2026-12-31", False))
        for bad in ({"kind": "x"}, {"kind": "best", "target": 50}, {"kind": "best", "level": "a", "target": 150},
                    {"kind": "best", "level": "a", "target": "nan"}, {"kind": "runs", "target": 0},
                    {"kind": "streak", "level": "a", "from": 70, "to": 60, "target": 5},
                    {"kind": "runs", "target": 5, "deadline": "2026-02-31"}, "nope"):
            with self.assertRaises(G.GoalError, msg=bad):
                G.make_goal(bad)

    def test_progress_and_deadline(self) -> None:
        g = G.make_goal({"kind": "best", "level": "a", "target": 80, "deadline": "2026-12-20"})
        p = G.progress(g, self.src(best=60))
        self.assertEqual((p["value"], p["fraction"], p["done"], p["days_left"]), (60, 0.75, False, 7))
        self.assertTrue(G.progress(g, self.src(best=80))["done"])

    def test_reached_once_and_daily_goals_each_day(self) -> None:
        best = G.make_goal({"kind": "best", "level": "a", "target": 80})
        daily = G.make_goal({"kind": "runs", "level": "", "target": 10})
        goals, reached = G.check([best, daily], self.src(best=85, runs=12), now=500)
        self.assertEqual([g["kind"] for g in reached], ["best", "runs"])
        self.assertEqual(goals[0]["done_at"], 500)
        self.assertEqual(goals[1]["met_days"], ["2026-12-13"])
        # Not again the same day, or for a done goal.
        _goals, reached = G.check(goals, self.src(best=90, runs=20), now=600)
        self.assertEqual(reached, [])
        # The next day, the daily goal counts again, and days in a row add up.
        goals, reached = G.check(goals, self.src(runs=10, today="2026-12-14"), now=700)
        self.assertEqual([g["kind"] for g in reached], ["runs"])
        p = G.progress(goals[1], self.src(runs=3, today="2026-12-14"))
        self.assertEqual(p["days_in_a_row"], 2)
        p = G.progress(goals[1], self.src(runs=0, today="2026-12-15"))   # today not done yet: still 2
        self.assertEqual(p["days_in_a_row"], 2)
        p = G.progress(goals[1], self.src(runs=0, today="2026-12-17"))   # a day missed
        self.assertEqual(p["days_in_a_row"], 0)

    def test_only_the_level_played_is_worked_out(self) -> None:
        a = G.make_goal({"kind": "best", "level": "a", "target": 50})
        b = G.make_goal({"kind": "best", "level": "b", "target": 50})
        _goals, reached = G.check([a, b], self.src(best=60), now=1, only_level="a")
        self.assertEqual([g["level"] for g in reached], ["a"])

    def test_describe(self) -> None:
        name = lambda k: "Bloodbath"   # noqa: E731
        self.assertEqual(G.describe(G.make_goal({"kind": "best", "level": "a", "target": 80}, level_name=name)), "Bloodbath: 80% from 0")
        self.assertEqual(G.describe(G.make_goal({"kind": "best", "level": "a", "target": 100}, level_name=name)), "Bloodbath: beat it")
        self.assertEqual(G.describe(G.make_goal({"kind": "runs", "target": 1})), "1 run a day")
        self.assertEqual(G.describe(G.make_goal({"kind": "streak", "level": "a", "from": 62.5, "to": 78, "target": 3},
                                                level_name=name)), "Bloodbath: 62.5-78% 3 times in a row")

    def test_damaged_saved_goals_are_skipped(self) -> None:
        good = G.make_goal({"kind": "runs", "target": 5})
        self.assertEqual(G.clean_goals([good, {"kind": "best"}, "x", {"kind": "runs", "id": "a", "target": True}]), [good])
        self.assertEqual(G.clean_goals("nope"), [])


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, self.done = make_app()
        self.addCleanup(self.done)
        self.app.cfg["level_profiles"] = {"id:1": {"name": "Bloodbath (1)", "threshold": 60}}
        self.app.run_stats.reset("id:1")   # (the test folder is shared: no runs from other tests)

    def run_on(self, start: float, peak: float, completed: bool = False) -> None:
        event = {"type": "complete" if completed else "run_end", "level": "id:1", "start": start, "peak": peak,
                 "full": start <= 3, "completed": completed}
        self.app._active_level_name = "Bloodbath (1)"
        self.app._record_run(event)

    def test_practice_sections(self) -> None:
        res = self.app.add_practice_section("id:1", "62", "78", False)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["name"], "Bloodbath")
        self.assertFalse(self.app.add_practice_section("id:1", 62, 78)["ok"])       # already there
        self.assertFalse(self.app.add_practice_section("id:1", 78, 62)["ok"])
        self.assertFalse(self.app.add_practice_section("id:1", "x", 62)["ok"])
        self.assertFalse(self.app.add_practice_section("", 1, 62)["ok"])
        for peak in (70, 80, 85):
            self.run_on(60, peak)
        d = self.app.get_practice("id:1")
        s = d["sections"][0]
        self.assertEqual((s["tries"], s["passed"], s["streak"], s["session"]["tries"]), (3, 2, 2, 3))
        self.assertEqual(d["levels"][0]["sections"], 1)
        res = self.app.remove_practice_section(s["id"])
        self.assertEqual(res["sections"], [])

    def test_a_goal_reached_alerts_and_runs_rules(self) -> None:
        res = self.app.add_goal({"kind": "best", "level": "id:1", "target": 50})
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["goals"][0]["text"], "Bloodbath: 50% from 0")
        with patch.object(self.app, "_rules_event") as rules:
            self.run_on(0, 40)
            rules.assert_not_called()
            self.run_on(0, 55)
            rules.assert_called_once_with("goal_reached")
        self.assertIn("Goal reached: Bloodbath: 50% from 0", self.app._alert.get("text", ""))
        goal = self.app.get_goals()["goals"][0]
        self.assertTrue(goal["done"])
        self.assertTrue(goal["done_at"])
        self.app.clear_done_goals()
        self.assertEqual(self.app.get_goals()["goals"], [])

    def test_a_streak_goal_counts_from_when_it_was_set(self) -> None:
        with patch.object(self.app.run_stats, "_clock", return_value=time.time() - 60):
            for _ in range(3):
                self.run_on(60, 90)   # before the goal: don't count
        self.app.add_goal({"kind": "streak", "level": "id:1", "from": 62, "to": 78, "target": 2})
        goal = self.app.get_goals()["goals"][0]
        self.assertEqual(goal["value"], 0)
        with patch.object(self.app.run_stats, "_clock", return_value=time.time() + 5):
            self.run_on(60, 90)
            self.run_on(60, 90)
        self.assertTrue(self.app.get_goals()["goals"][0]["done"])

    def test_bad_goals_say_why(self) -> None:
        res = self.app.add_goal({"kind": "best", "level": "", "target": 50})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "Pick a level for this goal.")
        self.assertEqual(res["goals"], [])

    def test_goal_trigger_is_offered_to_rules(self) -> None:
        import rules

        self.assertIn("goal_reached", rules.TRIGGERS)


if __name__ == "__main__":
    unittest.main()
