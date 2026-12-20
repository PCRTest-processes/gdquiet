from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access)
from _helpers import BASE_CONFIG, make_app, some  # noqa: E402

import config  # noqa: E402
import memory_reader  # noqa: E402
import memory_reader as mr  # noqa: E402
import screen_reader as sr  # noqa: E402


class MemoryReaderTests(unittest.TestCase):
    def test_parses_label_bytes(self) -> None:
        self.assertEqual(mr.parse_label_bytes(b"58.55%\x00junk"), 58.55)
        self.assertEqual(mr.parse_label_bytes(b"7%\x00"), 7.0)
        self.assertEqual(mr.parse_label_bytes(b"100.00%\x00"), 100.0)
        self.assertIsNone(mr.parse_label_bytes(b"58.55"))       # no terminator: not the label
        self.assertIsNone(mr.parse_label_bytes(b"250.00%\x00"))  # impossible %
        self.assertIsNone(mr.parse_label_bytes(b""))

    def test_reads_the_percent_label_from_the_play_layer(self) -> None:
        import struct

        def inline(text: bytes) -> bytes:
            return text.ljust(16, b"\x00") + struct.pack("<QQ", len(text), 15)

        with patch.object(mr, "_kernel32"):
            reader = mr.GameLevelReader()
        play, label = 0x100000, 0x200000
        memory = {play: bytearray(0x4000), label: bytearray(0x800)}
        struct.pack_into("<Q", memory[play], 0x38E0, label)
        memory[label][0x1A8:0x1C8] = inline(b"41.34%")

        def fake_read(addr, size):
            for base, buf in memory.items():
                if base <= addr < base + len(buf):
                    return bytes(buf[addr - base: addr - base + size])
            return None

        with patch.object(reader, "_read", side_effect=fake_read), patch.object(reader, "_play_layer", return_value=play):
            self.assertEqual(reader.read_percent(), 41.34)
            self.assertEqual(reader._label, (0x38E0, 0x1A8))
            self.assertEqual(reader.status, "ok")
            memory[label][0x1A8:0x1C8] = inline(b"87.33%")
            self.assertEqual(reader.read_percent(), 87.33)          # reads the cached spot directly
            memory[label][0x1A8:0x1C8] = inline(b"")
            self.assertIsNone(reader.read_percent())                # label empty while loading
            self.assertEqual(reader.status, "menu")

    def test_only_used_after_the_warning_is_accepted_and_switched_on(self) -> None:
        watcher = sr.ScreenPercentWatcher(get_settings=dict, on_reading=lambda _r: None)
        on = {"memory_reading_accepted": True, "memory_read_percent": True}
        with patch("memory_reader._kernel32"):
            self.assertIsNone(watcher._memory_reader({**on, "memory_reading_accepted": False}, "gd.exe"))
            self.assertIsNone(watcher._memory_reader({**on, "memory_read_percent": False}, "gd.exe"))
            reader = watcher._memory_reader(on, "GD.exe")
            self.assertIsInstance(reader, mr.GameLevelReader)
            self.assertEqual(reader.process_name, "gd.exe")
            self.assertIs(watcher._memory_reader(on, "gd.exe"), reader)
            self.assertIsNone(watcher._memory_reader({**on, "memory_read_percent": False}, "gd.exe"))
            self.assertIsNone(watcher.memory_status)

            # Level reading: off until accepted and level ID or name is switched on.
            lvl = {"memory_reading_accepted": True, "memory_read_level_id": True}
            self.assertIsNone(watcher._level_memory_reader({**lvl, "memory_reading_accepted": False}, "gd.exe"))
            self.assertIsNone(watcher._level_memory_reader({"memory_reading_accepted": True}, "gd.exe"))
            self.assertIsInstance(watcher._level_memory_reader(lvl, "gd.exe"), mr.GameLevelReader)

    def test_level_from_memory_overrules_the_label(self) -> None:
        watcher = sr.ScreenPercentWatcher(get_settings=dict, on_reading=lambda _r: None)
        cfg = {"memory_reading_accepted": True, "memory_read_level_id": True, "memory_read_level_name": True}

        class FakeReader:
            process_name = "gd.exe"
            status = "ok"
            info: object = mr.LevelInfo("Clubstep", 14)

            def read(self):
                return self.info

            def close(self):
                pass

        fake = FakeReader()
        watcher._level_memory = fake
        self.assertEqual(watcher._read_level_from_memory(cfg, "gd.exe"), (True, "Clubstep (14)"))
        self.assertEqual(
            watcher._read_level_from_memory({**cfg, "memory_read_level_name": False}, "gd.exe"), (True, "Level 14 (14)")
        )
        self.assertEqual(
            watcher._read_level_from_memory({**cfg, "memory_read_level_id": False}, "gd.exe"), (True, "Clubstep")
        )
        fake.info, fake.status = None, "menu"
        self.assertEqual(watcher._read_level_from_memory(cfg, "gd.exe"), (True, None))  # in menus: no level
        fake.status = "unavailable"
        self.assertEqual(watcher._read_level_from_memory(cfg, "gd.exe"), (False, None))  # fall back to Eclipse

    def test_leaving_a_level_unmutes_at_once_but_a_blank_percent_mid_level_holds(self) -> None:
        watcher = sr.ScreenPercentWatcher(get_settings=dict, on_reading=lambda _r: None)
        # Muted at 50.53% on a 50% threshold.
        self.assertEqual(watcher._update_mute_state(50.53, 50.0, True, left_level=False), (True, True))
        # Still in the level, % unreadable for a frame: keep muting.
        self.assertEqual(watcher._update_mute_state(None, 50.0, True, left_level=False), (True, True))
        # Memory shows no PlayLayer (back in the menus): unmute now, not 2.5 s later.
        self.assertEqual(watcher._update_mute_state(None, 50.0, True, left_level=True), (False, False))
        self.assertFalse(watcher._debouncer.is_muted)
        # A % still being read wins even if the level flag is stale.
        self.assertEqual(watcher._update_mute_state(60.0, 50.0, True, left_level=True), (True, True))

    def test_reader_knows_when_you_are_in_a_level(self) -> None:
        with patch.object(mr, "_kernel32"):
            reader = mr.GameLevelReader()
        gm, play = 0x300000, 0x400000
        reader._gm_static, reader._play_off = 0x1000, 0x208
        reader._vt = {"GameManager": 0xAAA, "PlayLayer": 0xBBB}
        memory = {0x1000: gm, gm: 0xAAA, gm + 0x208: play, play: 0xBBB}
        with patch.object(reader, "_ensure_process", return_value=True), patch.object(
            reader, "_qword", side_effect=lambda addr: memory.get(addr)
        ):
            self.assertEqual(reader._play_layer(), play)
            self.assertTrue(reader.in_level)
            memory[gm + 0x208] = 0  # left the level: GameManager's PlayLayer is null
            self.assertIsNone(reader._play_layer())
            self.assertIs(reader.in_level, False)
        with patch.object(reader, "_ensure_process", return_value=False):
            reader._play_layer()  # game not readable: unknown, so the normal hold applies
            self.assertIsNone(reader.in_level)

    def test_reads_gd_strings_and_level_fields(self) -> None:
        import struct

        def inline(text: bytes) -> bytes:
            return text.ljust(16, b"\x00") + struct.pack("<QQ", len(text), 15)

        self.assertEqual(mr.parse_gd_string(inline(b"Clubstep")), "Clubstep")
        heap = {0x20000: b"A very long level name here"}
        long_str = struct.pack("<Q", 0x20000).ljust(16, b"\x00") + struct.pack("<QQ", 27, 31)
        self.assertEqual(
            mr.parse_gd_string(long_str, lambda addr, size: heap[addr][:size]), "A very long level name here"
        )
        self.assertIsNone(mr.parse_gd_string(b"\x00" * 16 + struct.pack("<QQ", 40, 15)))  # size > capacity

        # A GJGameLevel: empty strings first, then the ID triple (a - b == id) and the name.
        raw = bytearray(0x200)
        raw[0x28:0x48] = inline(b"")
        raw[0x148:0x154] = struct.pack("<iii", 247, 233, 14)
        raw[0x158:0x178] = inline(b"Clubstep")
        self.assertEqual(mr.find_level_fields(bytes(raw)), 0x158)
        self.assertEqual(mr.level_from_raw(bytes(raw), 0x158), mr.LevelInfo("Clubstep", 14))
        raw[0x150:0x154] = struct.pack("<i", 15)  # tampered ID: not trusted
        self.assertIsNone(mr.level_from_raw(bytes(raw), 0x158))

    def test_finds_vtables_from_rtti(self) -> None:
        import struct

        base = 0x140000000
        image = bytearray(0x400)
        image[0x110:0x110 + 16] = b".?AVPlayLayer@@\x00"              # TypeDescriptor name at +0x10
        col = 0x200
        struct.pack_into("<IIIIII", image, col, 1, 0, 0, 0x100, 0, col)  # CompleteObjectLocator
        struct.pack_into("<Q", image, 0x300, base + col)                # vtable[-1] -> COL
        self.assertEqual(mr.rtti_vtable(bytes(image), base, "PlayLayer"), base + 0x308)
        self.assertIsNone(mr.rtti_vtable(bytes(image), base, "GJGameLevel"))


