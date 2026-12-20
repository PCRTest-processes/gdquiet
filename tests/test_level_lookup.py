"""A level's difficulty and stars, looked up online by its level ID."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402


class LookupTests(unittest.TestCase):
    def test_3_an_unrated_level_is_updated_once_rated(self) -> None:
        web_ui, app, done = make_app()
        try:
            with app.cfg_lock:
                app.cfg["level_profiles"] = {"id:99": {"name": "New Demon", "level_id": "99", "difficulty": "unrated"}}
            asked = []
            app.level_lookup.request = lambda lid, cb: asked.append(lid) or True   # type: ignore[method-assign]
            app._look_up_level_online("id:99", "99", None, app.cfg["level_profiles"]["id:99"])
            self.assertEqual(asked, ["99"])                         # it was never asked again
            app._on_level_looked_up("id:99", {"difficulty": "extreme_demon", "stars": 10, "name": "New Demon"})
            self.assertEqual(app.cfg["level_profiles"]["id:99"]["difficulty"], "extreme_demon")
        finally:
            done()


if __name__ == "__main__":
    unittest.main()
