"""Supporters' extras (boosting the GD Quiet Discord, or given the perks): levels and settings history
(app_history.py), the app's own accent colour, the OBS overlay's extra looks, and the /profile card's
colour. Nothing is sent anywhere: GD Quiet's helper is a stand-in."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401
from _helpers import BASE_CONFIG, make_app  # noqa: E402

import app_discord_link  # noqa: E402
import app_history  # noqa: E402
import online_api  # noqa: E402

ALL = ["online_saves", "history", "accent", "overlay_styles", "profile_color", "big_races"]


class Resp:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.data).encode()


class PerkTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(BASE_CONFIG)
        cfg["level_profiles"] = {"id:1": {"name": "Stereo Madness", "level_id": "1", "gd_best": 100},
                                 "id:14": {"name": "Clubstep", "level_id": "14", "gd_best": 70}}
        self.web_ui, self.app, done = make_app(cfg)
        self.addCleanup(done)
        self.perks: list[str] = list(ALL)
        self.sent: list = []
        self.store: dict = {"levels": {}, "settings": {}}
        for p in (patch.object(self.app, "_discord_status", side_effect=lambda: {"member": True, "perks": list(self.perks)}),
                  patch.object(online_api, "allowed", return_value=True),
                  patch.object(self.app.auth, "user_id", return_value="uuid-1"), patch.object(self.app.auth, "access_token", return_value="tok"),
                  patch.object(app_history.urllib.request, "urlopen", side_effect=self.urlopen)):
            p.start()
            self.addCleanup(p.stop)

    def urlopen(self, req, timeout=20):
        body = json.loads(req.data) if req.data else None
        self.sent.append((req.get_method(), req.full_url, body))
        kind = req.full_url.split("/v1/history/")[1].split("/")[0]
        if req.get_method() == "PUT":
            sid = f"{len(self.store[kind]):08d}-0000-4000-8000-000000000000"
            self.store[kind][sid] = body
            return Resp({"ok": True, "kept": True, "id": sid})
        if "/" in req.full_url.split("/v1/history/")[1]:
            sid = req.full_url.rsplit("/", 1)[1]
            return Resp({"data": self.store[kind][sid]["data"], "at": 1})
        return Resp({"allowed": "history" in self.perks, "items": [{"id": k, "at": 1, "size": 9} for k in self.store[kind]]})

    # ---- history
    def test_snapshots_are_sent_when_due_and_changed(self) -> None:
        self.app._history_tick()
        kinds = [s[1].rsplit("/", 1)[1] for s in self.sent if s[0] == "PUT"]
        self.assertEqual(kinds, ["levels", "settings"])
        levels_put = next(s[2] for s in self.sent if s[1].endswith("/levels"))
        self.assertEqual(sorted(levels_put["data"]["levels"]), ["id:1", "id:14"])
        self.assertNotIn("level_profiles", levels_put["data"].get("settings", {}))
        self.app._history_tick()
        self.assertEqual(len([s for s in self.sent if s[0] == "PUT"]), 2, "not again so soon")

    def test_no_perk_nothing_sent(self) -> None:
        self.perks = ["online_saves"]
        self.app._history_tick()
        self.assertEqual(self.sent, [])

    def test_going_back_to_levels_brings_back_the_missing_ones_only(self) -> None:
        self.app._history_tick()
        with self.app.cfg_lock:
            self.app.cfg["level_profiles"] = {"id:14": {"name": "Clubstep", "level_id": "14", "gd_best": 95}}   # (Stereo Madness deleted)
        sid = next(iter(self.store["levels"]))
        with patch.object(self.app.level_sync, "request_sync") as synced:
            res = self.app.history_restore("levels", sid)
        self.assertEqual(res["message"], "Brought back 1 level.")
        self.assertEqual(self.app.cfg["level_profiles"]["id:14"]["gd_best"], 95, "a level still here isn't lowered")
        self.assertIn("id:1", self.app.cfg["level_profiles"])
        synced.assert_called_once()
        self.assertIn("nothing to bring back", self.app.history_restore("levels", sid)["message"])
        self.assertFalse(self.app.history_restore("levels", "../x")["ok"])

    def test_going_back_to_settings_waits_for_the_next_start(self) -> None:
        from backup import PENDING_SETTINGS
        from config import app_data_dir

        self.app._history_tick()
        sid = next(iter(self.store["settings"]))
        res = self.app.history_restore("settings", sid)
        self.assertIn("next time GD Quiet starts", res["message"])
        staged = json.loads((app_data_dir() / PENDING_SETTINGS).read_text(encoding="utf-8"))
        self.assertIsInstance(staged["settings"], dict)
        (app_data_dir() / PENDING_SETTINGS).unlink()

    def test_the_list(self) -> None:
        self.app._history_tick()
        res = self.app.history_list()
        self.assertTrue(res["allowed"])
        self.assertEqual((len(res["levels"]), len(res["settings"])), (1, 1))

    # ---- colours and looks
    def test_colours_are_checked(self) -> None:
        api = self.web_ui.WebApi(self.app)
        api.set_setting("accent_color", "#FF8800")
        self.assertEqual(self.app.cfg["accent_color"], "#ff8800")
        api.set_setting("accent_color", "red; background:url(x)")
        self.assertEqual(self.app.cfg["accent_color"], "#ff8800", "not a colour: ignored")
        api.set_setting("profile_color", "")
        self.assertEqual(self.app.cfg["profile_color"], "")

    def test_the_overlay_looks_are_for_supporters(self) -> None:
        self.app.set_overlay_style({"skin": "neon"})
        self.assertEqual(self.app.cfg["overlay_style"]["skin"], "neon")
        self.assertEqual(self.app._overlay_style_shown()["skin"], "neon")
        self.perks = []
        self.assertEqual(self.app._overlay_style_shown()["skin"], "standard", "not a supporter (any more): the standard look")
        self.app.set_overlay_style({"skin": "rainbow"})
        self.assertEqual(self.app.cfg["overlay_style"]["skin"], "standard", "an unknown look: the standard one")

    def test_the_card_colour_goes_with_the_link_for_supporters(self) -> None:
        with self.app.cfg_lock:
            self.app.cfg["profile_color"] = "#123456"
        self.assertEqual(self.app._link_body()["profile_color"], "#123456")
        self.perks = []
        self.assertEqual(self.app._link_body()["profile_color"], "")


if __name__ == "__main__":
    unittest.main()
