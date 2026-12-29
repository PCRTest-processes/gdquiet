"""GD Quiet Watcher (app/background.py): what it writes about what you play, when it reads and
when it doesn't, and that there's nothing in it that could mute, press keys or go online."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))
import _isolation  # noqa: E402,F401

from _helpers import BASE_CONFIG, make_app  # noqa: E402

import background as B  # noqa: E402
import config  # noqa: E402
from memory_reader import LevelInfo  # noqa: E402

PAGE_TESTS = ROOT / "tests" / "page"
YES = {"background_on": True, "background_terms": B.TERMS_VERSION}
CLUB = LevelInfo("Clubstep", 14, stars=14, difficulty="easy_demon", attempts=5000, best=62, practice_best=100)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class OwnTime:
    """background.py's `time` with this clock. (Patching the real time.monotonic would change it for
    every thread, and one left over from another test then pushes the clock along.)"""

    def __init__(self, tick) -> None:
        self.monotonic = tick

    def __getattr__(self, name: str):
        return getattr(time, name)


def recorder() -> tuple[B.Recorder, list[dict], Clock]:
    lines: list[dict] = []
    clock = Clock()
    return B.Recorder(lines.append, wall=lambda: 1_766_000_000 + clock.t, clock=clock), lines, clock


def play(rec: B.Recorder, clock: Clock, percents: list[float], step: float = 0.1) -> None:
    for pct in percents:
        clock.t += step
        rec.percent(pct)


def run_to(end: float, start: float = 0.0, step: float = 0.4) -> list[float]:
    out, pct = [start] * 3, start   # (a moment at the start, as in the game)
    while pct < end:
        out.append(round(pct, 2))
        pct += step
    return out + [end] * 6   # (the % stays where you died until the respawn)


class RecorderTests(unittest.TestCase):
    def test_each_run_and_the_levels_own_numbers(self) -> None:
        rec, lines, clock = recorder()
        rec.menu()
        clock.t += 1
        rec.level(CLUB)
        play(rec, clock, run_to(34.5) + run_to(12.0) + run_to(100.0) + run_to(3.0))
        rec.level(LevelInfo("Clubstep", 14, stars=14, difficulty="easy_demon", attempts=5004, best=100, practice_best=100))
        clock.t += 1
        rec.menu()
        runs = [(r["from"], r["to"], r["done"], r["full"]) for r in lines if r["what"] == "run"]
        self.assertEqual(runs, [(0.0, 34.5, False, True), (0.0, 12.0, False, True), (0.0, 100.0, True, True)])   # (the last one was cut short)
        numbers = [r for r in lines if r["what"] == "level"]
        self.assertEqual([(r["attempts"], r["best"]) for r in numbers], [(5000, 62), (5004, 100)])
        self.assertEqual((numbers[0]["level"], numbers[0]["id"], numbers[0]["difficulty"], numbers[0]["stars"]), ("Clubstep", 14, "easy_demon", 14))
        self.assertGreater([r for r in lines if r["what"] == "time"][0]["seconds"], 30)
        for line in lines:   # GD Quiet reads every one of them back
            self.assertIsNotNone(B.clean_line(json.dumps(line)), line)

    def test_a_start_position_and_a_run_joined_part_way(self) -> None:
        rec, lines, clock = recorder()
        rec.level(CLUB)                              # (never seen the menus: GD Quiet was just closed mid-run)
        play(rec, clock, run_to(80.0, start=41.0))   # where that run started isn't known
        play(rec, clock, run_to(55.0, start=41.0) + [41.0, 41.0, 41.4])
        runs = [(r["from"], r["to"], r["full"]) for r in lines if r["what"] == "run"]
        self.assertEqual(runs, [(41.0, 55.0, False)])

    def test_another_level_and_the_numbers_now_and_then(self) -> None:
        rec, lines, clock = recorder()
        rec.level(CLUB)
        clock.t += B.NUMBERS_EVERY_S + 1
        rec.level(LevelInfo("Clubstep", 14, attempts=5010, best=62, practice_best=100, stars=14, difficulty="easy_demon"))
        clock.t += 5
        rec.level(LevelInfo("My level", 0, attempts=3, best=10))
        self.assertEqual([(r["what"], r["level"]) for r in lines],
                         [("level", "Clubstep"), ("level", "Clubstep"), ("time", "Clubstep"), ("level", "My level")])
        rec.leave()
        rec.leave()   # (nothing twice)
        self.assertEqual(len(lines), 4)


def entries(where: Path | None = None) -> list[dict]:
    return [e for batch in B.take(where) for e in batch.entries]


class OpenTests(unittest.TestCase):
    """When Geometry Dash was open: from when to when, in lines of their own."""

    def look(self, rec: B.Recorder, clock: Clock, seconds: int, is_open: bool = True) -> None:
        for _ in range(0, seconds, 4):
            clock.t += 4
            rec.game(is_open)

    def spans(self, lines: list[dict]) -> list[tuple[int, int]]:
        self.assertEqual([line for line in lines if B.clean_line(json.dumps(line)) is None], [])
        return [(line["from"] - 1_766_000_000, line["to"] - 1_766_000_000) for line in lines if line["what"] == "open"]

    def test_from_when_its_opened_to_when_its_closed(self) -> None:
        rec, lines, clock = recorder()
        rec.game(False)
        self.look(rec, clock, 100)
        self.assertEqual(lines, [])
        rec.game(False)
        rec.game(False)
        self.assertEqual(self.spans(lines), [(1004, 1100)])

    def test_written_now_and_then_for_when_the_pc_is_switched_off(self) -> None:
        rec, lines, clock = recorder()
        self.look(rec, clock, 400)
        self.assertEqual(self.spans(lines), [(1004, 1124), (1004, 1244), (1004, 1364)])

    def test_the_pc_asleep_with_it_open(self) -> None:
        rec, lines, clock = recorder()
        self.look(rec, clock, 60)
        clock.t += 30_000
        self.look(rec, clock, 60)
        rec.game(False)
        self.assertEqual(self.spans(lines), [(1004, 1060), (31_064, 31_120)])


class FileTests(unittest.TestCase):
    def test_it_looks_in_gd_quiets_own_folder(self) -> None:
        self.assertEqual((B.data_folder(), B.settings_path()), (config.app_data_dir(), config.config_path()))

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.where = Path(tmp.name) / "background"

    def line(self, at: int = 1_766_000_000, **more) -> dict:
        return {"at": at, "what": "run", "level": "Clubstep", "id": 14, "from": 0, "to": 30.5, "done": False, "full": True, **more}

    def test_taken_once_and_nothing_lost_if_gd_quiet_closes_in_the_middle(self) -> None:
        self.assertEqual(B.take(self.where), [])
        B.write_line(self.line(), self.where)
        self.assertEqual(B.waiting_runs(self.where), 1)
        self.assertEqual(len(entries(self.where)), 1)
        B.write_line(self.line(to=44.0), self.where)            # written while GD Quiet was busy, and it closed before taken()
        self.assertEqual([e["to"] for e in entries(self.where)], [30.5, 44.0])
        B.taken(B.take(self.where))
        self.assertEqual(B.take(self.where), [])

    def test_damaged_lines_are_left_out(self) -> None:
        good = json.dumps(self.line())
        bad = ["", "{", "[1]", json.dumps(self.line(at=5)), json.dumps(self.line(id=-3)), json.dumps(self.line(level="", id=0)),
               json.dumps(self.line(**{"from": 50, "to": 20})), json.dumps(self.line(to="far")), json.dumps(self.line(what="mute")),
               json.dumps(self.line(id=True)), '{"at":NaN,"what":"run"}',
               *(json.dumps({"at": 1_766_000_000, "what": "open", "from": a, "to": b})
                 for a, b in ((1_766_000_000, 1_766_000_000), (1_766_000_009, 1_766_000_000), (5, 1_766_000_000), (1_766_000_000, 1_776_000_000), ("a", 1)))]
        self.where.mkdir(parents=True)
        (self.where / B.PLAYED_FILE).write_text("\n".join([*bad, good, good[:40]]), encoding="utf-8")
        self.assertEqual([(e["level"], e["to"]) for e in entries(self.where)], [("Clubstep", 30.5)])

    def test_the_file_never_grows_without_end(self) -> None:
        with patch.object(B, "MAX_PLAYED_BYTES", 300):
            for _ in range(50):
                B.write_line(self.line(), self.where)
            B.write_line({"at": 1_766_000_000, "what": "level", "level": "Clubstep", "id": 14, "attempts": 9}, self.where)
        self.assertLess((self.where / B.PLAYED_FILE).stat().st_size, 800)
        self.assertEqual(entries(self.where)[-1]["attempts"], 9)   # (the levels' own numbers still are)

    def test_forget_leaves_only_what_isnt_added_yet(self) -> None:
        B.write_line(self.line(), self.where)
        (self.where / B.STATUS_FILE).write_text("{}")
        B.forget(self.where)
        self.assertEqual([p.name for p in self.where.iterdir()], [B.PLAYED_FILE])
        B.taken(B.take(self.where))
        self.assertEqual(list(self.where.iterdir()), [])

    def test_a_file_that_cant_be_read_is_never_deleted(self) -> None:
        B.write_line(self.line(), self.where)
        B.take(self.where)
        B.write_line(self.line(to=44.0), self.where)
        real = Path.read_bytes

        def held(path):
            if path.name == B.TAKEN_FILE:
                raise PermissionError("in use")
            return real(path)

        with patch.object(Path, "read_bytes", held), patch.object(B.time, "sleep"):
            got = B.take(self.where)
        self.assertEqual([e["to"] for b in got for e in b.entries], [44.0])
        self.assertTrue(B.taken(got))
        self.assertEqual([e["to"] for e in entries(self.where)], [30.5])   # there next time


class Reader:
    """A pretend Geometry Dash: `script` is what each look finds: a %, "menu", or None (can't be read)."""

    process_name = "geometrydash.exe"

    def __init__(self, script: list) -> None:
        self.script, self.now, self.closed = script, "menu", False
        self.status, self.message, self.in_level = "menu", "", False

    def read_percent(self):
        self.now = self.script.pop(0) if self.script else self.now
        self.in_level = {"menu": False, None: None}.get(self.now, True) if not isinstance(self.now, float) else True
        self.status = "unavailable" if self.now is None else "ok"
        return self.now if isinstance(self.now, float) else None

    def read(self):
        return CLUB if self.in_level else None

    def close(self) -> None:
        self.closed = True


class ProgramTests(unittest.TestCase):
    """The program, with its waiting made instant and Windows' answers made up."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"APPDATA": tmp.name, "LOCALAPPDATA": str(Path(tmp.name) / "Local")})
        env.start()
        self.addCleanup(env.stop)
        self.settings(YES)
        self.open = False
        self.game: int | None = 42
        for name, value in (("MUTEX", f"Local\\gdq-test-{os.getpid()}-{id(self)}"), ("STOP_EVENT", f"Local\\gdq-test-stop-{os.getpid()}-{id(self)}"),
                            ("gd_quiet_open", lambda: self.open), ("find_process", lambda _n: self.game), ("_step_back", lambda _k: None)):
            p = patch.object(B, name, value)
            p.start()
            self.addCleanup(p.stop)

    def settings(self, cfg: dict) -> None:
        B.settings_path().parent.mkdir(parents=True, exist_ok=True)
        B.settings_path().write_text(json.dumps(cfg), encoding="utf-8")

    def written(self) -> list[dict]:
        try:
            return [json.loads(line) for line in (B.folder() / B.PLAYED_FILE).read_text(encoding="utf-8").splitlines()]
        except OSError:
            return []

    def go(self, script: list, on_wait=None) -> B.Background:
        """Run it until the script is used up (a second of the clock passes each wait)."""
        program = B.Background("8.8.0")
        reader = Reader(script)
        waits = [0]

        def wait(_seconds: float) -> bool:
            waits[0] += 1
            if on_wait:
                on_wait(waits[0], program)
            return not reader.script or waits[0] > 5000

        class Made:
            def __new__(cls, *_a, **_k):
                return reader

        clock = Clock()

        def tick() -> float:
            clock.t += 0.05
            return clock.t

        with patch("memory_reader.GameLevelReader", Made), patch.object(program, "wait", wait), patch.object(B, "time", OwnTime(tick)):
            program.recorder = B.Recorder(clock=tick, wall=lambda: 1_766_000_000 + clock.t)
            program.run()
        self.reader, self.waits = reader, waits[0]
        return program

    def test_never_without_the_players_yes_to_the_terms_as_they_are_now(self) -> None:
        for cfg in ({}, {"background_on": True}, {"background_on": True, "background_terms": B.TERMS_VERSION - 1},
                    {"background_on": False, "background_terms": B.TERMS_VERSION}, {"background_on": 1, "background_terms": B.TERMS_VERSION}):
            self.settings(cfg)
            self.go([20.0] * 50)
            self.assertEqual((self.waits, self.written()), (0, []), cfg)
        B.settings_path().unlink()
        self.go([20.0] * 50)
        self.assertEqual(self.waits, 0)

    def test_keeps_track_while_gd_quiet_is_closed(self) -> None:
        self.go(["menu"] * 5 + [float(p) for p in run_to(25.0)] + [float(p) for p in run_to(8.0)] + ["menu"] * 20)
        runs = [(r["from"], r["to"]) for r in self.written() if r["what"] == "run"]
        self.assertEqual(runs, [(0.0, 25.0)])
        self.assertEqual({r["what"] for r in self.written()}, {"run", "level", "time", "open"})
        self.assertTrue(self.reader.closed)

    def opened(self) -> list[int]:
        """How long each "open" line says it was."""
        return [r["to"] - r["from"] for r in self.written() if r["what"] == "open"]

    def test_notes_when_geometry_dash_is_open_also_in_its_menus(self) -> None:
        def closed_after_a_while(n: int, program: B.Background) -> None:
            if n == 150:
                self.assertEqual((self.opened(), program.recorder.session.going), ([], True))
                self.game = None                         # Geometry Dash is closed...
            if n == 250:
                self.assertEqual((len(self.opened()), program.reader, program.recorder.session.going), (1, None, False))
                self.game = 43                           # ... and opened again

        self.go(["menu"] * 400, closed_after_a_while)
        self.assertEqual(len(self.opened()), 2)
        self.assertEqual({r["what"] for r in self.written()}, {"open"})
        self.assertTrue(all(length > 3 for length in self.opened()), self.opened())

    def test_gd_quiet_notes_it_once_its_opened(self) -> None:
        def opened(n: int, program: B.Background) -> None:
            if n == 150:
                self.open = True
            if n == 152:
                self.assertEqual((len(self.opened()), program.recorder.session.going), (1, False))
                self.reader_script.clear()

        self.reader_script = ["menu"] * 400
        self.go(self.reader_script, opened)
        self.assertEqual(len(self.opened()), 1)

    def test_only_what_its_switches_are_on_for(self) -> None:
        for off, left in (("background_runs", {"level", "time", "open"}), ("background_numbers", {"run", "time", "open"}),
                          ("background_time", {"run", "level", "open"}), ("background_open", {"run", "level", "time"})):
            with self.subTest(off=off):
                (B.folder() / B.PLAYED_FILE).unlink(missing_ok=True)
                self.settings({**YES, off: False})
                self.go(["menu", *map(float, run_to(40.0)), 0.0, 1.0, "menu", "menu"])
                self.assertEqual({e["what"] for e in self.written()}, left)

    def test_the_games_memory_isnt_read_for_when_its_open(self) -> None:
        self.settings({**YES, "background_runs": False, "background_numbers": False, "background_time": False})
        steps = []

        def later(n: int, program: B.Background) -> None:
            steps.append((program.said[0], program.reader))
            if n == 80:
                self.game = None    # (closed)
            if n == 90:
                program.k32.SetEvent(program.stop)
                script.clear()

        script = [50.0] * 9
        with patch.object(B, "STAND_BY_S", 1.5):
            self.go(script, later)
        self.assertEqual({reader for _, reader in steps}, {None}, "never attached to the game")
        self.assertEqual((steps[10][0], steps[85][0]), ("watching", "waiting"))
        self.assertEqual({e["what"] for e in self.written()}, {"open"})
        self.settings({**YES, **{key: False for key in B.KEEPS.values()}})
        (B.folder() / B.PLAYED_FILE).unlink()
        self.game, script = 42, [50.0] * 9
        self.go(script, later)
        self.assertEqual(self.written(), [], "all off: nothing")

    def test_paused_it_does_nothing_until_then_and_goes_on_by_itself(self) -> None:
        self.settings({**YES, "background_paused_until": time.time() + 3600})
        looked = []
        with patch.object(B, "find_process", lambda _n: looked.append(1) or 42):
            def over(n: int, program: B.Background) -> None:
                if n == 30:
                    self.assertEqual((looked, program.reader, self.written(), program.said[0]), ([], None, [], "paused"))
                    self.settings({**YES, "background_paused_until": time.time() - 1})
            self.go(["menu"] * 5 + [float(p) for p in run_to(25.0)] + [float(p) for p in run_to(8.0)] + ["menu"] * 20, over)
        self.assertEqual([(r["from"], r["to"]) for r in self.written() if r["what"] == "run"], [(0.0, 25.0)])

    def test_what_counts_as_a_pause(self) -> None:
        for until, paused in ((1060, 1060), (1000, 0), (900, 0), (0, 0), (None, 0), (True, 0), ("1060", 0), (1000 + 49 * 3600, 0)):
            self.assertEqual(B.paused_until({"background_paused_until": until}, 1000.0), paused, until)
        self.assertEqual(B.paused_until({}, 1000.0), 0)

    def test_stands_by_while_gd_quiet_is_open(self) -> None:
        self.open = True

        def opened_for_a_while(n: int, program: B.Background) -> None:
            if n == 1:
                self.assertEqual((program.said[0], program.reader), ("standby", None))
            if n == 5:
                self.open = False                        # GD Quiet is closed: now it reads
            if n == 60:
                self.open = True                         # and opened again: it stops straight away
            if n == 90:
                self.assertIsNone(program.reader)
                program.k32.SetEvent(program.stop)
                self.reader_script.clear()

        self.reader_script = [float(p) for p in run_to(90.0)]
        self.go(self.reader_script, opened_for_a_while)
        self.assertGreater(len(self.written()), 0)

    def test_turned_off_while_it_runs(self) -> None:
        def turn_off(n: int, _program: B.Background) -> None:
            if n == 40:
                self.settings({**YES, "background_on": False})

        self.go([float(p) for p in run_to(99.0)] * 20, turn_off)
        self.assertLess(self.waits, 200)
        self.assertFalse(B.running())

    def test_makes_way_for_an_older_launcher_but_not_for_the_new_one(self) -> None:
        base = Path(os.environ["LOCALAPPDATA"]) / "GDQuiet"
        base.mkdir(parents=True)
        for version, closes in (("11", False), ("10", True)):
            (base / "launcher_version.txt").write_text(version)
            (base / "launcher.txt").write_text(str(base / "GDQuiet.exe"))
            os.utime(base / "launcher.txt", (1, 1))

            def started(n: int, _program: B.Background) -> None:
                if n == 30:
                    os.utime(base / "launcher.txt")

            script = [float(p) for p in run_to(60.0)]
            self.go(script, started)
            self.assertEqual(bool(script), closes, version)   # (some of the script left: it closed before the end)

    def test_only_one_of_them_and_it_closes_when_asked(self) -> None:
        self.game = None   # (Geometry Dash isn't open: it only waits)
        threads = []
        for _ in range(2):
            thread = threading.Thread(target=B.Background("8.8.0").run, daemon=True)
            thread.start()
            threads.append(thread)
            time.sleep(0.4)
        self.assertTrue(threads[0].is_alive())
        self.assertFalse(threads[1].is_alive())   # the second one left again
        self.assertTrue(B.running())
        self.assertEqual(B.read_status().get("state"), "waiting")
        self.assertTrue(B.ask_to_close())
        threads[0].join(3)
        self.assertFalse(threads[0].is_alive() or B.running())
        self.assertEqual((B.read_status()["state"], B.read_status()["version"]), ("closed", "8.8.0"))

    def test_a_level_that_cant_be_read_is_searched_for_less_and_less(self) -> None:
        # (After a game update: each search goes through a lot of memory, and it was ten a second.)
        program = B.Background("8.8.0")
        looked: list[float] = []
        clock = [1000.0]

        class Unreadable:
            in_level, message = True, ""

            def read_percent(self) -> float:
                return 10.0

            def read(self) -> None:
                looked.append(clock[0])

        reader = program.reader = Unreadable()
        with patch.object(B.time, "monotonic", lambda: clock[0]):
            for _ in range(1200):   # two minutes in the level
                program._read()
                clock[0] += 0.1
            self.assertLess(len(looked), 20)
            self.assertLessEqual(looked[1] - looked[0], 0.7)   # (a level still loading is read soon)
            reader.in_level = False
            program._read()
            clock[0] += 0.1
            reader.in_level, before = True, len(looked)
            program._read()
            self.assertEqual(len(looked), before + 1)           # another level: straight away

    def test_trouble_never_makes_it_spin(self) -> None:
        with patch.object(B.Background, "look", side_effect=OSError("odd")):
            self.go([1.0] * 50)
        self.assertLessEqual(self.waits, 10)
        self.assertIn("trouble: OSError: odd", (B.folder() / B.LOG_FILE).read_text(encoding="utf-8"))


class AddedToGDQuietTests(unittest.TestCase):
    """GD Quiet's side (app_background.py): the agreement, and adding what was kept track of."""

    AT = int(time.mktime((2026, 12, 20, 15, 0, 0, 0, 0, -1)))

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"APPDATA": tmp.name, "LOCALAPPDATA": str(Path(tmp.name) / "Local")})
        env.start()
        self.addCleanup(env.stop)
        for name, value in (("MUTEX", f"Local\\gdq-app-{os.getpid()}-{id(self)}"), ("STOP_EVENT", f"Local\\gdq-app-stop-{os.getpid()}-{id(self)}")):
            p = patch.object(B, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.web_ui, self.app, done = make_app({**BASE_CONFIG, **YES, "level_auto_add": True, "memory_reading_accepted": True, "memory_read_level_id": True,
                                                "memory_read_level_name": True, "memory_read_stats": True, "level_label_enabled": True,
                                                "level_profiles": {"id:14": {"name": "Clubstep", "level_id": "14", "enabled": True, "mute_at_percent": 50.0,
                                                                             "gd_attempts": 5000, "gd_best": 62, "attempts": 100, "best_percent": 61.5}}})
        self.addCleanup(done)

    def wrote(self, *entries: dict) -> None:
        for i, e in enumerate(entries):
            B.write_line({"at": self.AT + 60 * i, "level": "Clubstep", "id": 14, **e})

    def run_(self, start: float, end: float, **more) -> dict:
        return {"what": "run", "from": start, "to": end, "done": end >= 100, "full": start == 0, **more}

    def numbers(self, attempts: int, best: int, **more) -> dict:
        return {"what": "level", "attempts": attempts, "best": best, "practice": 100, "stars": 14, "difficulty": "easy_demon", **more}

    def test_levels_runs_deaths_and_a_summary(self) -> None:
        self.wrote(self.numbers(5000, 62), self.run_(0, 30.5), self.run_(0, 71.2), self.run_(41, 90), self.numbers(5004, 71),
                   {"what": "time", "seconds": 600}, {"level": "My layout", "id": 0, **self.run_(0, 12)}, {"level": "Bloodbath", "id": 10565740, **self.run_(0, 3)})
        got = self.app._background_take_in()
        levels = self.app.cfg["level_profiles"]
        club = levels["id:14"]
        self.assertEqual((club["gd_attempts"], club["gd_best"], club["attempts"], club["best_percent"]), (5004, 71, 104, 71.2))
        self.assertEqual((club["mute_at_percent"], club["enabled"], club["last_played"]), (50.0, True, self.AT + 60 * 5))   # (its settings are left alone)
        self.assertEqual({p["name"]: p["enabled"] for p in levels.values()}, {"Clubstep": True, "My layout": False, "Bloodbath": False})
        self.assertEqual(self.app.run_stats.runs_of("id:14"), [[0.0, 30.5, self.AT + 60], [0.0, 71.2, self.AT + 120], [41.0, 90.0, self.AT + 180]])
        self.assertEqual(self.app.run_stats.runs_on("2026-12-20", "id:14"), 3)     # on the day it was played, not today
        self.assertEqual(self.app.deaths.summary("id:14")["total"], 2)             # (from the start of the level only)
        self.assertEqual((got["runs"], got["levels_played"], got["seconds"]), (5, 3, 600))
        first = got["levels"][0]
        self.assertEqual((first["name"], first["new_best"], first["before"], first["best"], first["beaten"]), ("Clubstep", True, 62.0, 71.2, False))
        self.assertEqual(self.app.get_state()["background"]["runs"], 5)
        self.assertIsNone(self.app.seen_background_summary()["background"])         # closed on the Overview: not there again
        self.assertEqual(self.app.get_background()["last"]["runs"], 5)             # (Settings still says it)

    def open_(self, start: int, end: int) -> dict:
        return {"what": "open", "from": self.AT + start, "to": self.AT + end}

    def test_when_geometry_dash_was_open(self) -> None:
        self.app.play_time.add(self.AT - 600, self.AT - 30)                 # (GD Quiet's own, until it was closed)
        self.wrote(self.open_(0, 300), self.run_(0, 30.5), {"what": "time", "seconds": 200}, self.open_(0, 1500), self.open_(9000, 9600))
        got = self.app._background_take_in()
        self.assertEqual((got["runs"], got["seconds"], got["open"]), (1, 200, 1500 + 600))
        kept = [[self.AT - 600, self.AT + 1500], [self.AT + 9000, self.AT + 9600]]
        self.assertEqual(self.app.play_time.spans(), kept)
        self.assertEqual(json.loads((config.app_data_dir() / "play_time.json").read_text(encoding="utf-8")), {"sessions": kept})
        self.assertFalse(B.something_waiting())

    def test_only_the_menus_were_open(self) -> None:
        self.wrote(self.open_(0, 1800))
        self.assertIsNone(self.app._background_take_in())                   # (no runs: nothing to say on the Overview's card)
        self.assertEqual((self.app.play_time.spans(), self.app._background_summary(self.app.cfg)), ([[self.AT, self.AT + 1800]], None))
        self.assertFalse(B.something_waiting())

    def test_when_it_was_open_stays_there_until_its_saved(self) -> None:
        self.wrote(self.open_(0, 1800), self.run_(0, 30.5))
        with patch.object(self.app.play_time, "save", lambda: False):
            self.app._background_take_in()
        self.assertTrue(B.something_waiting())
        self.app._background_take_in()
        self.assertEqual((self.app.play_time.spans(), len(self.app.run_stats.runs_of("id:14"))), ([[self.AT, self.AT + 1800]], 1))
        self.assertFalse(B.something_waiting())

    def test_added_once_even_if_gd_quiet_closed_in_the_middle(self) -> None:
        self.wrote(self.run_(0, 30))
        with patch.object(self.app, "_save_cfg", side_effect=RuntimeError("closed")), self.assertRaises(RuntimeError):
            self.app._background_take_in()
        self.assertTrue((B.folder() / B.TAKEN_FILE).is_file())   # still there for next time
        self.app._background_take_in()
        self.assertIsNone(self.app._background_take_in())
        self.assertFalse((B.folder() / B.TAKEN_FILE).exists())
        self.check_added_once()

    def check_added_once(self) -> None:
        self.assertEqual(len(self.app.run_stats.runs_of("id:14")), 1)
        self.assertEqual(self.app.deaths.summary("id:14")["total"], 1)
        self.assertEqual(self.app.cfg["level_profiles"]["id:14"]["attempts"], 101)

    def test_kept_until_all_of_it_is_saved_and_then_not_added_again(self) -> None:
        for broken in ("run_stats", "deaths", "settings"):
            with self.subTest(broken):
                self.setUp()
                self.wrote(self.run_(0, 30))
                if broken == "settings":
                    bad = patch.object(self.web_ui, "save_config", side_effect=OSError("disk full"))
                else:
                    store = getattr(self.app, broken)
                    bad = patch.object(store, "_path", Path(store._path).parent / "no such folder" / "x.json")
                with bad:
                    self.app._background_take_in()
                self.assertTrue(B.something_waiting())
                # GD Quiet ended there: the next one has only what was saved.
                self.app.run_stats = type(self.app.run_stats)(self.app.run_stats._path)
                self.app.deaths = type(self.app.deaths)(self.app.deaths._path)
                if broken == "settings":
                    self.app.cfg["background_added"] = []
                    self.app.cfg["level_profiles"]["id:14"]["attempts"] = 100
                self.app._background_take_in()
                self.assertFalse(B.something_waiting())
                self.check_added_once()

    def test_a_best_from_before_on_a_level_that_isnt_saved(self) -> None:
        self.app.cfg["level_auto_add"] = False
        key = self.app._level_key_for("Not saved", 99, {})
        self.app.run_stats.add(key, "Not saved", 0, 100, completed=True)
        self.wrote({"level": "Not saved", "id": 99, **self.run_(0, 100)}, {"level": "Not saved", "id": 99, **self.run_(0, 20)})
        row = self.app._background_take_in()["levels"][0]
        self.assertEqual((row["beaten"], row["new_best"], row["best"], row["before"]), (False, False, 100.0, 100.0))

    def test_a_new_best_is_news_once(self) -> None:
        """Geometry Dash keeps whole numbers: 71 for 71.2, which was then a new best again every time."""
        def said(*wrote: dict) -> tuple:
            self.wrote(*wrote)
            row = self.app._background_take_in()["levels"][0]
            return row["new_best"], row["before"], row["best"], row["beaten"]

        club = lambda: self.app.cfg["level_profiles"]["id:14"]
        self.assertEqual(said(self.run_(0, 71.2), self.numbers(5001, 71)), (True, 62.0, 71.2, False))
        self.assertEqual(said(self.run_(0, 71.2), self.run_(0, 71.1), self.numbers(5003, 71)), (False, 71.2, 71.2, False))
        self.assertEqual(said(self.run_(0, 71.6), self.numbers(5004, 71)), (True, 71.2, 71.6, False))
        club()["best_percent"] = 100.0                            # GD Quiet's own count was wrong (a practice run)
        self.assertEqual(said(self.run_(0, 80), self.numbers(5005, 80)), (True, 71.0, 80, False))
        # Its numbers aren't kept up to date (no memory reading): 80 is from some time ago.
        self.app.cfg["memory_reading_accepted"], club()["best_percent"] = False, 80.0
        self.assertEqual(said(self.run_(0, 91.5)), (True, 80.0, 91.5, False))
        self.assertEqual(said(self.run_(0, 91.5), self.run_(0, 40)), (False, 91.5, 91.5, False))
        self.assertEqual(said(self.run_(0, 100)), (True, 91.5, 100, True))
        self.assertEqual(said(self.run_(0, 100), self.run_(0, 5)), (False, 100.0, 100, False))
        self.assertEqual(club()["gd_best"], 80)

    def test_a_look_at_a_level_doesnt_replace_the_summary(self) -> None:
        self.wrote(self.run_(0, 30))
        self.app._background_take_in()
        self.wrote(self.numbers(5000, 62), {"what": "time", "seconds": 5})
        self.app._background_take_in()
        self.assertEqual(self.app.get_state()["background"]["runs"], 1)
        self.wrote(self.run_(0, 31), self.run_(0, 32))
        self.app._background_take_in()
        self.assertEqual(self.app.get_state()["background"]["runs"], 2)

    def test_the_popup_has_everything_it_noted(self) -> None:
        self.app.run_stats.add("id:14", "Clubstep", 0, 55, at=self.AT - 5000)   # (GD Quiet's own, from before)
        self.wrote(self.numbers(5000, 62), self.run_(0, 30.5), self.run_(41, 90), self.numbers(5004, 71, practice=88), {"what": "time", "seconds": 600},
                   {"level": "Bloodbath", "id": 10565740, **self.run_(0, 3)}, self.open_(-60, 900), self.open_(5000, 5600))
        self.app._background_take_in()
        got = self.app.get_background_details()
        last = got["last"]
        self.assertEqual((got["popup"], last["runs"], last["levels_played"], last["seconds"]), (True, 3, 2, 600))
        self.assertEqual((last["opened"], last["open"]), ([[self.AT - 60, self.AT + 900], [self.AT + 5000, self.AT + 5600]], 960 + 600))
        club, blood = last["levels"]
        self.assertEqual((club["name"], club["id"], club["stars"], club["difficulty_name"]), ("Clubstep", 14, 14, "Easy Demon"))
        self.assertEqual(club["gd"], {"attempts": 5004, "best": 71, "practice": 88})
        self.assertEqual(club["attempts"], [[self.AT + 120, 41.0, 90.0], [self.AT + 60, 0.0, 30.5]])   # the newest first, only its own
        self.assertEqual((blood["attempts"], blood["more"], blood["difficulty_name"]), ([[self.AT + 300, 0.0, 3.0]], 0, ""))
        # Only what there's to say goes with every refresh: the rest is asked for when it's shown.
        state = self.app.get_state()["background"]
        self.assertEqual((state["popup"], "opened" in state, "attempts" in state["levels"][0]), (True, False, False))
        self.assertFalse({"levels", "opened"} & set(self.app.get_background()["last"]))
        # Closed: not by itself again, still there to look at from Settings.
        self.assertIsNone(self.app.seen_background_summary()["background"])
        self.assertEqual(self.app.get_background_details()["last"]["runs"], 3)

    def save(self, coins: dict[str, list]) -> None:
        """Geometry Dash's save file was just read, with these coins."""
        self.app._coins = coins
        self.app._coins_tried = True
        self.app._coins_note()

    def opened_again(self) -> None:
        self.app._coins, self.app._coins_new, self.app._coins_last, self.app._coins_tried = {}, None, None, False

    def test_new_coins_since_last_time(self) -> None:
        self.save({"14": [1, 3, "gold"], "88": [0, 3, "silver"]})
        self.wrote(self.run_(0, 30))
        self.app._background_take_in()
        self.assertEqual(self.app.get_background_details()["last"]["levels"][0]["new_coins"], 0, "the first time: nothing to compare with")
        self.opened_again()
        self.save({"14": [3, 3, "gold"], "88": [1, 3, "silver"], "99": [1, 1, "bronze"]})
        self.wrote({"level": "The Tower", "id": 88, "what": "time", "seconds": 1500}, self.run_(0, 100))
        self.app._background_take_in()
        got = lambda: {lv["name"]: (lv["coins"], lv["new_coins"]) for lv in self.app.get_background_details()["last"]["levels"]}
        self.assertEqual(got(), {"Clubstep": ([3, 3, "gold"], 2), "The Tower": ([1, 3, "silver"], 1)})
        self.assertEqual(self.app.get_state()["background"]["coins"], 3)
        self.assertNotIn("coin", json.dumps(self.app.cfg["background_last"]) + json.dumps(self.app.cfg["level_profiles"]))   # (kept in a file of their own)
        # Read again while GD Quiet is open, and opened again without having played: still about last time.
        self.save({"14": [3, 3, "gold"], "88": [2, 3, "silver"]})
        self.assertEqual(got()["The Tower"], ([2, 3, "silver"], 1))
        self.opened_again()
        self.save({"14": [3, 3, "gold"], "88": [2, 3, "silver"]})
        self.assertEqual(got()["Clubstep"], ([3, 3, "gold"], 2))
        # And played again without new ones.
        self.wrote(self.run_(0, 44))
        self.app._background_take_in()
        self.assertEqual(got(), {"Clubstep": ([3, 3, "gold"], 0)})

    def test_which_coins_you_have_is_only_kept_while_its_wanted(self) -> None:
        from app_savefile import COINS_FILE
        from config import app_data_dir

        kept = app_data_dir() / COINS_FILE
        self.save({"14": [1, 3, "gold"]})
        self.assertEqual(json.loads(kept.read_text(encoding="utf-8")), {"have": {"14": 1}})
        self.app.set_setting("background_coins", False)
        self.assertFalse(kept.exists())
        self.app.set_setting("background_coins", True)
        self.assertTrue(kept.exists())
        kept.write_text('{"have": {"14": "x", "15": -3}, "last": 7}', encoding="utf-8")   # (damaged)
        self.app._coins_last = self.app._coins_new = None
        self.assertEqual(self.app._new_coins({"from": 1, "to": 2}), {})
        self.app._coins_note()
        with patch.object(self.app, "_background_stop"):
            self.app.turn_off_background()
        self.assertFalse(kept.exists())
        self.app._coins_note()
        self.assertFalse(kept.exists())

    def test_attempts_by_the_games_own_count_when_they_arent_noted(self) -> None:
        self.wrote(self.numbers(5000, 62), self.numbers(5012, 62))
        self.app._background_take_in()
        last = self.app.get_background_details()["last"]
        self.assertEqual((last["runs"], last["levels_played"], last["levels"][0]["attempts"]), (12, 1, []))

    def test_a_lot_of_levels_and_attempts(self) -> None:
        import app_background as A

        self.wrote(*({"level": f"Level {n}", "id": 100 + n, **self.run_(0, 10 + n % 80)} for n in range(A.KEPT_LEVELS + 3)))
        self.app._background_take_in()
        last = self.app.get_background_details()["last"]
        self.assertEqual((last["levels_played"], len(last["levels"])), (A.KEPT_LEVELS + 3, A.KEPT_LEVELS))
        self.assertEqual(len(self.app.get_state()["background"]["levels"]), A.SHOWN_LEVELS)
        with patch.object(A, "POPUP_ATTEMPTS", 4):
            self.wrote(*(self.run_(0, 20 + n) for n in range(6)))
            self.app._background_take_in()
            club = self.app.get_background_details()["last"]["levels"][0]
        self.assertEqual(([r[2] for r in club["attempts"]], club["more"], club["runs"]), ([25.0, 24.0, 23.0, 22.0], 2, 6))

    def test_a_level_without_a_percent_is_shown_too(self) -> None:
        self.wrote({"level": "The Tower", "id": 88, "what": "time", "seconds": 1500}, {"level": "Looked at", "id": 89, "what": "time", "seconds": 20})
        self.app._background_take_in()
        self.assertEqual((self.app.get_state()["background"]["runs"], self.app.get_state()["background"]["levels_played"]), (0, 1))
        (tower,) = self.app.get_background_details()["last"]["levels"]
        self.assertEqual((tower["name"], tower["runs"], tower["seconds"], tower["attempts"], tower["best"]), ("The Tower", 0, 1500, [], 0))

    def test_the_popup_can_be_turned_off(self) -> None:
        self.assertEqual(self.app.get_background_details(), {"last": None, "popup": True})   # (nothing noted yet)
        self.assertIsNone(self.app.get_background()["last"])
        self.app.set_setting("background_popup", False)
        self.wrote(self.run_(0, 30))
        self.app._background_take_in()
        self.assertEqual(self.app.get_state()["background"]["popup"], False)   # (the Overview's card has it instead)
        self.assertEqual((self.app.get_background_details()["popup"], self.app.get_background_details()["last"]["runs"]), (False, 1))

    @unittest.skipUnless(shutil.which("node") and (PAGE_TESTS / "node_modules" / "jsdom").is_dir(), "needs Node and jsdom (npm ci --prefix tests/page)")
    def test_the_popup_on_the_page(self) -> None:
        self.wrote(self.numbers(5000, 62), self.run_(0, 30.5), self.run_(41, 90), self.run_(0, 100), self.numbers(5004, 100), {"what": "time", "seconds": 600},
                   {"level": "<i>Bloodbath</i>", "id": 10565740, **self.run_(0, 3)}, {"level": "The Tower", "id": 88, "what": "time", "seconds": 1500}, self.open_(-60, 900))
        self.app._coins, self.app._coins_new = {"14": [3, 3, "gold"], "88": [1, 3, "silver"]}, {"14": 2, "88": 1}
        self.app._background_take_in()
        self.app.cfg.update(first_guide_done=True, features_picked=True)   # (their windows come first)
        with patch.object(B, "running", lambda: True):
            data = {"state": self.app.get_state(True, True), "details": self.app.get_background_details(), "view": {**self.app.get_background(), "installed": True, "on": True}}
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "data.json").write_text(json.dumps(data, default=str), encoding="utf-8")
            out = subprocess.run(["node", str(PAGE_TESTS / "away.mjs"), str(ROOT / "app" / "ui" / "index.html"), str(Path(folder) / "data.json")],
                                 cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        saw = result["saw"]
        self.assertEqual((saw["waits"], saw["opens"]), ([True, 0], [False, 1]), "never over another of GD Quiet's windows")
        self.assertEqual(saw["stats"], ["Attempts: 4", "Levels: 3", "Time in levels: 35 min", "Geometry Dash open: 16 min", "New coins: 3"])
        self.assertEqual(saw["coins"], ["2 new coins", "", "1 new coin"])
        self.assertEqual(saw["levels"], [["DETAILS", "Clubstep", "3 attempts", "10 min", "Beaten!"], ["DETAILS", "<i>Bloodbath</i>", "1 attempt", "", "Best: 3%"],
                                         ["DETAILS", "The Tower", "", "25 min", ""]])
        self.assertEqual(saw["pictures"], 0, "a level's name never becomes a part of the page")
        self.assertEqual(saw["faces"], ["lvl-face face-bg f-easy_demon", "", ""], "there once the faces come in, also after this window is up")
        self.assertEqual(saw["first"], [True, "In Geometry Dash: 5,004 attempts · Best: 100% · Practice best: 100% · 3 of 3 coins", ["100%", "41% – 90%", "30.5%"], [True, False, False]])
        self.assertEqual(saw["second"], [0, ["3%"]], "a level's attempts are drawn once it's opened")
        self.assertEqual((saw["times_open"], saw["again"]), (1, True))
        self.assertEqual(saw["still_one"], 1, "not opened again by the next refresh")
        self.assertEqual(saw["closed"], [True, 1, True], "Got it: closed, and it isn't there next time")
        self.assertEqual(saw["from_settings"], [False, 2])
        self.assertEqual(saw["turned_off"], [["background_popup", False]])
        # Its own tab under Settings: there while it's on, a switch for each thing, without a 3D model where there's no WebGL.
        self.assertEqual(saw["tab"], {"there": True, "model": False, "memory": [False, True], "none": [True, False], "coins_off": False,
                                      "pressed": [["background_time", False]], "after": [True, "settings"], "paused": saw["tab"]["paused"]})
        (on, said, same), (off, waits, other), asked_for = saw["tab"]["paused"]
        self.assertEqual((same, other), (True, False), "next to its buttons too")
        self.assertEqual((on, off, asked_for), (["Resume"], ["1 hour", "Until tomorrow"], ["hour", ""]))
        self.assertRegex(said, r"^Paused until \d+:\d\d.*\.$")
        self.assertEqual(waits, "On: it's waiting for you to close GD Quiet.")
        self.assertEqual(saw["escape"], [True, 2])
        self.assertEqual(saw["card_instead"], [True, False, 2], "turned off: the Overview's card, no popup")

    def test_closing_for_an_update_closes_it_and_keeps_it_closed(self) -> None:
        with patch.object(B, "running", return_value=True), patch.object(B, "ask_to_close", return_value=True) as close, \
                patch.object(self.app, "_background_exe", return_value=Path("x.exe")), patch("app_background.subprocess.Popen") as start, \
                patch.object(self.app, "_background_startup_entry") as entry:
            self.app._background_updating = True
            self.app._background_at_close()
            self.app._background_ensure()
        close.assert_called_once_with()
        start.assert_not_called()
        entry.assert_not_called()   # (still starts with Windows)

    def test_never_added_twice_when_a_file_is_held_open(self) -> None:
        self.wrote(self.run_(0, 30))
        B.take()                          # (GD Quiet closed before it was done with this one)
        self.wrote(self.run_(0, 40))
        real, tries = Path.unlink, []

        def held(path, *a, **k):          # an antivirus has it open: it can be read, not deleted
            tries.append(path.name)
            raise PermissionError("in use")

        with patch.object(Path, "unlink", held), patch.object(B.time, "sleep"):
            self.assertEqual([e["to"] for e in entries()], [30.0, 40.0])
            self.assertEqual([e["to"] for e in entries()], [30.0, 40.0])
            self.assertEqual(self.app._background_take_in()["runs"], 2)
            self.assertIsNone(self.app._background_take_in())   # emptied, as it couldn't be deleted
        self.assertTrue(tries and Path.unlink is real)
        self.assertEqual(self.app.cfg["level_profiles"]["id:14"]["attempts"], 102)

    def test_added_once_when_its_turned_off_while_gd_quiet_opens(self) -> None:
        self.wrote(*[self.run_(0, 30)] * 20)
        real = B.take

        def slow(*a):
            got = real(*a)
            time.sleep(0.2)
            return got

        with patch.object(B, "take", slow):
            threads = [threading.Thread(target=self.app._background_take_in) for _ in range(2)]
            [t.start() for t in threads]
            [t.join(10) for t in threads]
        self.assertEqual(self.app.cfg["level_profiles"]["id:14"]["attempts"], 120)

    def test_turning_it_off_always_turns_it_off(self) -> None:
        self.wrote(self.run_(0, 30))
        stopped = []
        with patch.object(self.app, "_background_add", side_effect=PermissionError("in use")), \
                patch.object(self.app, "_background_stop", side_effect=lambda: stopped.append(self.app._background_on())):
            self.app.turn_off_background()
        self.assertEqual((stopped, self.app._background_on()), ([False], False))
        self.assertTrue(B.something_waiting())    # kept, and added next time although it's off now
        with patch.object(self.app, "_background_stop"):
            self.app._background_begin()
            for _ in range(100):
                if not B.something_waiting():
                    break
                time.sleep(0.05)
        self.assertFalse(B.something_waiting())
        self.assertEqual(self.app.cfg["level_profiles"]["id:14"]["attempts"], 101)

    def test_attempts_after_gd_quiet_was_opened_in_between(self) -> None:
        clock = Clock()
        rec = B.Recorder(clock=clock, wall=lambda: self.AT + clock.t)
        for attempts in (500, 512):   # (the game's count: attempts cut short are only in there)
            rec.level(LevelInfo("Clubstep", 14, attempts=500, best=62))
            clock.t += 20
            rec.level(LevelInfo("Clubstep", 14, attempts=attempts, best=62))
            rec.leave()
            before = self.app.cfg["level_profiles"]["id:14"]["attempts"]
            self.app._background_take_in()
            self.assertEqual(self.app.cfg["level_profiles"]["id:14"]["attempts"] - before, attempts - 500)

    def test_a_daily_goal_met_that_day_keeps_the_days_in_a_row(self) -> None:
        import goals

        day = lambda n: time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400 * n))   # noqa: E731
        goal = {"id": "a", "kind": "runs", "level": "", "target": 3, "created": int(time.time()) - 86400 * 3, "met_days": [day(2)]}
        self.app.cfg["goals"] = [goal, {**goal, "id": "b", "target": 50}]
        for days_ago in (1, 9):   # yesterday, and a day from before the goal was set
            for _ in range(3):
                B.write_line({"at": int(time.time()) - 86400 * days_ago, "level": "Clubstep", "id": 14, **self.run_(0, 30)})
        self.app._background_take_in()
        got = {g["id"]: g["met_days"] for g in self.app.cfg["goals"]}
        self.assertEqual(got, {"a": [day(2), day(1)], "b": [day(2)]})
        self.assertEqual(goals.progress(self.app.cfg["goals"][0], self.app._goal_sources())["days_in_a_row"], 2)

    def test_numbers_only_go_up_and_the_games_only_where_gd_quiet_keeps_them(self) -> None:
        self.wrote(self.numbers(4000, 40), self.run_(0, 20))   # (an older save of the game: lower)
        self.app._background_take_in()
        club = self.app.cfg["level_profiles"]["id:14"]
        self.assertEqual((club["gd_attempts"], club["gd_best"], club["best_percent"], club["attempts"]), (5000, 62, 61.5, 101))
        self.app.cfg["memory_reading_accepted"] = False        # GD Quiet reads the screen: its own count, as always
        self.app.cfg["level_profiles"] = {"id:14": {"name": "Clubstep", "level_id": "14"}}
        self.wrote(self.numbers(9000, 90), self.run_(0, 77), self.numbers(9007, 90))
        self.app._background_take_in()
        club = self.app.cfg["level_profiles"]["id:14"]
        self.assertEqual((club.get("gd_best"), club["best_percent"], club["attempts"], club["difficulty"]), (None, 77, 7, "easy_demon"))

    def test_a_level_beaten_and_levels_that_arent_added(self) -> None:
        self.app.cfg["level_auto_add"] = False
        self.wrote(self.run_(0, 100), {"level": "Not saved", "id": 99, **self.run_(0, 50)})
        got = self.app._background_take_in()
        self.assertEqual([(r["name"], r["beaten"]) for r in got["levels"]], [("Clubstep", True), ("Not saved", False)])
        self.assertEqual(list(self.app.cfg["level_profiles"]), ["id:14"])
        self.assertEqual(self.app.run_stats.completions("id:14"), 1)
        self.assertEqual(self.app.deaths.summary("id:14"), None)

    def test_only_agreeing_to_the_terms_turns_it_on(self) -> None:
        app = self.app
        api = self.web_ui.WebApi(app) if hasattr(self.web_ui, "WebApi") else __import__("web_api").WebApi(app)
        app.turn_off_background()
        self.assertEqual((app.cfg["background_on"], app.cfg["background_terms"]), (False, 0))
        for key in ("background_on", "background_terms", "background_agreed_at", "background_autostart"):
            before = app.cfg[key]
            api.set_setting(key, 1 if key != "background_on" else True)
            self.assertEqual(app.cfg[key], before, key)
        started = []
        exe = Path("C:/x/GDQuietWatcher.exe")
        with patch.object(app, "_background_exe", return_value=exe), patch.object(app, "_background_ensure", lambda: started.append(app._background_on())):
            for wrong in (None, 0, B.TERMS_VERSION + 1, True, "1"):
                api.accept_background(wrong)
                self.assertFalse(app._background_on(), wrong)
            self.assertEqual(started, [])
            api.accept_background(B.TERMS_VERSION)
            self.assertEqual(started, [True])
        with patch.object(app, "_background_exe", return_value=None):   # GD Quiet run from its code
            app.turn_off_background()
            api.accept_background(B.TERMS_VERSION)
            self.assertFalse(app._background_on())
            self.assertIn("installed GD Quiet", app._footer_message)

    def test_pausing_it(self) -> None:
        import web_api
        api, now = web_api.WebApi(self.app), time.time()
        api.set_setting("background_paused_until", now + 60)
        self.assertEqual(self.app.cfg["background_paused_until"], 0, "only by its own buttons")
        api.pause_background("hour")
        self.assertAlmostEqual(self.app.get_background()["paused_until"], now + 3600, delta=30)
        with patch.object(self.app, "_save_cfg") as saved:
            api.pause_background("tomorrow")
        saved.assert_called_once_with()   # (the Watcher reads it from the settings)
        until = self.app.get_background()["paused_until"]
        self.assertEqual((time.localtime(until)[3:5], time.localtime(until).tm_yday != time.localtime(now).tm_yday), ((6, 0), True))
        self.assertLess(until, now + B.LONGEST_PAUSE_S)
        api.pause_background("")
        self.assertEqual(self.app.get_background()["paused_until"], 0)
        api.pause_background("hour")
        self.app.turn_off_background()
        api.pause_background("hour")
        self.assertEqual(self.app.cfg["background_paused_until"], 0, "nothing to pause while it's off")

    def test_new_terms_stop_it_until_theyre_agreed_to(self) -> None:
        self.assertTrue(self.app._background_on())
        with patch.object(B, "TERMS_VERSION", B.TERMS_VERSION + 1):
            self.assertFalse(self.app._background_on())
            view = self.app.get_background()
            self.assertEqual((view["on"], view["terms_changed"]), (False, True))

    def test_its_entry_in_windows_startup_list(self) -> None:
        import autostart

        entries: dict[str, str] = {}
        exe = Path("C:/x/GDQuietWatcher.exe")

        def put(on, path, name=autostart.VALUE_NAME):
            entries.pop(name, None)
            if on:
                entries[name] = autostart.command_for(path, name)
            return True

        with patch.object(autostart, "set_autostart", put), patch.object(autostart, "current_command", lambda name=autostart.VALUE_NAME: entries.get(name)), \
                patch.object(self.app, "_background_exe", return_value=exe), patch.object(B, "running", return_value=False):
            self.app._background_startup_entry(exe)
            self.assertEqual(entries, {"GD Quiet Watcher": f'"{exe}"'})
            self.app.set_background_autostart(False)
            self.assertEqual(entries, {})
            self.app.set_background_autostart(True)
            self.assertIn("GD Quiet Watcher", entries)
            self.app.turn_off_background()
            self.assertEqual(entries, {})
            # Reset all settings, and new terms after an update: not in the list any more either.
            self.app.cfg.update(YES)
            self.app._background_startup_entry(exe)
            self.app.reset_defaults()
            self.assertEqual((entries, self.app._background_on()), ({}, False))
            self.app.cfg.update(YES)
            self.app._background_startup_entry(exe)
            with patch.object(B, "TERMS_VERSION", B.TERMS_VERSION + 1):
                self.app._background_begin()
                for _ in range(100):
                    if not entries:
                        break
                    time.sleep(0.05)
            self.assertEqual(entries, {})

    def test_started_again_when_its_another_version(self) -> None:
        calls: list = []
        exe = Path("C:/x/GDQuietWatcher.exe")
        with patch.object(self.app, "_background_exe", return_value=exe), patch.object(self.app, "_background_startup_entry"), \
                patch("app_background.subprocess.Popen", side_effect=lambda args, **k: calls.append((args, k["cwd"]))), \
                patch.object(B, "running", return_value=True), patch.object(B, "ask_to_close", side_effect=lambda: calls.append("close")), \
                patch.object(B, "read_status", return_value={"version": self.web_ui.APP_VERSION}):
            self.app._background_ensure()
            self.assertEqual(calls, [])                       # running, and this version: left alone
            with patch.object(B, "read_status", return_value={"version": "8.0.0"}):
                self.app._background_ensure()
        self.assertEqual(calls, ["close", ([str(exe)], str(B.data_folder()))])   # (not in the app's folder: an update replaces that)

    def test_never_carried_to_another_pc(self) -> None:
        import backup

        keys = {k for k in config.DEFAULT_CONFIG if k.startswith("background_")}
        self.assertEqual(keys, {"background_on", "background_paused_until", "background_terms", "background_agreed_at", "background_autostart", "background_popup", "background_last", "background_added",
                                "background_coins", "background_messages", "background_messages_key_enc", *B.KEEPS.values()})
        self.assertLessEqual(keys, set(backup.THIS_PC_KEYS))
        self.assertFalse(set(backup.cloud_settings({k: 1 for k in keys})))
        self.assertFalse(B.allowed(dict(config.DEFAULT_CONFIG)))   # off for everyone until they say yes


