"""The page itself (app/ui), run in jsdom with a fake app behind it (tests/page/smoke.mjs):
every tab opened with a real state from the app, plain and with the newer features on. Any
script error fails. Needs Node.js and `npm ci --prefix tests/page` (the workflows do it); on
a PC without them it's skipped, but never on GitHub (CI is set there)."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
PAGE_TESTS = ROOT / "tests" / "page"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

READY = shutil.which("node") is not None and (PAGE_TESTS / "node_modules" / "jsdom").is_dir()


def states() -> list[dict]:
    web_ui, app, done = make_app()
    try:
        plain = json.loads(json.dumps(app.get_state(True, True), default=str))
        # A level on both demon lists (Levels tab > Show demon list positions).
        import demon_lists

        lists = demon_lists.DemonLists(Path(tempfile.mkdtemp()) / "lists.json")
        lists.data = {"pointercrate": {"10565740": [120, 54]}, "aredl": {"10565740": [887, False]}, "at": 1.0}
        lists._loaded, lists._tried_at = True, 1e18
        app._demon_lists_obj = lists
        app.cfg["demon_lists_enabled"] = True
        app.cfg["level_profiles"] = {"id:10565740": {"name": "Bloodbath", "level_id": "10565740", "enabled": True,
                                                     "mute_at_percent": 70.0}}
        with_levels = json.loads(json.dumps(app.get_state(True, True), default=str))
    finally:
        done()
    full = copy.deepcopy(plain)
    full["levels"], full["demon_lists"] = with_levels["levels"], with_levels["demon_lists"]
    full["cfg"]["demon_lists_enabled"] = True
    full["account"] = {"configured": True, "status": "signed_in", "message": "",
                       "user": {"id": "u", "discord_id": "1", "username": "player", "display_name": "Player One", "avatar_url": ""}}
    full["platformer"] = {"enabled": True, "mode": "time", "level_reading": True,
                          "playing": {"name": "Mountain", "elapsed": "1:23", "checkpoints": None, "muted": True}}
    full["owner"] = True
    full["cfg"].update({"first_guide_done": False, "setup_profiles_enabled": True, "level_stats_source": "save_file",
                        "auto_snapshots": True, "discord_presence": True, "remote_enabled": True,
                        "obs_clip_discord": True, "language": "en"})
    full["setups"] = {"enabled": True, "active": "ab12", "max": 20, "profiles": [
        {"id": "ab12", "name": "Streaming", "saved_at": 1, "matches": False},
        {"id": "cd34", "name": "Practice", "saved_at": 2, "matches": True}]}
    full["save_file"] = {"source": "save_file", "busy": False, "ok": True, "message": "", "levels": 394, "matched": 12,
                         "at": 1.0, "can_add": 3}
    full["snapshots"] = {"enabled": True, "count": 2, "newest": "2026-12-20", "keep": 14, "message": {"kind": "", "text": ""}}
    full["presence"] = {"available": True, "enabled": True, "status": "Showing on Discord."}
    full["remote"] = {"enabled": True, "running": True, "links": ["http://192.168.1.5:8766/r/key/"], "error": ""}
    full["sounds"] = {"best": "yay.wav", "mute": "", "unmute": ""}
    full["clip_post"] = {"enabled": True, "webhook_set": False, "ok": None, "message": "", "at": 0}
    return [plain, full]


@unittest.skipUnless(READY or os.environ.get("CI"), "Node.js and tests/page's jsdom aren't installed (npm ci --prefix tests/page)")
class PageSmokeTests(unittest.TestCase):
    def test_every_tab_opens_without_a_script_error(self) -> None:
        self.assertTrue(READY, "On GitHub the page tests must run: the workflow installs Node's jsdom (npm ci --prefix tests/page)")
        folder = Path(tempfile.mkdtemp())
        paths = []
        for i, state in enumerate(states()):
            path = folder / f"state{i}.json"
            path.write_text(json.dumps(state), encoding="utf-8")
            paths.append(str(path))
        out = subprocess.run(["node", str(PAGE_TESTS / "smoke.mjs"), str(APP_DIR / "ui" / "index.html"), *paths],
                             cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=180)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        self.assertGreater(result["pages"], 20)                       # every tab and sub-tab was opened
        self.assertIn("get_state", result["calls"])
        self.assertIn("ui_ready", result["calls"])                    # the page started all the way
        self.assertIn("get_mute_log", result["calls"])                # Troubleshooting > Why it muted opened
        self.assertEqual(result["mute_rows"], 2)
        self.assertIn("Pointercrate (extended)", result["levels_text"])  # (#120: the extended list)
        self.assertTrue(result["features_shown"])                     # Make GD Quiet yours, until answered
        self.assertIn("save_feature_choices", result["calls"])
        self.assertIn("1:23 in the level", result["plat_now"])
        self.assertEqual(result["side_acct"], "Player One@player")      # (the sidebar: name and picture while signed in)


if __name__ == "__main__":
    unittest.main()