class DifficultyTests(unittest.TestCase):
    def test_difficulty_from_stars_demon_tier_and_main_levels(self) -> None:
        d = mr.level_difficulty
        self.assertEqual(d(10565740, 10, True, 6, False), "extreme_demon")
        self.assertEqual(d(1, 10, True, 3, False), "easy_demon")
        self.assertEqual(d(1, 10, True, 0, False), "hard_demon")        # GD's default demon face
        self.assertEqual(d(999, 1, False, 0, True), "auto")
        self.assertEqual(d(999, 2, False, 0, False), "easy")
        self.assertEqual(d(999, 3, False, 0, False), "normal")
        self.assertEqual(d(999, 5, False, 0, False), "hard")
        self.assertEqual(d(999, 7, False, 0, False), "harder")
        self.assertEqual(d(999, 9, False, 0, False), "insane")
        self.assertEqual(d(999, 0, False, 0, False), "unrated")
        self.assertEqual(d(4, 4, False, 0, False), "normal")            # Dry Out: main level, not by stars
        self.assertTrue(mr.is_demon_difficulty("insane_demon"))
        self.assertFalse(mr.is_demon_difficulty("insane"))

    def test_finds_the_difficulty_fields_like_in_clubstep(self) -> None:
        import struct

        # Live Clubstep (GD 2.208): ..., demon (338, 337, 1), tier 4, stars (713, 699, 14), auto 0, coins 3
        raw = bytearray(0x600)
        struct.pack_into("<iii", raw, 0x148, 247, 233, 14)
        raw[0x158:0x178] = b"Clubstep".ljust(16, b"\x00") + struct.pack("<QQ", 8, 15)
        struct.pack_into("<iii", raw, 0x36C, 359, 359, 0)       # daily ID 0 just before
        struct.pack_into("<iiii", raw, 0x378, 338, 337, 1, 4)
        struct.pack_into("<iiiii", raw, 0x388, 713, 699, 14, 0, 3)
        self.assertEqual(mr.find_level_meta(bytes(raw), 0x178), 0x378)

        with patch.object(mr, "_kernel32"):
            reader = mr.GameLevelReader()
        reader._name_off = 0x158
        info = reader._with_difficulty(mr.LevelInfo("Clubstep", 14), bytes(raw))
        self.assertEqual(info, mr.LevelInfo("Clubstep", 14, stars=14, difficulty="easy_demon"))
        # Not found: the level is still read, just without a difficulty.
        reader._meta_off = None
        self.assertEqual(reader._with_difficulty(mr.LevelInfo("X", 1), bytes(0x600)), mr.LevelInfo("X", 1))

    def test_difficulty_follows_how_geometry_dash_picks_the_face(self) -> None:
        d = mr.level_difficulty
        # GD's own levels: the face is stored directly; 6 is the plain Demon (Hard Demon) face.
        # GD's own demons share one face in the game, so they use their usual tier.
        self.assertEqual(d(14, 14, True, 4, False, gd_difficulty=6), "easy_demon")       # Clubstep
        self.assertEqual(d(18, 14, True, 0, False, gd_difficulty=6), "easy_demon")       # Theory of Everything 2
        self.assertEqual(d(20, 15, True, 0, False, gd_difficulty=6), "easy_demon")       # Deadlocked
        self.assertEqual(d(20, 15, True, 0, False), "easy_demon")                        # older versions too
        self.assertEqual(d(14, 14, True, 4, False), "easy_demon")
        self.assertEqual(d(21, 12, False, 0, False, gd_difficulty=5), "insane")          # Fingerdash: unchanged
        self.assertEqual(d(4, 4, False, 0, False, gd_difficulty=2), "normal")            # Dry Out
        # Online levels: demons by tier, others by their average rating.
        self.assertEqual(d(10565740, 10, True, 6, False, 0, 10, 50), "extreme_demon")
        self.assertEqual(d(123, 0, False, 0, False, 0, 10, 40), "harder")                # unrated, rated Harder by votes
        self.assertEqual(d(123, 8, False, 0, False, 0, 10, 50), "insane")
        self.assertEqual(d(123, 0, False, 0, False, 0, 10, 0), "unrated")
        self.assertEqual(d(0, 0, False, 0, False, gd_difficulty=0), "unrated")           # editor level
        self.assertEqual(d(123, 1, False, 0, True, 0, 10, 0), "auto")

    def test_reads_geometry_dashs_own_stats_and_face(self) -> None:
        import struct

        # Live Clubstep (GD 2.208), as read on this PC.
        raw = bytearray(0x600)
        struct.pack_into("<iii", raw, 0x148, 247, 233, 14)
        raw[0x158:0x178] = b"Clubstep".ljust(16, b"\x00") + struct.pack("<QQ", 8, 15)
        struct.pack_into("<iii", raw, 0x280, 94, 94, 0)          # user ID
        struct.pack_into("<iii", raw, 0x28C, 415, 415, 0)        # account ID
        struct.pack_into("<ii", raw, 0x298, 6, 13)               # face 6 (Demon), audio track 13
        struct.pack_into("<iii", raw, 0x2AC, 229, 229, 0)        # object count
        for off, (a, b, v) in {0x2F0: (965, 225, 740), 0x2FC: (7495, 660, 6835),
                               0x308: (553, 431, 122), 0x314: (275, 221, 54)}.items():
            struct.pack_into("<iii", raw, off, a, b, v)          # attempts, jumps, clicks, time
        struct.pack_into("<ii", raw, 0x320, 1719772, 1)
        struct.pack_into("<iii", raw, 0x328, 62, 570, 632)       # normal best: value, seed, random
        struct.pack_into("<iii", raw, 0x334, 423, 361, 62)
        struct.pack_into("<iii", raw, 0x340, 147, 85, 62)
        struct.pack_into("<i", raw, 0x34C, 100)                  # practice best
        struct.pack_into("<iii", raw, 0x36C, 359, 359, 0)
        struct.pack_into("<iiii", raw, 0x378, 338, 337, 1, 4)
        struct.pack_into("<iiiii", raw, 0x388, 713, 699, 14, 0, 3)
        self.assertEqual(mr.find_face_field(bytes(raw), 0x178), 0x298)
        self.assertEqual(mr.find_stats_block(bytes(raw), 0x178), 0x328)

        with patch.object(mr, "_kernel32"):
            reader = mr.GameLevelReader()
        reader._name_off = 0x158
        info = reader._with_details(mr.LevelInfo("Clubstep", 14), bytes(raw))
        self.assertEqual(
            info,
            mr.LevelInfo("Clubstep", 14, stars=14, difficulty="easy_demon", attempts=740, best=62, practice_best=100),
        )

    def test_memory_label_carries_stars_and_difficulty(self) -> None:
        label = some(sr.memory_level_label("Bloodbath", 10565740, True, True, 10, "extreme_demon"))
        self.assertEqual(label, "Bloodbath (10565740)")
        self.assertEqual((label.stars, label.difficulty), (10, "extreme_demon"))
        later = some(sr.memory_level_label("Bloodbath", 10565740, True, True, None, None))
        self.assertNotEqual(label.key, later.key)   # found later: posted again


