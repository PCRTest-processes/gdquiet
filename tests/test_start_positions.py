"""Start positions (the Start positions tab, beta): reading them from the level's
objects in game memory, their %, how you do from each one, rules, and the tab."""

from __future__ import annotations

import base64
import gzip
import json
import struct
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from typing import Any
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402
import memory_reader as mr  # noqa: E402
import screen_reader as sr  # noqa: E402
import start_positions as SP  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402
from test_rules import reading, settle  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "app" / "ui"
HTML = (UI / "index.html").read_text(encoding="utf-8")
JS = (UI / "app-startpos.js").read_text(encoding="utf-8")

HEADER = "kS38,1_0_2_0_3_0_11_255|1_40_2_125_3_255,kA2,0,kA4,0"


def level_text(objects: list[str]) -> str:
    return HEADER + ";" + ";".join(objects) + ";"


def startpos(x: float, gamemode: int = 0, speed: int = 0, mini: int = 0, dual: int = 0) -> str:
    # As Geometry Dash saves one (keys after the position are its own settings).
    return (f"1,31,2,{x:g},3,105,155,1,36,1,kA2,{gamemode},kA3,{mini},kA8,{dual},kA4,{speed},"
            "kA9,1,kA10,0,kA22,0,kA27,1,kA28,0,kA29,0,kA31,1,kA11,0")


def packed(text: str, how: str = "gzip") -> bytes:
    data = gzip.compress(text.encode()) if how == "gzip" else zlib.compress(text.encode())
    return base64.urlsafe_b64encode(data)


# A level whose furthest object is at x 35295 (its length is 35295 + 340 = 35635).
DEADLOCK = level_text([
    "1,1,2,15,3,15", startpos(28305), "1,8,2,20000,3,15", startpos(4455, gamemode=4, speed=3, mini=1),
    "1,447,2,35295,3,45", startpos(31035, gamemode=1, dual=1), "1,1,2,1000,3,15,57,2",
])


class ParseTests(unittest.TestCase):
    def test_unpacks_gzip_zlib_and_unpacked_levels(self) -> None:
        self.assertEqual(SP.decode_level_data(packed(DEADLOCK)), DEADLOCK)
        self.assertEqual(SP.decode_level_data(packed(DEADLOCK, "zlib")), DEADLOCK)
        self.assertEqual(SP.decode_level_data(DEADLOCK.encode()), DEADLOCK)
        self.assertEqual(SP.decode_level_data(packed(DEADLOCK) + b"\x00junk"), DEADLOCK)   # (C string)
        for junk in (b"", b"hello", b"H4sIAAAAnotreally", b"kA" + b"x" * 30):
            with self.subTest(junk=junk):
                self.assertIsNone(SP.decode_level_data(junk))

    def test_start_positions_and_their_percent(self) -> None:
        info = SP.parse_level(DEADLOCK)
        self.assertEqual(info.length, 35635.0)
        self.assertEqual(info.objects, 7)
        self.assertEqual(info.count, 3)
        # Sorted along the level; 28305 / 35635 = 79.43%, which is what the game shows.
        self.assertEqual([p.percent for p in info.positions], [12.5, 79.43, 87.09])
        first = info.positions[0]
        self.assertEqual((first.gamemode, first.speed, first.mini, first.dual), (4, 3, True, False))
        self.assertEqual(SP.describe(first), "Wave · 3x · Mini")
        self.assertEqual(SP.describe(info.positions[2]), "Ship · 1x · Dual")

    def test_big_levels_are_gone_through_a_bit_at_a_time(self) -> None:
        objects = [f"1,1,2,{i * 30},3,15" for i in range(5000)] + [startpos(60000), startpos(90000)]
        text = level_text(objects)
        pauses = []
        small = SP.parse_level(text, pause=lambda: pauses.append(1), chunk=4096)
        whole = SP.parse_level(text)
        self.assertGreater(len(pauses), 10)
        self.assertEqual(small, whole)
        self.assertEqual(small.count, 2)

    def test_odd_levels_dont_break_it(self) -> None:
        self.assertEqual(SP.parse_level("").count, 0)
        self.assertEqual(SP.parse_level("kS38,1_0").count, 0)                 # header only
        info = SP.parse_level(level_text(["1,1,2,100,3,15", "garbage", startpos(50), "1,31,2,nan,3,5"]))
        self.assertEqual([p.x for p in info.positions], [50.0])               # (one without a real x is skipped)
        info = SP.parse_level(level_text([startpos(100, gamemode=99, speed=-1)]))
        self.assertEqual((info.positions[0].gamemode, info.positions[0].speed), (0, 0))

    def test_runs_are_matched_to_the_start_position_they_began_at(self) -> None:
        percents = [12.5, 42.72, 42.9, 79.43]
        self.assertEqual(SP.which_start(percents, 79.47), 3)    # a frame after the spawn
        self.assertEqual(SP.which_start(percents, 79.2), 3)
        self.assertEqual(SP.which_start(percents, 42.85), 2)    # the nearest of two close ones
        self.assertIsNone(SP.which_start(percents, 0.0))        # from the start
        self.assertIsNone(SP.which_start(percents, 60.0))       # a practice checkpoint somewhere else
        self.assertIsNone(SP.which_start(percents, None))
        # Next one along: not one in the same place; the last one's is the end.
        self.assertEqual(SP.next_target([10.0, 10.2, 30.0], 0), 30.0)
        self.assertEqual(SP.next_target([10.0, 30.0], 1), 100.0)

    def test_stats_from_each_start_position(self) -> None:
        percents = [40.0, 60.0, 80.0]
        runs = [
            [40.03, 65.0, 100], [40.05, 52.0, 200], [40.0, 61.0, 300], [40.02, 45.0, 400],
            [60.05, 70.0, 300], [60.0, 59.9, 50],   # (59.9: died at once)
            [80.03, 100.0, 500], [0.0, 85.0, 500], [33.0, 50.0, 500],
        ]
        rows = SP.start_stats(percents, runs, since=250)
        self.assertEqual([r["tries"] for r in rows], [4, 2, 1])
        self.assertEqual(rows[0]["reached"], 2)
        self.assertEqual(rows[0]["rate"], 0.5)
        self.assertEqual(rows[0]["best"], 65.0)
        self.assertEqual(rows[0]["recent"], [True, False, True, False])
        self.assertEqual((rows[0]["session_tries"], rows[0]["session_reached"]), (2, 1))
        self.assertEqual(rows[0]["last_at"], 400)
        self.assertEqual(rows[2]["to_end"], 1)
        self.assertEqual(rows[2]["rate"], 1.0)
        self.assertEqual(SP.weakest(rows), 0)                      # 1 has too few tries to count
        self.assertIsNone(SP.weakest(SP.start_stats(percents, [])))