class NothingElseInItTests(unittest.TestCase):
    """The terms say what it never does. Kept true here: nothing it's made of can."""

    NEVER = {"socket", "_socket", "ssl", "http", "urllib.request", "requests", "asyncio", "webview", "clr", "tkinter", "PIL", "mss",
             "pycaw", "comtypes", "winrt", "winsound", "psutil", "subprocess", "window_audio", "mute_controller", "discord_hotkey", "discord_rpc",
             "media_control", "app_rules", "rules", "obs_clips", "web_ui", "updater", "online_api", "auth", "level_sync"}

    def test_its_files_import_nothing_that_mutes_plays_or_goes_online(self) -> None:
        seen, todo = set(), ["gdquiet_background"]
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            for node in ast.walk(ast.parse((ROOT / "app" / f"{name}.py").read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                for other in names:
                    if (ROOT / "app" / f"{other}.py").is_file():
                        todo.append(other)
                    elif not (name == "memory_reader" and other == "psutil"):   # (an empty stand-in there: gdquiet_background.py)
                        self.assertNotIn(other, self.NEVER, f"{name}.py imports {other}")
        self.assertEqual(seen, {"gdquiet_background", "background", "beta_overlay", "memory_reader", "play_time", "run_tracker", "friend_watch", "live_line", "popup"})

    def test_what_goes_online_is_only_loaded_with_its_switch_on(self) -> None:
        """friend_watch.py (with its line to the server and the window it shows) is asked for in one place: once there's a key for it."""
        for name in ("gdquiet_background", "background", "beta_overlay", "memory_reader", "play_time", "run_tracker"):
            tree = ast.parse((ROOT / "app" / f"{name}.py").read_text(encoding="utf-8"))
            for node in tree.body:
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                self.assertFalse({"friend_watch", "live_line", "popup"} & set(names), name)
            self.assertNotIn("winhttp", (ROOT / "app" / f"{name}.py").read_text(encoding="utf-8").lower())
        self.assertEqual((ROOT / "app" / "background.py").read_text(encoding="utf-8").count("friend_watch import"), 1)

    def test_the_real_thing_loads_without_them(self) -> None:
        code = ("import sys; sys.path.insert(0, sys.argv.pop(1)); import gdquiet_background as g; print(g.main()); "
                "print(sorted(set(sys.modules) & {'socket', '_socket', 'ssl', 'http', 'urllib.request', 'asyncio', 'tkinter', 'subprocess', 'web_ui', 'friend_watch', 'popup'}))")
        out = subprocess.run([sys.executable, "-c", code, str(ROOT / "app"), "--check"], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.split("\n")[:2], ["0", "[]"], out.stderr)

    def test_it_finds_a_program_by_name(self) -> None:
        self.assertIsNotNone(B.find_process(Path(sys.executable).name.upper()))
        self.assertIsNone(B.find_process("nothing-is-called-this.exe"))


if __name__ == "__main__":
    unittest.main()