class OlderVersionTests(unittest.TestCase):
    """32-bit Geometry Dash (2.113 and 2.200-2.205) next to the 64-bit 2.206+."""

    @staticmethod
    def inline32(text: bytes, pad: int = 0) -> bytes:
        import struct

        return b"\x00" * pad + text.ljust(16, b"\x00") + struct.pack("<II", len(text), 15)

    def test_finds_vtables_from_32_bit_rtti(self) -> None:
        import struct

        base = 0x400000
        image = bytearray(0x400)
        image[0x108:0x108 + 16] = b".?AVPlayLayer@@\x00"           # TypeDescriptor name at +8
        col = 0x200
        struct.pack_into("<IIIII", image, col, 0, 0, 0, base + 0x100, 0)  # COL with full addresses
        struct.pack_into("<I", image, 0x300, base + col)                 # vtable[-1] -> COL
        self.assertEqual(mr.rtti_vtable(bytes(image), base, "PlayLayer", bits=32), base + 0x304)
        self.assertIsNone(mr.rtti_vtable(bytes(image), base, "PlayLayer", bits=64))

    def test_reads_32_bit_strings_including_old_msvc(self) -> None:
        import struct

        self.assertEqual(mr.parse_gd_string(self.inline32(b"Clubstep"), layout=mr.X86), "Clubstep")
        self.assertEqual(mr.parse_gd_string(self.inline32(b"Clubstep", pad=4), layout=mr.X86_OLD), "Clubstep")
        heap = {0x20000: b"A very long level name here"}
        long_str = struct.pack("<I", 0x20000).ljust(16, b"\x00") + struct.pack("<II", 27, 31)
        self.assertEqual(
            mr.parse_gd_string(long_str, lambda addr, size: heap[addr][:size], mr.X86), "A very long level name here"
        )
        self.assertEqual(mr.X86.string_size, 24)
        self.assertEqual(mr.X86_OLD.string_size, 28)
        self.assertEqual(mr.X64.string_size, 32)

    def test_finds_32_bit_level_fields_with_or_without_padding(self) -> None:
        import struct

        for pad, gap in ((0, 0), (4, 0), (0, 4)):
            layout = mr.X86_OLD if pad else mr.X86
            raw = bytearray(0x200)
            name_off = 0x100
            struct.pack_into("<iii", raw, name_off - 12 - gap, 1000, 986, 14)
            raw[name_off:name_off + layout.string_size] = self.inline32(b"Clubstep", pad)
            found = some(mr.find_level_layout(bytes(raw), layout=layout))
            self.assertEqual(found, (name_off, name_off - 12 - gap), (pad, gap))
            self.assertEqual(
                mr.level_from_raw(bytes(raw), found[0], layout=layout, id_offset=found[1]), mr.LevelInfo("Clubstep", 14)
            )

    def test_reads_the_percent_from_a_32_bit_game(self) -> None:
        import struct

        with patch.object(mr, "_kernel32"):
            reader = mr.GameLevelReader()
        reader.layout, reader._layouts = mr.X86, mr._LAYOUTS[32]
        play, label = 0x100000, 0x200000
        memory = {play: bytearray(0x4000), label: bytearray(0x800)}
        struct.pack_into("<I", memory[play], 0x2A4, label)
        memory[label][0x120:0x138] = self.inline32(b"58%")   # 2.113 shows whole numbers

        def fake_read(addr, size):
            for base, buf in memory.items():
                if base <= addr < base + len(buf):
                    return bytes(buf[addr - base: addr - base + size])
            return None

        with patch.object(reader, "_read", side_effect=fake_read), patch.object(reader, "_play_layer", return_value=play):
            self.assertEqual(reader.read_percent(), 58.0)
            self.assertEqual(reader._label, (0x2A4, 0x120))

    def test_picked_version_must_match_the_running_game(self) -> None:
        with patch.object(mr, "_kernel32") as k32:
            reader = mr.GameLevelReader(version="2.113")
        k32.return_value.OpenProcess.return_value = 1234
        gd = type("P", (), {"info": {"name": "geometrydash.exe"}, "pid": 42})()
        with patch.object(mr.psutil, "process_iter", return_value=[gd]), patch.object(reader, "_process_bits", return_value=64):
            self.assertFalse(reader._ensure_process())
        self.assertEqual(reader.status, "unavailable")
        self.assertIn("64-bit", reader.message)

        with patch.object(mr, "_kernel32") as k32:
            reader = mr.GameLevelReader(version="auto")
        k32.return_value.OpenProcess.return_value = 1234
        with patch.object(mr.psutil, "process_iter", return_value=[gd]), patch.object(reader, "_process_bits", return_value=32):
            self.assertTrue(reader._ensure_process())
        self.assertEqual(reader.bits, 32)
        self.assertIs(reader.layout, mr.X86)
        self.assertEqual(mr.GameLevelReader(version="nonsense").version, "auto")

    def test_local_levels_with_id_0_are_found(self) -> None:
        import struct

        raw = bytearray(0x200)
        struct.pack_into("<iii", raw, 0x148, 5821, 5821, 0)   # ID 0: random part equal to the seed
        raw[0x158:0x178] = b"My level".ljust(16, b"\x00") + struct.pack("<QQ", 8, 15)
        self.assertEqual(mr.find_level_fields(bytes(raw)), 0x158)
        self.assertEqual(mr.level_from_raw(bytes(raw), 0x158), mr.LevelInfo("My level", 0))
        # Zeroed memory before a string isn't mistaken for an ID-0 level.
        struct.pack_into("<iii", raw, 0x148, 0, 0, 0)
        self.assertIsNone(mr.find_level_fields(bytes(raw)))

    def test_menus_do_not_search_for_the_play_layer_every_frame(self) -> None:
        with patch.object(mr, "_kernel32"):
            reader = mr.GameLevelReader()
        gm = 0x300000
        reader._gm_static, reader._vt = 0x1000, {"GameManager": 0xAAA, "PlayLayer": 0xBBB}
        memory = {0x1000: gm, gm: 0xAAA}
        with patch.object(reader, "_ensure_process", return_value=True), patch.object(
            reader, "_qword", side_effect=lambda a: memory.get(a)
        ), patch.object(reader, "_find_pointer", return_value=None) as search:
            for _ in range(20):
                self.assertIsNone(reader._play_layer())
                self.assertIs(reader.in_level, False)
        self.assertEqual(search.call_count, 1)   # once, not 20 times

    def test_memory_labels_keep_exact_names_with_brackets(self) -> None:
        label = some(sr.memory_level_label("Bloodbath (2019)", 0, use_name=True, use_id=True))
        self.assertEqual(label, "Bloodbath (2019)")
        self.assertEqual((label.level_name, label.level_id), ("Bloodbath (2019)", None))
        label = some(sr.memory_level_label("Bloodbath (2019)", 10565740, use_name=True, use_id=True))
        self.assertEqual(label, "Bloodbath (2019) (10565740)")
        self.assertEqual((label.level_name, label.level_id), ("Bloodbath (2019)", "10565740"))

    def test_search_again_rebuilds_both_readers_and_the_report_lists_them(self) -> None:
        watcher = sr.ScreenPercentWatcher(get_settings=dict, on_reading=lambda _r: None)
        on = {"memory_reading_accepted": True, "memory_read_percent": True, "memory_read_level_id": True}
        with patch("memory_reader._kernel32"):
            pct, lvl = watcher._memory_reader(on, "gd.exe"), watcher._level_memory_reader(on, "gd.exe")
            self.assertIs(watcher._memory_reader(on, "gd.exe"), pct)
            watcher.request_memory_rescan()
            self.assertIsNot(watcher._memory_reader(on, "gd.exe"), pct)
            self.assertIsNot(watcher._level_memory_reader(on, "gd.exe"), lvl)
            report = " | ".join(watcher.memory_report())
        self.assertIn("% reader:", report)
        self.assertIn("Level reader:", report)
        self.assertIn("PlayLayer ", report)

    def test_local_levels_are_flagged(self) -> None:
        self.assertTrue(some(sr.memory_level_label("My level", 0, True, True)).local)
        self.assertFalse(some(sr.memory_level_label("Bloodbath", 10565740, True, True)).local)

    def test_watcher_rebuilds_the_reader_when_the_version_changes(self) -> None:
        watcher = sr.ScreenPercentWatcher(get_settings=dict, on_reading=lambda _r: None)
        on = {"memory_reading_accepted": True, "memory_read_percent": True}
        with patch("memory_reader._kernel32"):
            first = watcher._memory_reader(on, "gd.exe")
            self.assertEqual(first.version, "auto")
            self.assertIs(watcher._memory_reader({**on, "memory_gd_version": "bogus"}, "gd.exe"), first)
            second = watcher._memory_reader({**on, "memory_gd_version": "2.113"}, "gd.exe")
            self.assertIsNot(second, first)
            self.assertEqual(second.version, "2.113")