class StoreTests(unittest.TestCase):
    def test_kept_per_level_and_loaded_again(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "start_positions.json"
            store = SP.StartPosStore(path)
            info = SP.parse_level(DEADLOCK)
            self.assertTrue(store.put("id:108892325", "Deadlock startpos", info))
            self.assertFalse(store.put("id:108892325", "Deadlock startpos", info))   # nothing new
            again = SP.StartPosStore(path)
            self.assertEqual([p.percent for p in again.positions("id:108892325")], [12.5, 79.43, 87.09])
            self.assertEqual(again.get("id:108892325")["length"], 35635.0)
            self.assertTrue(again.forget("id:108892325"))
            self.assertEqual(SP.StartPosStore(path).keys(), [])

    def test_a_damaged_file_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "start_positions.json"
            path.write_text(json.dumps({"levels": {"a": {"positions": [[1, 2], "x", [5, 500], [1]]}, "b": 3, "": {}}}))
            store = SP.StartPosStore(path)
            self.assertEqual(store.keys(), ["a"])
            self.assertEqual([p.percent for p in store.positions("a")], [2.0])
            path.write_text("{not json")
            self.assertEqual(SP.StartPosStore(path).keys(), [])


def gd_string(text_or_ptr: Any, size: int, cap: int) -> bytes:
    """An MSVC std::string (64-bit): a heap pointer (or inline text), then size and capacity."""
    head = struct.pack("<Q", text_or_ptr).ljust(16, b"\x00") if isinstance(text_or_ptr, int) else text_or_ptr.ljust(16, b"\x00")
    return head + struct.pack("<QQ", size, cap)


class MemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        with patch.object(mr, "_kernel32"):
            self.reader = mr.GameLevelReader()
        self.level, self.desc, self.data = 0x500000, 0x600000, 0x700000
        self.blob = packed(DEADLOCK)
        raw = bytearray(0x800)
        raw[0x100:0x120] = gd_string(b"Deadlock", 8, 15)                         # name (inline)
        raw[0x120:0x140] = gd_string(self.desc, 40, 47)                           # description
        raw[0x140:0x160] = gd_string(self.data, len(self.blob), len(self.blob) + 9)   # the objects
        self.memory = {self.level: raw, self.desc: bytearray(b"VGhpcyBpcyBhIHZlcnkgaGFyZCBsZXZlbCBzbyBn" + bytes(8)),
                       self.data: bytearray(self.blob + bytes(9))}

    def fake_read(self, addr: int, size: int) -> bytes | None:
        for base, buf in self.memory.items():
            if base <= addr < base + len(buf):
                return bytes(buf[addr - base: addr - base + size])
        return None

    def test_finds_the_level_objects_field(self) -> None:
        raw = bytes(self.memory[self.level])
        self.assertEqual(mr.find_level_data(raw, self.fake_read), 0x140)    # not the description
        self.assertIsNone(mr.find_level_data(raw[:0x140], self.fake_read))

    def test_reads_the_whole_level_string(self) -> None:
        self.reader._level_off, self.reader._name_off = 0x10, 0x100
        with patch.object(self.reader, "_play_layer", return_value=0x400000), \
                patch.object(self.reader, "_qword", return_value=self.level), \
                patch.object(self.reader, "_is", return_value=True), \
                patch.object(self.reader, "_read", side_effect=self.fake_read):
            data = self.reader.read_level_data()
            self.assertEqual(data, self.blob)
            self.assertEqual(self.reader._data_off, 0x140)
            self.assertEqual(SP.parse_level(SP.decode_level_data(data)).count, 3)
            # The field moved (a different level object): searched for again.
            raw = self.memory[self.level]
            raw[0x160:0x180], raw[0x140:0x160] = raw[0x140:0x160], bytes(0x20)
            self.assertEqual(self.reader.read_level_data(), self.blob)
            self.assertEqual(self.reader._data_off, 0x160)
        with patch.object(self.reader, "_play_layer", return_value=None):
            self.assertIsNone(self.reader.read_level_data())     # in the menus


class FakeLevelReader:
    process_name = "gd.exe"
    status = "ok"

    def __init__(self, data: bytes | None) -> None:
        self.info: Any = mr.LevelInfo("Deadlock startpos", 108892325)
        self.data = data
        self.data_reads = 0

    def read(self) -> Any:
        return self.info

    def read_level_data(self) -> bytes | None:
        self.data_reads += 1
        return self.data

    def close(self) -> None:
        pass


class WatcherTests(unittest.TestCase):
    CFG = {"memory_reading_accepted": True, "memory_read_level_id": True, "memory_read_level_name": True,
           "startpos_read": True}

    def test_read_once_per_level_on_its_own_thread(self) -> None:
        watcher = sr.ScreenPercentWatcher(get_settings=dict, on_reading=lambda _r: None)
        fake = FakeLevelReader(packed(DEADLOCK))
        watcher._level_memory = fake
        watcher._read_level_from_memory(self.CFG, "gd.exe")
        settle(None, lambda: watcher.start_positions is not None)
        name, level_id, info = watcher.start_positions
        self.assertEqual((name, level_id, info.count), ("Deadlock startpos", 108892325, 3))
        self.assertEqual(watcher.start_positions_status, "ok")
        for _ in range(5):
            watcher._read_level_from_memory(self.CFG, "gd.exe")
        self.assertEqual(fake.data_reads, 1)               # once per level, not every read
        # Back to the menus and in again: read again.
        fake.info, fake.status = None, "menu"
        watcher._read_level_from_memory(self.CFG, "gd.exe")
        self.assertEqual(watcher.start_positions_status, "waiting")
        fake.info, fake.status = mr.LevelInfo("Deadlock startpos", 108892325), "ok"
        watcher._read_level_from_memory(self.CFG, "gd.exe")
        settle(None, lambda: fake.data_reads == 2 and not watcher._sp_busy)
        self.assertEqual(fake.data_reads, 2)

    def test_off_unless_switched_on_and_gives_up_after_a_few_tries(self) -> None:
        watcher = sr.ScreenPercentWatcher(get_settings=dict, on_reading=lambda _r: None)
        fake = FakeLevelReader(None)
        watcher._level_memory = fake
        watcher._read_level_from_memory({**self.CFG, "startpos_read": False}, "gd.exe")
        self.assertEqual((fake.data_reads, watcher.start_positions_status), (0, "off"))
        clock = [100.0]
        with patch.object(sr.time, "monotonic", side_effect=lambda: clock[0]):
            for _ in range(20):
                watcher._read_level_from_memory(self.CFG, "gd.exe")
                clock[0] += 1.0
        self.assertEqual(fake.data_reads, watcher.SP_TRIES)   # every 2 s, then it stops
        self.assertEqual(watcher.start_positions_status, "not_found")
        self.assertIsNone(watcher.start_positions)


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_label_enabled=True, memory_reading_accepted=True,
                   memory_read_level_id=True, startpos_read=True, level_profiles={
                       "id:108892325": {"name": "Deadlock startpos", "level_id": "108892325", "enabled": False}})
        _web_ui, self.app, self.done = make_app(cfg)
        self.app._active_level_key, self.app._active_level_name = "id:108892325", "Deadlock startpos (108892325)"
        self.app.watcher.start_positions = ("Deadlock startpos", 108892325, SP.parse_level(DEADLOCK))
        self.app.watcher.start_positions_status = "ok"
        for key in [k for k in self.app.startpos_store.keys()]:
            self.app.startpos_store.forget(key)
        for level in self.app.run_stats.levels():
            self.app.run_stats.reset(level["key"])

    def tearDown(self) -> None:
        self.done()

    def play(self, values: list[float]) -> None:
        for p in values:
            self.app._on_screen_reading(reading(p))

    def test_the_tab_shows_each_start_position_with_your_runs(self) -> None:
        self.app.run_stats.add("id:108892325", "Deadlock startpos (108892325)", 79.47, 90.0)
        self.app.run_stats.add("id:108892325", "Deadlock startpos (108892325)", 79.49, 81.0)
        self.app.run_stats.add("id:108892325", "Deadlock startpos (108892325)", 87.12, 100.0, completed=True)
        out = self.app.get_start_positions()
        self.assertEqual(out["level"], "id:108892325")
        self.assertEqual(out["name"], "Deadlock startpos")
        self.assertEqual(out["needs"], [])
        self.assertEqual([p["percent"] for p in out["positions"]], [12.5, 79.43, 87.09])
        second = out["positions"][1]
        self.assertEqual((second["number"], second["tries"], second["reached"], second["best"]), (2, 2, 1, 90.0))
        self.assertEqual(out["positions"][0]["gamemode"], "Wave")
        self.assertTrue(out["positions"][0]["mini"])
        self.assertEqual(out["positions"][2]["to_end"], 1)
        self.assertEqual(out["played"], 2)
        self.assertEqual(out["levels"][0]["count"], 3)
        json.dumps(out)   # (goes to the page as JSON)

    def test_what_is_missing_is_listed_in_order(self) -> None:
        with self.app.cfg_lock:
            self.app.cfg.update(memory_reading_accepted=False, startpos_read=False)
        self.assertEqual(self.app.get_start_positions()["needs"], ["memory", "switch"])
        with self.app.cfg_lock:
            self.app.cfg.update(memory_reading_accepted=True, memory_read_level_id=False)
        self.assertEqual(self.app.get_start_positions()["needs"], ["memory_level", "switch"])

    def test_forget_a_level(self) -> None:
        self.app.get_start_positions()
        out = self.app.forget_start_positions("id:108892325")
        self.assertEqual(out["levels"], [])
        self.assertEqual(out["positions"], [])

    def test_check_start_positions_off_as_done(self) -> None:
        self.app.get_start_positions()
        out = self.app.set_startpos_done("id:108892325", 1, True)
        self.assertEqual([p["done"] for p in out["positions"]], [False, True, False])
        self.assertEqual(out["done"], 1)
        self.assertEqual(self.app._rule_values()["level.startpos_done"], 1)
        # Kept by where it is in the level: a new read of the same level keeps it checked.
        self.app.watcher.start_positions = ("Deadlock startpos", 108892325, SP.parse_level(DEADLOCK))
        self.assertTrue(self.app.get_start_positions()["positions"][1]["done"])
        self.assertEqual(self.app.cfg["startpos_done"], {"id:108892325": [28305.0]})
        out = self.app.set_startpos_done("id:108892325", 1, False)
        self.assertEqual(out["done"], 0)
        self.assertNotIn("id:108892325", self.app.cfg["startpos_done"])
        # Nonsense from the page changes nothing.
        for index in (-1, 3, "1", True, None):
            self.assertEqual(self.app.set_startpos_done("id:108892325", index, True)["done"], 0)
        self.assertEqual(self.app.set_startpos_done("id:nope", 0, True)["done"], 0)
        # The page can't set it directly.
        self.app.set_setting("startpos_done", {"id:108892325": [1.0]})
        self.assertEqual(self.app.cfg["startpos_done"], {})

    def test_check_off_the_ones_youve_beaten_and_uncheck_all(self) -> None:
        self.app.run_stats.add("id:108892325", "Deadlock startpos (108892325)", 87.12, 100.0, completed=True)
        self.app.run_stats.add("id:108892325", "Deadlock startpos (108892325)", 79.47, 90.0)
        out = self.app.get_start_positions()
        self.assertEqual(out["beaten_not_done"], 1)
        out = self.app.set_startpos_all_done("id:108892325", "beaten")
        self.assertEqual([p["done"] for p in out["positions"]], [False, False, True])
        self.assertEqual(out["beaten_not_done"], 0)
        self.app.set_startpos_done("id:108892325", 0, True)
        out = self.app.set_startpos_all_done("id:108892325", "none")
        self.assertEqual(out["done"], 0)

    def test_a_done_one_isnt_the_weakest(self) -> None:
        for _ in range(4):
            self.app.run_stats.add("id:108892325", "Deadlock startpos (108892325)", 79.47, 80.0)
            self.app.run_stats.add("id:108892325", "Deadlock startpos (108892325)", 12.55, 30.0)
        self.app.run_stats.add("id:108892325", "Deadlock startpos (108892325)", 12.55, 80.0)
        self.assertEqual(self.app.get_start_positions()["weakest"], 1)
        self.assertEqual(self.app.set_startpos_done("id:108892325", 1, True)["weakest"], 0)

    def test_rules_know_the_start_positions(self) -> None:
        values = self.app._rule_values()
        self.assertEqual(values["level.startpos_count"], 3)
        self.assertIsNone(values["run.startpos"])
        out = self.app.save_rule({"name": "passed", "when": {"event": "startpos_passed"},
                                  "do": [{"do": "alert", "text": "past {event.percent}%"}]})
        self.assertNotIn("error", out)
        with patch.object(self.app, "_rule_action", return_value="ok") as act:
            self.play([i * 0.5 for i in range(30)])      # a run from 0 to 14.5%: past the one at 12.5%
            settle(self.app, lambda: act.call_count >= 1)
            self.assertEqual(act.call_count, 1)
            self.assertEqual(self.app._rule_values()["run.startpos"], 0)
            self.assertEqual(self.app._rule_values()["run.next_startpos"], 79.43)
            self.play([14.5])
            time.sleep(0.1)
            self.assertEqual(act.call_count, 1)          # once per start position per attempt

    def test_a_run_from_a_start_position_doesnt_count_the_one_it_started_at(self) -> None:
        self.app.save_rule({"name": "passed", "when": {"event": "startpos_passed"}, "do": [{"do": "sound"}]})
        with patch("app_rules.play_chime") as chime:
            self.play([79.47 + i * 0.5 for i in range(12)])  # from the 2nd one (79.43%) to 84.97%
            self.play([79.47, 79.47])                        # died: back at the start position
            self.play([79.47 + i * 0.5 for i in range(20)])  # again, past the 3rd one (87.09%)
            settle(self.app, lambda: chime.call_count >= 1)
            time.sleep(0.1)
        self.assertEqual(chime.call_count, 1)
        self.assertEqual(self.app._rule_values()["run.startpos"], 2)


