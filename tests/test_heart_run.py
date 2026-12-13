"""Heart rate "One run": a run picked by best % or attempt number, and its heart rate."""

from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401

import heart_rate as hr  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402


def play(store: hr.HeartRateStore, t0: float, start: float, peak: float, bpm0: int, attempt: int | None,
         completed: bool = False) -> float:
    """A run from `start`% to `peak`%, one reading a second (BPM rising by 1 each),
    then a respawn reading at the start %. Returns when it ended."""
    steps = 10
    for i in range(steps + 1):
        store.add_sample(t0 + i, bpm0 + i, "id:1", start + (peak - start) * i / steps, True)
    ended = t0 + steps + 0.5
    store.add_sample(ended + 0.2, 90, "id:1", start, True)   # respawned: back at the start
    store.add_attempt("id:1", "Bloodbath", t0, ended, start, peak, start == 0.0, completed, attempt=attempt)
    return ended


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.store = hr.HeartRateStore(self.dir / "hr.db")
        self.addCleanup(self.store.close)
        t = time.time() - 3600
        t = play(self.store, t, 0.0, 30.0, 100, 41) + 5
        t = play(self.store, t, 0.0, 67.0, 120, 42) + 5
        t = play(self.store, t, 40.0, 100.0, 110, 43, completed=True) + 5   # a start position
        t = play(self.store, t, 0.0, 12.0, 130, 44) + 5

    def test_furthest_run_first_by_pct(self) -> None:
        r = self.store.run_view("id:1", "pct")
        self.assertTrue(r["completed"])
        self.assertEqual((r["attempt"], r["peak_pct"], r["position"], r["count"]), (43, 100.0, 1, 4))
        r = self.store.run_view("id:1", "pct", r["id"], step=1)
        self.assertEqual((r["attempt"], r["peak_pct"], r["position"]), (42, 67.0, 2))

    def test_latest_first_by_attempt_and_the_arrows(self) -> None:
        r = self.store.run_view("id:1", "attempt")
        self.assertEqual((r["attempt"], r["position"]), (44, 4))
        r = self.store.run_view("id:1", "attempt", r["id"], step=-2)
        self.assertEqual(r["attempt"], 42)
        r = self.store.run_view("id:1", "attempt", r["id"], step=-10)   # stops at the first
        self.assertEqual((r["attempt"], r["position"]), (41, 1))
        self.assertEqual(r["numbered"], {"count": 4, "min": 41, "max": 44})

    def test_picked_by_value_or_the_closest(self) -> None:
        self.assertEqual(self.store.run_view("id:1", "attempt", value=42)["attempt"], 42)
        self.assertEqual(self.store.run_view("id:1", "attempt", value=1000)["attempt"], 44)
        self.assertEqual(self.store.run_view("id:1", "pct", value=65)["peak_pct"], 67.0)
        self.assertEqual(self.store.run_view("id:1", "pct", value=100)["attempt"], 43)

    def test_readings_end_at_the_death_and_go_in_5_pct_steps(self) -> None:
        r = self.store.run_view("id:1", "attempt", value=42)
        self.assertEqual(len(r["points"]), 11)                  # the respawn reading isn't part of it
        self.assertEqual(r["points"][0], [0.0, 120, 0.0])
        self.assertEqual(r["points"][-1][1:], [130, 67.0])
        self.assertEqual((r["max_bpm"], r["min_bpm"]), (130, 120))
        self.assertEqual(r["steps"][0]["from"], 0.0)
        self.assertEqual(r["steps"][-1]["from"], 65.0)
        self.assertTrue(all(s["to"] - s["from"] == 5.0 for s in r["steps"]))
        self.assertEqual(sum(s["readings"] for s in r["steps"]), 11)
        done = self.store.run_view("id:1", "pct")
        self.assertEqual(done["steps"][-1]["to"], 100.0)        # 100% goes in the last step

    def test_no_runs(self) -> None:
        self.assertIsNone(self.store.run_view("id:2"))

    def test_an_older_file_gets_the_attempt_column(self) -> None:
        old = self.dir / "old.db"
        db = sqlite3.connect(old)
        db.execute("CREATE TABLE attempts (id INTEGER PRIMARY KEY AUTOINCREMENT, level TEXT NOT NULL, name TEXT NOT NULL,"
                   " started REAL NOT NULL, ended REAL NOT NULL, start_pct REAL, peak_pct REAL, full INTEGER,"
                   " completed INTEGER NOT NULL, avg_bpm REAL, max_bpm INTEGER, end_bpm INTEGER, readings INTEGER)")
        db.execute("INSERT INTO attempts (level, name, started, ended, start_pct, peak_pct, full, completed, avg_bpm,"
                   " max_bpm, end_bpm, readings) VALUES ('id:1', 'x', 1, 2, 0, 50, 1, 0, 100, 110, 105, 2)")
        db.commit()
        db.close()
        store = hr.HeartRateStore(old)
        self.addCleanup(store.close)
        r = store.run_view("id:1", "attempt")
        self.assertIsNone(r["attempt"])
        self.assertEqual(r["numbered"]["count"], 0)
        self.assertEqual(store.attempt_series("id:1")["totals"]["attempts"], 1)   # the rest still works


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        with self.app.cfg_lock:
            self.app.cfg["level_profiles"] = {"id:1": {"name": "Bloodbath", "attempts": 10}}

    def test_numbers_from_gd_quiets_count(self) -> None:
        self.app._stats_pending = {"id:1": {"best": 0.0, "attempts": 2}}
        self.app._heart_note_new_run("id:1")
        self.assertEqual(self.app._heart_run_no, 13)            # 10 saved + 2 not saved yet + this one
        self.app._heart_note_new_run("id:1")                     # the count hasn't caught up: still goes up
        self.assertEqual(self.app._heart_run_no, 14)

    def test_numbers_from_game_memory(self) -> None:
        self.app.watcher = SimpleNamespace(memory_level_info=SimpleNamespace(attempts=500),
                                           memory_level_label="Bloodbath (1)")
        self.app._active_memory_label, self.app._active_memory_key = "Bloodbath (1)", "id:1"
        self.app._heart_note_new_run("id:1")
        self.assertEqual(self.app._heart_run_no, 500)
        self.app._heart_note_new_run("id:1")                     # a read that lagged behind
        self.assertEqual(self.app._heart_run_no, 501)
        self.app.watcher.memory_level_info.attempts = 510
        self.app._heart_note_new_run("id:1")
        self.assertEqual(self.app._heart_run_no, 510)

    def test_saved_with_the_run(self) -> None:
        self.app._heart_run_no, self.app._heart_run_level = 77, "id:1"
        with patch.object(self.app, "_heart_on", return_value=True), \
                patch.object(self.app.heart_store, "add_attempt") as add:
            self.app._heart_attempt({"type": "run_end", "level": "id:1", "started_at": time.monotonic() - 5,
                                     "start": 0.0, "peak": 50.0, "full": True, "completed": False})
            self.app._heart_attempt({"type": "run_end", "level": "id:2", "started_at": time.monotonic() - 5,
                                     "start": 0.0, "peak": 50.0, "full": True, "completed": False})
        self.assertEqual(add.call_args_list[0].kwargs["attempt"], 77)
        self.assertIsNone(add.call_args_list[1].kwargs["attempt"])   # another level's number isn't used

    def test_page_call_checks_what_it_gets(self) -> None:
        api = self.web_ui.WebApi(self.app)
        self.assertFalse(api.get_heart_run("id:1")["ok"])          # heart rate not turned on
        with self.app.cfg_lock:
            self.app.cfg["heart_rate_accepted"] = True
        with patch.object(self.app.heart_store, "run_view", return_value=None) as view:
            api.get_heart_run("id:1", "attempt", "7", "abc", True)
            api.get_heart_run("id:1", "pct", 3, 67.5, 99999)
        self.assertEqual(view.call_args_list[0].args, ("id:1", "attempt", None, None, 0))
        self.assertEqual(view.call_args_list[1].args, ("id:1", "pct", 3, 67.5, 1000))


if __name__ == "__main__":
    unittest.main()
