"""Levels > Platformer: what platformer levels (a timer, no %) do, when the tab is on."""

from __future__ import annotations

import struct
import sys
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import memory_reader  # noqa: E402
import screen_reader  # noqa: E402
import start_positions  # noqa: E402

IDENT = ("Mountain", 98765)


def reading(percent=None, should_mute=False) -> screen_reader.ScreenReading:
    return screen_reader.ScreenReading(percent=percent, raw_text="memory: (not in a level)" if percent is None else f"{percent}%",
                                       should_mute=should_mute, is_playing=percent is not None, status_text="",
                                       preview_image=None)


class LevelDataTests(unittest.TestCase):
    def test_kA22_marks_a_platformer_level(self) -> None:
        self.assertTrue(start_positions.is_platformer("kS38,1_40_2_125|,kA2,0,kA22,1,kA4,1;1,1,2,15,3,15;"))
        self.assertFalse(start_positions.is_platformer("kS38,1_40|,kA2,0,kA22,0;1,1,2,15;"))
        self.assertFalse(start_positions.is_platformer("kS38,1_40|,kA2,0,kA4,1;1,1,2,15;"))       # (older levels: no key)
        self.assertFalse(start_positions.is_platformer("1,22,2,15;kA22,1;"))                       # only the first object counts

    def test_from_packed_level_data_as_in_memory(self) -> None:
        import base64
        import gzip

        packed = base64.urlsafe_b64encode(gzip.compress(b"kS38,1|,kA22,1;1,1,2,15;"))
        self.assertTrue(start_positions.is_platformer(start_positions.decode_level_data(packed)))


class FakeMemory:
    """Just enough of a process: memory at addresses, and the classes' vtables."""

    def __init__(self) -> None:
        self.mem: dict[int, bytes] = {}

    def put(self, addr: int, data: bytes) -> None:
        self.mem[addr] = data

    def read(self, addr: int, size: int) -> bytes | None:
        for base, data in self.mem.items():
            if base <= addr < base + len(data):
                return data[addr - base: addr - base + size]
        return None


