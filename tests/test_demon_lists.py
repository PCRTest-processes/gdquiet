"""Levels tab: Pointercrate and AREDL positions (shown only; nothing is ever sent to them)."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import demon_lists  # noqa: E402


def pc_demon(position, level_id, requirement=50, name="X"):
    # (The fields Pointercrate sends, as seen from its API.)
    return {"id": 700 + position, "position": position, "rated_position": position, "name": name,
            "requirement": requirement, "video": None, "thumbnail": "", "publisher": {"id": 1, "name": "a", "banned": False},
            "verifier": {"id": 2, "name": "b", "banned": False}, "level_id": level_id, "rated": True}


def aredl_level(position, level_id, status="MainList", two_player=False):
    return {"id": f"uuid-{position}", "name": "X", "position": position, "points": 100, "status": status,
            "requires_raw_footage": False, "level_id": level_id, "two_player": two_player, "tags": [], "song": 1}


class FakeSites:
    """Pointercrate's 230 demons in pages of 100, and AREDL's list."""

    def __init__(self) -> None:
        self.pc = [pc_demon(p, 1000 + p, requirement=50 + p % 40) for p in range(1, 231)]
        self.pc[4]["level_id"] = None                                   # (one without an ID)
        self.aredl = [aredl_level(1, 1001), aredl_level(2, 1002, two_player=True), aredl_level(3, 1002),
                      aredl_level(4, 5555, two_player=True), aredl_level(900, 1200, status="Legacy")]
        self.urls: list[str] = []
        self.fail = set()

    def __call__(self, url: str):
        self.urls.append(url)
        if "pointercrate" in url:
            if "pointercrate" in self.fail:
                raise OSError("down")
            after = int(url.rsplit("after=", 1)[1])
            return [d for d in self.pc if d["position"] > after][:100]
        if "aredl" in self.fail:
            raise OSError("down")
        return self.aredl


class ParseTests(unittest.TestCase):
    def test_pages_and_positions(self) -> None:
        site = FakeSites()
        pc = demon_lists.download_pointercrate(site)
        self.assertEqual(site.urls, [demon_lists.POINTERCRATE_URL.format(after=a) for a in (0, 100, 200)])
        self.assertEqual(pc["1001"], [1, 51])
        self.assertNotIn("1005", pc)                                     # no ID: skipped
        self.assertEqual(len(pc), 229)
        aredl = demon_lists.download_aredl(site)
        self.assertEqual(aredl["1002"], [3, False])                      # the normal one, not two-player
        self.assertEqual(aredl["5555"], [4, False])                      # only two-player: that one
        self.assertEqual(aredl["1200"], [900, True])

    def test_what_a_level_shows(self) -> None:
        lists = {"pointercrate": {"1": [34, 61], "2": [120, 100], "3": [400, None]}, "aredl": {"1": [40, False], "9": [1700, True]}}
        self.assertEqual(demon_lists.positions_for(lists, "1"),
                         {"pc": 34, "pc_part": "main", "pc_req": 61, "aredl": 40, "aredl_legacy": False})
        self.assertEqual(demon_lists.positions_for(lists, "2")["pc_part"], "extended")
        self.assertEqual(demon_lists.positions_for(lists, "3")["pc_part"], "legacy")
        self.assertEqual(demon_lists.positions_for(lists, "9"), {"aredl": 1700, "aredl_legacy": True})
        self.assertIsNone(demon_lists.positions_for(lists, "77"))
        self.assertIsNone(demon_lists.positions_for(lists, ""))

    def test_odd_answers_are_ignored(self) -> None:
        self.assertEqual(demon_lists.parse_pointercrate({"error": 1}), {})
        self.assertEqual(demon_lists.parse_pointercrate([None, {"position": "1", "level_id": 5}, {"position": 2, "level_id": True}]), {})
        with self.assertRaises(demon_lists.ListError):
            demon_lists.download_aredl(lambda _u: {"message": "rate limited"})


class CacheTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "demon_lists.json"
        self.site = FakeSites()

    def test_downloaded_once_a_day_and_kept(self) -> None:
        lists = demon_lists.DemonLists(self.path, self.site)
        lists.refresh()
        self.assertEqual(lists.positions("1001")["pc"], 1)
        self.assertEqual(lists.error, "")
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["aredl"]["1200"], [900, True])
        again = demon_lists.DemonLists(self.path, self.site)            # (next start: from the file)
        self.assertEqual(again.positions("1001")["aredl"], 1)
        with patch.object(demon_lists.threading, "Thread") as thread:
            self.assertFalse(again.refresh_if_due())                       # a fresh copy: no download
            self.assertTrue(again.refresh_if_due(now=time.time() + demon_lists.REFRESH_S + 1))
        thread.assert_called_once()

    def test_one_list_down_keeps_the_other_and_tries_later(self) -> None:
        lists = demon_lists.DemonLists(self.path, self.site)
        self.site.fail = {"aredl"}
        lists.refresh()
        self.assertIn("AREDL", lists.error)
        self.assertEqual(lists.positions("1001"), {"pc": 1, "pc_part": "main", "pc_req": 51})
        self.assertEqual(lists.data["at"], 0.0)                             # not complete: tried again later
        with patch.object(demon_lists.threading, "Thread"):
            self.assertTrue(lists.refresh_if_due(now=1e10))
            lists._busy = False
            self.assertFalse(lists.refresh_if_due(now=1e10 + 60))           # ...but not straight away
            self.assertTrue(lists.refresh_if_due(now=1e10 + demon_lists.RETRY_S + 1))

    def test_the_tests_never_reach_the_real_sites(self) -> None:
        with self.assertRaises(demon_lists.ListError):
            demon_lists._fetch(demon_lists.AREDL_URL)


class AppTests(unittest.TestCase):
    def test_off_until_turned_on_then_on_each_level_with_an_id(self) -> None:
        web_ui, app, done = make_app()
        self.addCleanup(done)
        api = web_ui.WebApi(app)
        app.cfg["level_profiles"] = {"id:1001": {"name": "Bloodbath", "level_id": "1001", "enabled": True},
                                     "plain": {"name": "Mine", "enabled": True}}
        rows = {r["key"]: r for r in app.get_state(False, True)["levels"]}
        self.assertIsNone(rows["id:1001"]["lists"])
        self.assertFalse(app.get_state(False, True)["demon_lists"]["enabled"])
        lists = demon_lists.DemonLists(Path(tempfile.mkdtemp()) / "l.json", FakeSites())
        app._demon_lists_obj = lists
        with patch.object(lists, "refresh_if_due") as due:
            api.set_setting("demon_lists_enabled", True)
            state = app.get_state(False, True)
            due.assert_called()
        rows = {r["key"]: r for r in state["levels"]}
        self.assertIsNone(rows["id:1001"]["lists"])                        # nothing downloaded yet
        lists.refresh()                                                     # (a download: new rev)
        with patch.object(lists, "refresh_if_due"):
            rows = {r["key"]: r for r in app.get_state(False, True)["levels"]}
        self.assertEqual(rows["id:1001"]["lists"]["pc"], 1)
        self.assertIsNone(rows["plain"]["lists"])
        self.assertTrue(app.get_state(False, True)["demon_lists"]["at"] > 0)


if __name__ == "__main__":
    unittest.main()
