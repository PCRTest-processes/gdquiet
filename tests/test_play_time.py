"""Time in Geometry Dash (app/play_time.py, app/app_play_time.py): when it was open, how that's kept,
and what's shown of it on the Overview and in GD Replay. (GD Quiet Watcher's side: test_background.py.)"""

from __future__ import annotations

import datetime as _dt
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401

from _helpers import BASE_CONFIG, make_app  # noqa: E402

import app_play_time  # noqa: E402
import backup  # noqa: E402
import memory_reader  # noqa: E402
import play_time as P  # noqa: E402
import replay  # noqa: E402


def at(day: str, hour: int = 0, minute: int = 0) -> int:
    return int(time.mktime((*map(int, day.split("-")), hour, minute, 0, 0, 0, -1)))


T = at("2026-12-20", 15)


class WatchingTests(unittest.TestCase):
    def test_open_for_an_hour_is_a_session_of_an_hour(self) -> None:
        w = P.Watching()
        self.assertEqual((w.closed(), w.so_far(), w.going), (None, None, False))
        for t in range(T, T + 3601, 5):
            self.assertIsNone(w.open(t))
        self.assertEqual((w.so_far(), w.going), ((T, T + 3600), True))
        self.assertEqual(w.closed(), (T, T + 3600))
        self.assertEqual((w.closed(), w.going), (None, False))

    def test_the_pc_asleep_in_the_middle_isnt_playing(self) -> None:
        w = P.Watching()
        w.open(T)
        w.open(T + 50)
        self.assertEqual(w.open(T + 50 + 8 * 3600), (T, T + 50))   # woken up with Geometry Dash still open: a new one
        w.open(T + 60 + 8 * 3600)
        self.assertEqual(w.closed(), (T + 50 + 8 * 3600, T + 60 + 8 * 3600))

    def test_the_clock_set_back(self) -> None:
        w = P.Watching()
        w.open(T)
        w.open(T + 40)
        self.assertEqual(w.open(T - 3600), (T, T + 40))
        self.assertEqual(w.start, T - 3600)

    def test_open_since_before_it_was_first_looked_at(self) -> None:
        for since, start in ((T - 600, T - 600), (None, T), (T + 50, T), (T - 30 * 86400, T)):   # (nonsense: from now)
            w = P.Watching()
            w.open(T, since)
            self.assertEqual(w.start, start)


class KeptTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "play_time.json"
        self.kept = P.PlayTime(self.path)

    def test_noted_twice_or_by_both_counts_once(self) -> None:
        for start, end in ((T, T + 600), (T, T + 900), (T + 300, T + 1200), (T, T + 1200)):
            self.assertTrue(self.kept.add(start, end))
        self.assertEqual(self.kept.spans(), [[T, T + 1200]])

    def test_put_in_order_and_joined_when_they_nearly_touch(self) -> None:
        self.kept.add(T + 7200, T + 9000)
        self.kept.add(T, T + 600)                              # (older: GD Quiet Watcher's, added later)
        self.assertEqual(self.kept.spans(), [[T, T + 600], [T + 7200, T + 9000]])
        self.kept.add(T + 600 + P.JOIN_S, T + 1000)            # one program handing over to the other
        self.kept.add(T + 1000 + P.JOIN_S + 1, T + 2000)       # (closed for longer: another one)
        self.assertEqual(self.kept.spans(), [[T, T + 1000], [T + 1091, T + 2000], [T + 7200, T + 9000]])
        self.kept.add(T - 100, T + 9100)
        self.assertEqual(self.kept.spans(), [[T - 100, T + 9100]])

    def test_nonsense_is_never_kept(self) -> None:
        for start, end in ((T, T), (T + 5, T), (5, 900), (T, T + 8 * 86400), (True, T), (None, T), ("a", "b"), (float("nan"), T), (T, 1e12)):
            self.assertFalse(self.kept.add(start, end), (start, end))
        self.assertEqual((self.kept.spans(), self.kept.first()), ([], None))

    def test_saved_and_there_again(self) -> None:
        self.kept.save()
        self.assertFalse(self.path.exists(), "nothing to save yet")
        self.kept.add(T, T + 600)
        self.assertTrue(self.kept.save())
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"sessions": [[T, T + 600]]})
        self.assertEqual((P.PlayTime(self.path).spans(), P.PlayTime(self.path).first()), ([[T, T + 600]], T))
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["play_time.json"])

    def test_not_lost_when_it_couldnt_be_saved(self) -> None:
        self.kept.add(T, T + 600)
        with patch.object(Path, "replace", side_effect=PermissionError("in use")):
            self.assertFalse(self.kept.save())
        self.assertTrue(self.kept.save())
        self.assertEqual(P.PlayTime(self.path).spans(), [[T, T + 600]])

    def test_a_damaged_file(self) -> None:
        for text in ("", "{", "[]", '{"sessions": 5}', '{"sessions": {"a": 1}}'):
            self.path.write_text(text, encoding="utf-8")
            self.assertEqual(P.PlayTime(self.path).spans(), [], text)
        self.path.write_text(json.dumps({"sessions": [[T, T + 60], [T], "x", [None, 5], [T + 50, T + 90], [T + 9000, T + 8000]]}), encoding="utf-8")
        self.assertEqual(P.PlayTime(self.path).spans(), [[T, T + 90]])

    def test_cut_off_at_both_ends(self) -> None:
        self.kept.add(T, T + 600)
        self.assertEqual(self.kept.spans(T + 100, T + 200), [[T + 100, T + 200]])
        self.assertEqual((self.kept.spans(T + 600), self.kept.spans(0, T)), ([], []))

    def test_it_never_grows_without_end(self) -> None:
        with patch.object(P, "MAX_SESSIONS", 3):
            for n in range(6):
                self.kept.add(T + n * 1000, T + n * 1000 + 10)
        self.assertEqual([s[0] for s in self.kept.spans()], [T + 3000, T + 4000, T + 5000])