class CheckpointTests(unittest.TestCase):
    def reader(self, mem: FakeMemory, play: int) -> memory_reader.GameLevelReader:
        r = memory_reader.GameLevelReader()
        r._vt = {"CheckpointObject": 0x7FF600001000, "PlayLayer": 0x7FF600002000}
        r._read = mem.read
        r._qword = lambda a: struct.unpack("<Q", mem.read(a, 8))[0] if mem.read(a, 8) and len(mem.read(a, 8)) == 8 else None
        r._play_layer = lambda: play
        return r

    def build(self, count: int):
        mem = FakeMemory()
        play, holder, arr, items = 0x10000000, 0x20000000, 0x30000000, 0x40000000
        cps = [0x50000000 + i * 0x100 for i in range(count)]
        for cp in cps:
            mem.put(cp, struct.pack("<Q", 0x7FF600001000) + bytes(0x18))       # a CheckpointObject
        mem.put(items, b"".join(struct.pack("<Q", cp) for cp in cps) + bytes(8))
        mem.put(arr, struct.pack("<IIQ", count, max(count, 4), items))          # ccArray: count, capacity, items
        mem.put(holder, struct.pack("<QQQ", 0x7FF600009000, 0, arr) + bytes(0x28))   # CCArray: vtable, ..., data
        mem.put(play, bytes(0x100) + struct.pack("<Q", holder) + bytes(0x4000))
        return mem, play, arr

    def test_counts_the_runs_checkpoints(self) -> None:
        mem, play, arr = self.build(3)
        r = self.reader(mem, play)
        self.assertEqual(r.read_checkpoints(), 3)
        mem.put(arr, struct.pack("<IIQ", 5, 8, 0x40000000))                     # two more: read straight from where it was
        self.assertEqual(r.read_checkpoints(), 5)
        mem.put(arr, struct.pack("<IIQ", 0, 8, 0x40000000))                     # started over
        self.assertEqual(r.read_checkpoints(), 0)
        mem.put(arr, struct.pack("<IIQ", 99999, 8, 0x40000000))                 # a torn read: not known, not "started over"
        self.assertIsNone(r.read_checkpoints())

    def test_none_yet_reads_zero_and_without_the_class_none(self) -> None:
        mem, play, _arr = self.build(0)
        r = self.reader(mem, play)
        self.assertEqual(r.read_checkpoints(), 0)
        self.assertIsNone(r.read_checkpoints())                                # (between searches: not known)
        self.assertEqual(r._cp_wait, 2.0)                                      # and the next search waits longer
        for _ in range(10):
            r._cp_search_at = 0.0
            r.read_checkpoints()
        self.assertEqual(r._cp_wait, memory_reader.GameLevelReader.CHECKPOINT_SEARCH_MAX_S)
        r._vt = {}
        self.assertIsNone(r.read_checkpoints())


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        self.app.cfg.update({"watch_enabled": True, "mute_at_percent": 50.0, "selected_apps": ["spotify.exe"]})
        self.app.watcher.level_platformer = (IDENT, True)
        self.app.watcher.memory_level_info = SimpleNamespace(name=IDENT[0], level_id=IDENT[1])   # (the level read now)
        self.app.watcher.platformer_checkpoints = None
        self.app.cfg["mute_only_full_runs"] = False
        patcher = patch.object(self.app, "_in_level_now", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_off_until_turned_on(self) -> None:
        self.assertIsNone(self.app._platformer_now())
        self.app._on_screen_reading(reading())
        self.assertFalse(self.app.current_want_mute)
        self.assertEqual(self.api.get_state(False, True)["platformer"]["enabled"], False)

    def test_never(self) -> None:
        self.api.set_setting("platformer_enabled", True)
        now = self.app._platformer_now()
        self.assertEqual((now["mode"], now["mute"]), ("never", False))
        self.app._on_screen_reading(reading())
        self.assertFalse(self.app.current_want_mute)

    def test_after_some_time(self) -> None:
        self.api.set_setting("platformer_enabled", True)
        self.api.set_setting("platformer_mode", "time")
        self.api.set_setting("platformer_seconds", 30)
        clock = [1000.0]
        self.app._plat_run = None   # (the tab's state started a real clock: start with this one)
        with patch("app_platformer.time.monotonic", side_effect=lambda: clock[0]):
            self.app._on_screen_reading(reading())
            self.assertFalse(self.app.current_want_mute)
            clock[0] += 31
            self.app._on_screen_reading(reading())
            self.assertTrue(self.app.current_want_mute)
            self.assertEqual(self.api.get_mute_log()["entries"][0]["why"], "Platformer level: 0:30 in the level")
            self.assertEqual(self.api.get_live()["platformer"], "0:31")              # (the sidebar, instead of "-- %")
            # Left the level: back to normal, and the clock starts again next time.
            self.app.watcher.level_platformer = None
            self.app._on_screen_reading(reading())
            self.assertFalse(self.app.current_want_mute)
            self.app.watcher.level_platformer = (IDENT, True)
            self.app._on_screen_reading(reading())
            self.assertFalse(self.app.current_want_mute)

    def test_after_checkpoints_and_starting_over(self) -> None:
        self.api.set_setting("platformer_enabled", True)
        self.api.set_setting("platformer_mode", "checkpoints")
        self.api.set_setting("platformer_checkpoints", 2)
        self.app.watcher.platformer_checkpoints = 1
        self.app._on_screen_reading(reading())
        self.assertFalse(self.app.current_want_mute)
        self.app.watcher.platformer_checkpoints = 2
        self.app._on_screen_reading(reading())
        self.assertTrue(self.app.current_want_mute)
        self.app.watcher.platformer_checkpoints = 0      # started over
        self.app._on_screen_reading(reading())
        self.assertFalse(self.app.current_want_mute)

    def test_never_in_practice_or_on_a_level_switched_off(self) -> None:
        self.api.set_setting("platformer_enabled", True)
        self.api.set_setting("platformer_mode", "checkpoints")
        self.app.watcher.platformer_checkpoints = 3
        self.app.cfg["mute_only_full_runs"] = True
        with patch.object(self.app, "_run_allows_mute", return_value=False):   # practice / a start position
            self.app._on_screen_reading(reading())
        self.assertFalse(self.app.current_want_mute)
        with patch.object(self.app, "_own_level_pct_only", return_value=True):   # each level's own %: needs switching on
            self.app._active_level_key = "id:98765"
            self.app.cfg["level_profiles"] = {"id:98765": {"name": "Mountain", "level_id": "98765", "enabled": False}}
            self.assertFalse(self.app._platformer_level_ok())
            self.app.cfg["level_profiles"]["id:98765"]["enabled"] = True
            self.assertTrue(self.app._platformer_level_ok())                   # (no % needed)

    def test_an_old_answer_is_never_used_for_another_level(self) -> None:
        self.api.set_setting("platformer_enabled", True)
        self.app.watcher.memory_level_info = None                              # level reading stopped
        self.assertIsNone(self.app._platformer_now())
        self.app.watcher.memory_level_info = SimpleNamespace(name="Bloodbath", level_id=10565740)
        self.assertIsNone(self.app._platformer_now())                          # a different level now
        self.app._on_screen_reading(reading(60.0, True))
        self.assertTrue(self.app.current_want_mute)                            # its % works as usual
        w = SimpleNamespace(level_platformer=(IDENT, True), _pm_ident=IDENT, platformer_checkpoints=2)
        screen_reader.ScreenPercentWatcher._forget_platformer(w)
        self.assertEqual((w.level_platformer, w._pm_ident, w.platformer_checkpoints), (None, None, None))

    def test_a_checkpoint_search_in_progress_isnt_starting_over(self) -> None:
        self.api.set_setting("platformer_enabled", True)
        self.api.set_setting("platformer_mode", "checkpoints")
        self.app.watcher.platformer_checkpoints = 1
        self.app._on_screen_reading(reading())
        self.assertTrue(self.app.current_want_mute)
        self.app.watcher.platformer_checkpoints = None                          # (lost it for a moment)
        self.app._on_screen_reading(reading())
        self.assertTrue(self.app.current_want_mute)

    def test_a_classic_level_works_as_before(self) -> None:
        self.api.set_setting("platformer_enabled", True)
        self.api.set_setting("platformer_mode", "time")
        self.app.watcher.level_platformer = (IDENT, False)
        self.assertIsNone(self.app._platformer_now())
        self.app._on_screen_reading(reading(60.0, True))
        self.assertTrue(self.app.current_want_mute)

    def test_bad_values_are_refused(self) -> None:
        self.api.set_setting("platformer_mode", "explode")
        self.assertEqual(self.app.cfg["platformer_mode"], "never")
        self.api.set_setting("platformer_seconds", 1)
        self.assertEqual(self.app.cfg["platformer_seconds"], 5)

    def test_the_tab_shows_whats_happening(self) -> None:
        self.api.set_setting("platformer_enabled", True)
        state = self.api.get_state(False, True)["platformer"]
        self.assertTrue(state["enabled"])
        self.assertFalse(state["level_reading"])                    # needs level reading from game memory
        self.assertEqual(state["playing"]["elapsed"], "0:00")
        self.app.watcher.level_platformer = (IDENT, False)
        self.assertTrue(self.api.get_state(False, True)["platformer"]["not_platformer"])


if __name__ == "__main__":
    unittest.main()