class SharedGameSearchTests(unittest.TestCase):
    def setUp(self) -> None:
        memory_reader.forget_game_pid()
        self.addCleanup(memory_reader.forget_game_pid)

    class Proc:
        def __init__(self, name, pid):
            self.info, self.pid = {"name": name}, pid

    def test_one_search_is_shared_for_a_moment(self) -> None:
        calls = []

        def procs(_attrs):
            calls.append(1)
            return iter([self.Proc("explorer.exe", 1), self.Proc("GeometryDash.exe", 42)])

        with patch.object(memory_reader.psutil, "process_iter", side_effect=procs):
            for _ in range(50):   # the watcher's readers, many times a second
                self.assertEqual(memory_reader.find_game_pid("geometrydash.exe"), 42)
        self.assertEqual(len(calls), 1)

    def test_closed_is_shared_too_and_noticed_when_it_opens(self) -> None:
        running = []
        with patch.object(memory_reader.psutil, "process_iter",
                          side_effect=lambda _a: iter([self.Proc(n, 7) for n in running])), \
                patch.object(memory_reader, "PID_CACHE_S", 0.05):
            self.assertIsNone(memory_reader.find_game_pid("GeometryDash.exe"))
            running.append("GeometryDash.exe")
            self.assertIsNone(memory_reader.find_game_pid("GeometryDash.exe"))   # (within the moment)
            time.sleep(0.25)   # (well past it: Windows' clock ticks every ~16 ms)
            self.assertEqual(memory_reader.find_game_pid("GeometryDash.exe"), 7)

    def test_a_reader_with_the_game_closed_doesnt_search_every_pass(self) -> None:
        calls = []
        with patch.object(memory_reader.psutil, "process_iter", side_effect=lambda _a: calls.append(1) or iter([])):
            reader = memory_reader.GameLevelReader("geometrydash.exe")
            for _ in range(30):
                self.assertFalse(reader._ensure_process())
        self.assertEqual(len(calls), 1)
        self.assertEqual(reader.message, "Geometry Dash isn't running.")