class CountedTests(unittest.TestCase):
    def test_past_midnight_is_split_between_the_days(self) -> None:
        self.assertEqual(P.by_day([[at("2026-12-20", 23, 30), at("2026-12-21", 1)], [at("2026-12-21", 5), at("2026-12-21", 6)]]),
                         {"2026-12-20": 1800, "2026-12-21": 7200})
        year = P.by_day([[at("2026-12-30", 12), at("2027-01-02", 12)]])
        self.assertEqual(sorted(year), ["2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02"])

    def test_every_second_is_counted_on_days_an_hour_longer_or_shorter(self) -> None:
        for month in (3, 4, 9, 10, 11):   # (whichever of them this PC's clocks change in)
            span = [int(time.mktime((2026, month, 1, 0, 0, 0, 0, 0, -1))), int(time.mktime((2026, month + 1, 1, 0, 0, 0, 0, 0, -1)))]
            days = P.by_day([span])
            self.assertEqual((sum(days.values()), len(days)), (span[1] - span[0], len({d for d in days if d[5:7] == f"{month:02d}"})))

    def test_a_run_in_a_session_is_counted_once_and_one_from_before_on_its_own(self) -> None:
        sessions = [[T, T + 3600]]
        self.assertEqual(P.played([T + 10, T + 3000, T + 3650], sessions), sessions)   # (just after: the same moment)
        early = T - 86400
        self.assertEqual(P.played([early, early + 600, early + 700, early + 8000, T + 5], sessions),
                         [[early, early + 730], [early + 8000, early + 8030], [T, T + 3600]])
        self.assertEqual(P.played([T + 5], []), [[T + 5, T + 35]])
        self.assertEqual((P.played([], []), P.played([], sessions)), ([], sessions))

    def test_a_short_break_is_the_same_sitting_without_its_time(self) -> None:
        self.assertEqual(P.sittings([[T, T + 600], [T + 900, T + 1500], [T + 9000, T + 9100]]), [1200, 100])
        self.assertEqual(P.sittings([]), [])


