"""Settings > Best % and attempts > Geometry Dash's save file: reading the file (gd_save.py)
and putting its numbers on the levels (app_savefile.py). The save files here are made up
for the tests, written the way Geometry Dash writes its own."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import BASE_CONFIG, make_app  # noqa: E402

import config  # noqa: E402
import gd_save  # noqa: E402


def level_xml(level_id: int, name: str, attempts: int, best: int, practice: int = 0, stars: int | None = None,
              extra: str = "") -> str:
    parts = [f"<k>kCEK</k><i>4</i><k>k1</k><i>{level_id}</i><k>k2</k><s>{name}</s>",
             f"<k>k4</k><s>H4sIAAAAAAAAC{'A' * 200}</s>",       # (a level's objects: long, and not needed)
             f"<k>k18</k><i>{attempts}</i><k>k19</k><i>{best}</i>"]
    if practice:
        parts.append(f"<k>k20</k><i>{practice}</i>")
    if stars is not None:
        parts.append(f"<k>k26</k><i>{stars}</i>")
    parts.append("<k>k23</k><i>3</i><k>k65</k><t />" + extra)
    return f"<k>{level_id}</k><d>{''.join(parts)}</d>"


def save_xml(lists: dict[str, list[str]]) -> bytes:
    body = "<k>valueKeeper</k><d><k>gv_0001</k><s>1</s></d><k>GS_value</k><d><k>1</k><s>12345</s></d>"
    for key, levels in lists.items():
        body += f"<k>{key}</k><d>{''.join(levels)}</d>"
    body += "<k>GLM_19</k><d><k>1</k><s>x</s></d><k>playerName</k><s>Someone</s>"
    return f'<?xml version="1.0"?><plist version="1.0" gjver="2.0"><dict>{body}</dict></plist>'.encode("utf-8")


class SaveFileReadingTests(unittest.TestCase):
    def test_the_levels_and_their_numbers(self) -> None:
        xml = save_xml({
            "GLM_01": [level_xml(1, "Stereo Madness", 12, 100, stars=1)],
            "GLM_03": [level_xml(44062068, "Bloodbath", 5321, 87, practice=100, stars=10),
                       level_xml(55520, "Ugly level", 0, 0)],
            "GLM_10": [level_xml(44062068, "Bloodbath", 10, 91)],   # a daily: the higher numbers win
        })
        levels = gd_save.parse(gd_save.decode(gd_save.encode(xml)))
        self.assertEqual(sorted(levels), [1, 55520, 44062068])
        bb = levels[44062068]
        self.assertEqual((bb.name, bb.attempts, bb.best, bb.practice_best, bb.stars), ("Bloodbath", 5321, 91, 100, 10))
        self.assertEqual(levels[1].best, 100)
        self.assertEqual(levels[55520].attempts, 0)

    def test_each_levels_difficulty_as_the_game_shows_it(self) -> None:
        rated = lambda votes, total: f"<k>k9</k><i>{votes}</i><k>k10</k><i>{total}</i>"
        xml = save_xml({
            "GLM_01": [level_xml(3, "Polargeist", 5, 100, stars=3, extra="<k>k7</k><i>2</i>"),
                       level_xml(14, "Clubstep", 9, 40, stars=14, extra="<k>k7</k><i>6</i><k>k25</k><t />")],
            "GLM_03": [level_xml(27732941, "OuterSpace", 3, 60, stars=5, extra=rated(10, 30)),
                       level_xml(132687104, "EASTSIDE", 3, 12, stars=9, extra=rated(10, 50)),
                       level_xml(61079355, "Acu", 6, 11, stars=10, extra=rated(10, 50) + "<k>k25</k><t /><k>k76</k><i>6</i>"),
                       level_xml(136111137, "A daily demon", 2, 5, stars=10, extra="<k>k25</k><t /><k>k76</k><i>3</i>"),
                       level_xml(222, "Auto level", 1, 100, extra=rated(10, 10) + "<k>k33</k><t />"),
                       level_xml(333, "Not rated", 1, 3, extra=rated(0, 0)),
                       level_xml(444, "Nothing known", 1, 3)],
        })
        got = {lid: lv.difficulty for lid, lv in gd_save.parse(gd_save.decode(gd_save.encode(xml))).items()}
        self.assertEqual(got, {3: "normal", 14: "easy_demon", 27732941: "hard", 132687104: "insane",
                               61079355: "extreme_demon", 136111137: "easy_demon", 222: "auto",
                               333: "unrated", 444: None})

    def test_only_the_level_lists_are_read(self) -> None:
        # Something shaped like a level under another key (a list GD Quiet doesn't read) isn't one.
        xml = save_xml({"GLM_05": [level_xml(9, "Not a played level", 3, 50)], "GLM_03": []})
        self.assertEqual(gd_save.parse(xml), {})

    def test_a_damaged_or_missing_file_says_so(self) -> None:
        with self.assertRaises(gd_save.SaveFileError):
            gd_save.decode(b"this isn't a save file")
        with self.assertRaises(gd_save.SaveFileError):
            gd_save.parse(save_xml({"GLM_03": [level_xml(1, "x", 1, 1)]})[:-40])   # cut off while saving
        with self.assertRaises(gd_save.SaveFileError) as err:
            gd_save.read_levels(Path(tempfile.mkdtemp()) / "nope.dat")
        self.assertIn("wasn't found", str(err.exception))

    def test_it_is_read_from_geometry_dashs_folder(self) -> None:
        with patch.dict(os.environ, {"LOCALAPPDATA": r"C:\Users\x\AppData\Local"}):
            self.assertEqual(gd_save.save_path(), Path(r"C:\Users\x\AppData\Local\GeometryDash\CCGameManager.dat"))

    def test_the_file_is_never_written(self) -> None:
        src = (APP_DIR / "gd_save.py").read_text(encoding="utf-8")
        self.assertNotIn("write_bytes", src)
        self.assertNotIn("write_text", src)
        self.assertNotIn('"w', src)


class SourceSettingTests(unittest.TestCase):
    def test_saved_settings_keep_where_their_numbers_came_from(self) -> None:
        for before, want in ((True, "memory"), (False, "screen")):
            path = config.config_path()
            path.write_text(json.dumps({"memory_read_stats": before}), encoding="utf-8")
            try:
                self.assertEqual(config.load_config()["level_stats_source"], want)
            finally:
                path.unlink()

    def test_the_source_and_memory_read_stats_follow_each_other(self) -> None:
        web_ui, app, done = make_app()
        try:
            api = web_ui.WebApi(app)
            with patch.object(app, "_read_save_file"):
                api.set_setting("level_stats_source", "save_file")
            self.assertEqual(app.cfg["level_stats_source"], "save_file")
            self.assertTrue(app.cfg["memory_read_stats"])             # GD's own numbers are shown
            api.set_setting("level_stats_source", "screen")
            self.assertFalse(app.cfg["memory_read_stats"])
            api.set_setting("memory_read_stats", True)                # (the Game memory tab's switch)
            self.assertEqual(app.cfg["level_stats_source"], "memory")
            api.set_setting("level_stats_source", "somewhere")        # refused
            self.assertEqual(app.cfg["level_stats_source"], "memory")
            self.assertEqual(app.get_state(False, True)["save_file"]["source"], "memory")
        finally:
            done()


class SaveFileAppTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(BASE_CONFIG)
        cfg["level_stats_source"] = "save_file"
        cfg["level_profiles"] = {
            "id:44062068": {"name": "Bloodbath", "level_id": "44062068", "enabled": True, "mute_at_percent": 50.0,
                            "gd_best": 95, "gd_attempts": 100},
            "id:1": {"name": "Stereo Madness", "level_id": "1", "enabled": False},
        }
        with patch("app_savefile.SaveFileMixin._stats_source_changed"):   # (no read while starting)
            self.web_ui, self.app, done = make_app(cfg)
        self.addCleanup(done)
        self.dir = Path(tempfile.mkdtemp())
        self.file = self.dir / "CCGameManager.dat"
        self.file.write_bytes(gd_save.encode(save_xml({
            "GLM_01": [level_xml(1, "Stereo Madness", 12, 100, stars=1)],
            "GLM_03": [level_xml(44062068, "Bloodbath", 5321, 87, practice=100, stars=10,
                                 extra="<k>k9</k><i>10</i><k>k10</k><i>50</i><k>k25</k><t /><k>k76</k><i>6</i>"),
                       level_xml(10565740, "Sonic Wave", 40, 31, stars=10,
                                 extra="<k>k9</k><i>10</i><k>k10</k><i>50</i><k>k25</k><t /><k>k76</k><i>6</i>"),
                       level_xml(77, "Never played", 0, 0)],
        })))
        patcher = patch.object(gd_save, "save_path", return_value=self.file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_numbers_go_on_the_saved_levels_and_only_up(self) -> None:
        self.assertTrue(self.app._read_save_file())
        bb = self.app.cfg["level_profiles"]["id:44062068"]
        self.assertEqual(bb["gd_attempts"], 5321)
        self.assertEqual(bb["gd_best"], 95)                 # 87 in the file: a higher best is never lowered
        self.assertEqual(bb["gd_practice_best"], 100)
        self.assertEqual(bb["stars"], 10)
        self.assertEqual(self.app.cfg["level_profiles"]["id:1"]["gd_best"], 100)
        state = self.app.get_state(False, True)["save_file"]
        self.assertEqual((state["ok"], state["levels"], state["matched"]), (True, 4, 2))
        self.assertEqual(state["can_add"], 1)              # Sonic Wave (played, not on the Levels tab)
        rows = {r["key"]: r for r in self.app.get_state(False, True)["levels"]}   # (the Levels tab)
        self.assertEqual((rows["id:44062068"]["attempts"], rows["id:44062068"]["best"]), (5321, 95.0))

    def test_nothing_is_written_with_another_source(self) -> None:
        self.app.cfg["level_stats_source"] = "screen"
        self.app.cfg["memory_read_stats"] = False
        self.app._read_save_file()
        self.assertEqual(self.app.cfg["level_profiles"]["id:44062068"]["gd_attempts"], 100)

    def test_game_memory_doesnt_write_them_with_the_save_file_picked(self) -> None:
        self.app._active_level_key = "id:44062068"
        self.app._active_memory_key = "id:44062068"
        self.app._active_memory_label = "Bloodbath (44062068)"
        info = type("Info", (), {"attempts": 9999, "best": 99, "practice_best": 100})()
        self.app.watcher.memory_level_info = info
        self.app.watcher.memory_level_label = "Bloodbath (44062068)"
        self.app._apply_memory_stats()
        self.assertEqual(self.app.cfg["level_profiles"]["id:44062068"]["gd_attempts"], 100)

    def test_add_my_levels_adds_the_played_ones_with_undo(self) -> None:
        self.app.add_levels_from_save_file()
        profiles = self.app.cfg["level_profiles"]
        self.assertIn("id:10565740", profiles)
        self.assertNotIn("id:77", profiles)                 # never played
        sw = profiles["id:10565740"]
        self.assertEqual((sw["name"], sw["enabled"], sw["mute_at_percent"]), ("Sonic Wave", False, None))
        self.assertEqual((sw["gd_attempts"], sw["gd_best"]), (40, 31))
        self.assertEqual((sw["stars"], sw["difficulty"]), (10, "extreme_demon"))   # (from the save: no lookup needed)
        self.assertIn("Added 1 levels", self.app._footer_message)
        undo = self.app._undo_state()
        self.app.undo_last(undo["id"])
        self.assertNotIn("id:10565740", self.app.cfg["level_profiles"])
        self.assertIn("id:44062068", self.app.cfg["level_profiles"])

    def test_levels_on_the_tab_get_their_difficulty_but_keep_one_they_have(self) -> None:
        self.app.cfg["level_profiles"]["id:1"]["difficulty"] = "hard"      # (as set before: kept)
        self.app._read_save_file()
        self.assertEqual(self.app.cfg["level_profiles"]["id:44062068"]["difficulty"], "extreme_demon")
        self.assertEqual(self.app.cfg["level_profiles"]["id:1"]["difficulty"], "hard")

    def test_no_stars_or_difficulty_with_them_switched_off(self) -> None:
        self.app.cfg["memory_read_difficulty"] = False          # Stars and difficulty: Off
        self.app._read_save_file()
        self.app.add_levels_from_save_file()
        for key in ("id:44062068", "id:10565740"):
            self.assertNotIn("difficulty", self.app.cfg["level_profiles"][key])
        self.assertNotIn("stars", self.app.cfg["level_profiles"]["id:10565740"])

    def test_the_page_isnt_sent_the_same_levels_again(self) -> None:
        first = self.app.get_state(False, True)
        self.assertTrue(first["levels"] and first["levels_sig"])
        again = self.app.get_state(False, True, first["levels_sig"])
        self.assertNotIn("levels", again)                            # (most of the state, with hundreds)
        self.assertTrue(again["levels_same"])
        self.assertEqual(again["levels_sig"], first["levels_sig"])
        self.app.add_levels_from_save_file()                         # the levels changed: sent again
        after = self.app.get_state(False, True, first["levels_sig"])
        self.assertNotEqual(after["levels_sig"], first["levels_sig"])
        self.assertIn("id:10565740", {r["key"] for r in after["levels"]})
        self.assertNotIn("levels_same", after)

    def test_a_changed_file_is_read_again_by_the_loop(self) -> None:
        self.app._read_save_file()
        self.app._savefile_mtime = 0.0      # (as if Geometry Dash saved it since)
        with patch.object(self.app, "_read_save_file") as read:
            self.app.SAVE_FILE_CHECK_S = 0
            self.app._closing = False
            calls = []

            def once(*a, **k):
                calls.append(1)
                self.app._closing = True   # stop the loop after one pass
            read.side_effect = once
            self.app._savefile_loop()
        self.assertEqual(calls, [1])
        self.app._closing = False


if __name__ == "__main__":
    unittest.main()