class MemoryStatsTests(unittest.TestCase):
    def test_a_lower_number_from_memory_doesnt_flip_back_and_forth(self) -> None:
        from types import SimpleNamespace

        cfg = dict(BASE_CONFIG)
        cfg["level_profiles"] = {"id:9": {"name": "ToE 2 StartPos", "level_id": "9", "gd_best": 12, "gd_attempts": 1858}}
        _web_ui, app, done = make_app(cfg)
        try:
            app._active_level_key = app._active_memory_key = "id:9"
            app._active_memory_label = "ToE 2 StartPos (9)"
            app.watcher = SimpleNamespace(  # type: ignore[assignment]
                memory_level_label="ToE 2 StartPos (9)",
                memory_level_info=SimpleNamespace(attempts=1859, best=0, practice_best=0),
            )
            with patch.object(app, "_save_cfg") as save:
                for _ in range(3):
                    app._apply_memory_stats()
            p = app.cfg["level_profiles"]["id:9"]
            self.assertEqual((p["gd_best"], p["gd_attempts"]), (12, 1859))   # best kept, attempts up
            self.assertLessEqual(save.call_count, 1)
        finally:
            done()


class GameSearchTests(unittest.TestCase):
    def setUp(self) -> None:
        memory_reader.forget_game_pid()
        self.addCleanup(memory_reader.forget_game_pid)

    def test_7_a_failed_search_isnt_not_running_for_the_rules(self) -> None:
        with patch.object(memory_reader.psutil, "process_iter", side_effect=OSError("access denied")):
            with self.assertRaises(OSError):
                memory_reader.find_game_pid("geometrydash.exe", strict=True)
            self.assertIsNone(memory_reader.find_game_pid("geometrydash.exe"))   # (the readers: just "not yet")

    def test_7_a_failed_search_isnt_remembered(self) -> None:
        class Proc:
            info, pid = {"name": "GeometryDash.exe"}, 9

        calls = iter([OSError("vanished"), [Proc()]])

        def procs(_a):
            nxt = next(calls)
            if isinstance(nxt, Exception):
                raise nxt
            return iter(nxt)

        with patch.object(memory_reader.psutil, "process_iter", side_effect=procs):
            self.assertIsNone(memory_reader.find_game_pid("geometrydash.exe"))
            self.assertEqual(memory_reader.find_game_pid("geometrydash.exe"), 9)

    def test_7_the_rules_keep_what_they_knew(self) -> None:
        from _helpers import make_app

        w, app, done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(done)
        app._rule_edges["game"] = True
        app._rule_edges["game_checked"] = -1e9
        with patch.object(memory_reader, "find_game_pid", side_effect=OSError("access denied")), \
                patch.object(app, "_rules_event") as event:
            app._rules_tick(time.monotonic())
        self.assertTrue(app._rule_edges["game"])
        self.assertNotIn("game_closes", [c.args[0] for c in event.call_args_list])