class GDQuietTests(unittest.TestCase):
    """GD Quiet noting it, and what it shows."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"APPDATA": tmp.name, "LOCALAPPDATA": str(Path(tmp.name) / "Local")})
        env.start()
        self.addCleanup(env.stop)
        self.folder = Path(tmp.name) / "GDQuiet"
        self.web_ui, self.app, done = make_app(dict(BASE_CONFIG))
        self.addCleanup(done)

    def look(self, now: float, pid: int | None, since: float | None = None) -> None:
        """One of the rules' own looks at whether Geometry Dash is open."""
        self.app._rule_edges["game_checked"] = -1e9
        with patch.object(memory_reader, "find_game_pid", lambda *_a, **_k: pid), patch.object(app_play_time.time, "time", lambda: now), \
                patch.object(app_play_time, "open_since", lambda _pid: since):
            self.app._rules_tick(time.monotonic())

    def test_noted_while_its_open_and_saved_when_its_closed(self) -> None:
        self.look(T, None)
        self.assertEqual(self.app.play_time.spans(), [])
        for t in range(T + 10, T + 121, 10):
            self.look(t, 42)
        self.assertEqual(self.app.play_time.spans(), [[T + 10, T + 120]])   # (there already while it's still open)
        self.look(T + 125, None)
        saved = json.loads((self.folder / "play_time.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"sessions": [[T + 10, T + 120]]})

    def test_opened_before_gd_quiet_was(self) -> None:
        self.look(T, 42, since=T - 1800)
        self.look(T + 5, 42, since=T - 1800)
        self.assertEqual(self.app.play_time.spans(), [[T - 1800, T + 5]])

    def test_a_look_that_failed_doesnt_end_it_and_trouble_never_stops_the_rules(self) -> None:
        self.look(T, 42)
        self.app._rule_edges["game_checked"] = -1e9
        with patch.object(memory_reader, "find_game_pid", side_effect=OSError("busy")):
            self.app._rules_tick(time.monotonic())
        self.look(T + 20, 42)
        self.assertEqual(self.app.play_time.spans(), [[T, T + 20]])
        with patch.object(self.app.play_time, "add", side_effect=RuntimeError("no")):
            self.look(T + 25, 42)
            self.look(T + 30, 42)
        self.assertTrue(self.app._rule_edges["game"])

    def test_since_when_windows_says_its_been_open(self) -> None:
        me = os.getpid()
        with patch.object(app_play_time, "awake_since", lambda: 5.0):
            started = app_play_time.open_since(me)
        self.assertTrue(0 <= time.time() - started < 3600)
        with patch.object(app_play_time, "awake_since", lambda: started + 7):   # (the PC slept after it was opened)
            self.assertEqual(app_play_time.open_since(me), started + 7)
        with patch.object(app_play_time, "awake_since", lambda: None):          # (Windows can't say: from when it's seen)
            self.assertIsNone(app_play_time.open_since(me))
        self.assertIsNone(app_play_time.open_since(2 ** 31 - 5))
        awake = app_play_time.awake_since()                                     # this very PC
        self.assertTrue(awake is None or awake <= time.time())

    def test_what_the_overview_shows(self) -> None:
        shown = self.app.get_play_time()
        self.assertEqual((len(shown["days"]), sum(s for _d, s in shown["days"]), shown["longest"], shown["since"]), (30, 0, 0, ""))
        today = _dt.date.today()
        day = [(today - _dt.timedelta(days=n)).isoformat() for n in range(40)]
        self.app.play_time.add(at(day[2], 12), at(day[2], 14))
        self.app.play_time.add(at(day[1], 23, 30), at(day[0], 0, 0) + 60)
        for minute in (0, 5, 10):                                               # runs from before anything was noted
            self.app.run_stats.add("id:14", "Clubstep", 0, 40, at=at(day[5], 18, minute))
            self.app.run_stats.add("id:15", "Another", 0, 40, at=at(day[39], 18, minute))
        self.app.run_stats.add("id:14", "Clubstep", 0, 40, at=at(day[2], 13))   # (in a session: not again)
        shown = self.app.get_play_time()
        self.assertEqual({d: s for d, s in shown["days"] if s}, {day[5]: 630, day[2]: 7200, day[1]: 1800, day[0]: 60})
        self.assertEqual((shown["days"][0][0], shown["days"][-1][0]), (day[29], day[0]))
        self.assertEqual((shown["longest"], shown["since"]), (7200, day[2]))

    def test_a_year_ago_today(self) -> None:
        today = _dt.date(2027, 3, 15)
        noon = lambda y, m, d: time.mktime((y, m, d, 12, 0, 0, 0, 0, -1))   # noqa: E731
        then, add = self.app._on_this_day, self.app.run_stats.add
        self.assertIsNone(then(today))
        add("id:1", "Easy one", 0, 95, at=noon(2027, 2, 15))
        self.assertEqual(then(today), {"months": 1, "name": "Easy one", "best": 95.0, "beaten": False})
        self.app.cfg["level_profiles"] = {"id:2": {"name": "Bloodbath", "difficulty": "extreme_demon"}, "id:3": {"name": "Jumper", "difficulty": "easy"}}
        add("id:1", "Easy one", 0, 12, at=noon(2026, 3, 15))                 # (too little to say)
        self.assertEqual(then(today)["months"], 1)
        add("id:1", "Easy one", 0, 95, at=noon(2026, 3, 15))
        add("id:2", "Bloodbath", 0, 74, at=noon(2026, 3, 15))
        self.assertEqual(then(today), {"months": 12, "name": "Bloodbath", "best": 74.0, "beaten": False})
        add("id:3", "Jumper", 0, 100, completed=True, at=noon(2026, 3, 15))
        self.assertEqual(then(today), {"months": 12, "name": "Jumper", "best": 100.0, "beaten": True})
        add("id:9", "Practised", 60, 100, completed=True, at=noon(2026, 3, 16))
        self.assertIsNone(then(_dt.date(2027, 3, 16)))                       # (the end from a start position: not beaten)
        self.assertIsNone(then(_dt.date(2028, 2, 29)))                       # (no February 29 the year before)
        self.assertIsNone(self.app.get_play_time()["then"])

    def test_it_says_whether_gd_quiet_watcher_counts_the_rest(self) -> None:
        for on, exe, said in ((False, None, None), (False, Path("x.exe"), False), (True, Path("x.exe"), True)):
            with patch.object(self.app, "_background_on", lambda on=on: on), patch.object(self.app, "_background_exe", lambda exe=exe: exe):
                self.assertIs(self.app.get_play_time()["watcher"], said)

    def test_its_in_a_backup(self) -> None:
        self.app.play_time.add(T, T + 600)
        self.app._backup_flush()
        dest = self.folder / "x.gdqbackup"
        backup.export_backup(dest, dict(self.app.cfg), self.folder, "8.8.0", copy_heart=lambda _p: False)
        import zipfile

        with zipfile.ZipFile(dest) as z:
            self.assertEqual(json.loads(z.read("play_time.json")), {"sessions": [[T, T + 600]]})

    def test_the_replays_hours(self) -> None:
        self.app.cfg["level_profiles"] = {"id:14": {"name": "Clubstep", "level_id": "14", "attempts": 9}}
        for minute in (0, 5, 10):
            self.app.run_stats.add("id:14", "Clubstep", 0, 40, at=at("2026-03-05", 18, minute))   # before it was noted: from the runs
        self.app.run_stats.add("id:14", "Clubstep", 0, 40, at=at("2026-12-20", 15, 30))
        self.app.play_time.add(T, T + 7200)                                                       # the editor and the menus too
        self.app.play_time.add(T + 7500, T + 7800)                                                # (back after five minutes)
        self.app.play_time.add(at("2026-12-31", 23), at("2027-01-01", 2))                         # only this year's part
        self.app.play_time.add(at("2025-12-24", 12), at("2025-12-24", 13))
        with patch.object(self.app, "_replay_year", lambda: 2026):
            stats = self.app.get_replay()["stats"]
        self.assertEqual((stats["seconds"], stats["sittings"], stats["longest_sitting"]), (630 + 7500 + 3600, 3, 7500))

    def test_the_replay_from_runs_only_is_as_it_was(self) -> None:
        runs = [[0, 40, at("2026-03-05", 18, m)] for m in (0, 5, 20)] + [[0, 40, at("2026-03-05", 18, 36)]]
        stats = replay.build_replay(2026, {"a": {"name": "A", "runs": runs, "days": {"2026-03-05": [40.0, 4, 0]}}}, {})
        self.assertEqual((stats["seconds"], stats["sittings"], stats["longest_sitting"]), (20 * 60 + 30 + 30, 2, 1230))


if __name__ == "__main__":
    unittest.main()