class PageTests(unittest.TestCase):
    def test_a_beta_sub_tab_under_levels(self) -> None:
        nav = HTML[HTML.index("<nav>"):HTML.index("</nav>")]
        self.assertIn('data-page="startpos" data-parent="levels" id="nav-startpos" hidden', nav)
        self.assertIn('<span>Startpos <span class="beta-tag">Beta</span></span>', nav)   # (fits the sidebar)
        self.assertIn('<h1>Start positions <span class="beta-tag">Beta</span></h1>', HTML)
        self.assertIn('<script src="app-startpos.js"></script>', HTML)
        self.assertIn("startposBind();", (UI / "app-start.js").read_text(encoding="utf-8"))
        render = (UI / "app-render.js").read_text(encoding="utf-8")
        self.assertIn('if (page === "startpos") startposLoop();', render)
        self.assertIn('$("nav-startpos").hidden = !on;', render)

    def test_the_switch_is_on_the_tab_and_on_game_memory(self) -> None:
        self.assertEqual(HTML.count('data-bool-key="startpos_read"'), 2)
        self.assertFalse(config.DEFAULT_CONFIG["startpos_read"])   # off until turned on

    def test_every_need_and_status_has_its_text(self) -> None:
        for need in ("detection", "memory", "memory_level", "switch"):
            self.assertIn(f"  {need}: [", JS)
        for status in ("waiting", "reading", "not_found"):
            self.assertIn(f"  {status}: ", JS)

    def test_heart_rate_is_no_longer_beta(self) -> None:
        start = HTML.index('<section class="view" id="view-heart">')
        heart = HTML[start:HTML.index("</section>", start)]
        self.assertNotIn("beta", heart.lower())
        nav = HTML[HTML.index("<nav>"):HTML.index("</nav>")]
        self.assertIn("<span>Heart rate</span>", nav)


if __name__ == "__main__":
    unittest.main()