class MemorySearchTests(unittest.TestCase):
    def tearDown(self) -> None:
        mr.forget_found_layouts()

    def test_failed_searches_back_off(self) -> None:
        delays = [mr.retry_delay(n) for n in range(1, 10)]
        self.assertEqual(delays[:4], [5.0, 10.0, 20.0, 40.0])
        self.assertEqual(delays[-1], mr.RETRY_MAX_S)
        self.assertEqual(delays, sorted(delays))

    def test_a_reader_waits_longer_after_each_failed_search(self) -> None:
        with patch.object(mr, "_kernel32"):
            reader = mr.GameLevelReader()
        with patch.object(reader, "_ensure_process", return_value=True), patch.object(
            reader, "_find_layout", return_value=False
        ) as find:
            reader._play_layer()
            reader._play_layer()               # straight after: no second search
            self.assertEqual(find.call_count, 1)
            reader._failed_at = time.monotonic() - 6.0
            reader._play_layer()               # 5 s passed: searches again
            self.assertEqual(find.call_count, 2)
            reader._failed_at = time.monotonic() - 6.0
            reader._play_layer()               # 2 failures: now waits 10 s
            self.assertEqual(find.call_count, 2)

    def test_readers_of_the_same_game_share_one_search(self) -> None:
        readers = []
        for _ in range(2):
            with patch.object(mr, "_kernel32"):
                reader = mr.GameLevelReader()
            reader._pid = 42
            readers.append(reader)
        gm_static, vt = 0x1400, {"GameManager": 0xAAA, "PlayLayer": 0xBBB, "GJGameLevel": 0xCCC}

        def search(self_: mr.GameLevelReader, _base: int, _size: int) -> bool:
            self_._vt, self_._gm_static = dict(vt), gm_static
            return True

        # Real layout: the static slot holds the GameManager's address; the object starts with its vtable.
        gm = 0x7FF6_1234_0000
        memory = {gm_static: gm, gm: 0xAAA}
        with patch.object(mr.GameLevelReader, "_module", return_value=(0x1000, 0x800)), patch.object(
            mr.GameLevelReader, "_search_layout", autospec=True, side_effect=search
        ) as searching, patch.object(mr.GameLevelReader, "_qword", autospec=True, side_effect=lambda _s, a: memory.get(a)):
            self.assertTrue(readers[0]._find_layout())
            self.assertTrue(readers[1]._find_layout())
        self.assertEqual(searching.call_count, 1)
        self.assertEqual(readers[1]._gm_static, gm_static)
        self.assertEqual(readers[1]._vt, vt)

        # The game moved things: the shared result is dropped and searched for again.
        with patch.object(mr.GameLevelReader, "_module", return_value=(0x1000, 0x800)), patch.object(
            mr.GameLevelReader, "_search_layout", autospec=True, side_effect=search
        ) as searching, patch.object(mr.GameLevelReader, "_qword", return_value=0):
            readers[1]._gm_static = None
            readers[1]._find_layout()
        self.assertEqual(searching.call_count, 1)


if __name__ == "__main__":
    unittest.main()
