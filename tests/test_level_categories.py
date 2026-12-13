"""Levels tab categories (like "Straight fly challenges"): made, renamed, removed,
levels put in them one at a time or several at once, the filter, and Rules."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402
from app_categories import categories_of, clean_category  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402


def levels(*names: str) -> dict:
    return {f"id:{i}": {"name": n, "level_id": str(i), "enabled": True, "mute_at_percent": 50.0}
            for i, n in enumerate(names, 1)}


class CategoryTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_profiles=levels("Wave A", "Wave B", "Bloodbath"))
        self.web_ui, self.app, self.done = make_app(cfg)
        self.api = self.web_ui.WebApi(self.app)

    def tearDown(self) -> None:
        self.done()

    def cats(self) -> list:
        return self.api.get_state()["level_categories"]

    def category_of(self, key: str) -> str:
        return next(r["category"] for r in self.api.get_state()["levels"] if r["key"] == key)

    def test_make_and_fill_a_category(self) -> None:
        self.api.add_level_category("  Straight   fly challenges ")
        self.assertEqual(self.cats(), ["Straight fly challenges"])
        self.api.add_level_category("straight FLY challenges")          # the same name: refused
        self.assertIn("already", self.app._footer_message)
        self.assertEqual(self.cats(), ["Straight fly challenges"])
        self.api.add_level_category("   ")
        self.assertEqual(self.cats(), ["Straight fly challenges"])

        # One level, then several at once (a name in any case finds the category).
        self.api.set_level_category("id:1", "straight fly challenges")
        self.assertEqual(self.category_of("id:1"), "Straight fly challenges")
        self.api.set_level_category(["id:2", "id:3", "id:nope"], "Straight fly challenges")
        self.assertEqual({self.category_of(k) for k in ("id:1", "id:2", "id:3")}, {"Straight fly challenges"})

        # Back to none.
        self.api.set_level_category(["id:3"], "")
        self.assertEqual(self.category_of("id:3"), "")
        self.assertNotIn("category", self.app.cfg["level_profiles"]["id:3"])

    def test_moving_to_a_new_category_makes_it(self) -> None:
        self.api.set_level_category(["id:1", "id:2"], "Waves")
        self.assertEqual(self.cats(), ["Waves"])
        self.assertEqual(self.category_of("id:2"), "Waves")

    def test_rename_moves_its_levels_and_filter(self) -> None:
        self.api.set_level_category(["id:1", "id:2"], "Waves")
        self.api.set_setting("levels_filter", "cat:Waves")
        self.api.add_level_category("Demons")
        self.api.rename_level_category("Waves", "Demons")             # taken
        self.assertIn("already", self.app._footer_message)
        self.api.rename_level_category("Waves", "Straight fly")
        self.assertEqual(self.cats(), ["Straight fly", "Demons"])        # same place in the list
        self.assertEqual(self.category_of("id:1"), "Straight fly")
        self.assertEqual(self.app.cfg["levels_filter"], "cat:Straight fly")

    def test_remove_keeps_the_levels(self) -> None:
        self.api.set_level_category(["id:1", "id:2"], "Waves")
        self.api.set_setting("levels_filter", "cat:Waves")
        self.api.remove_level_category("waves")
        self.assertEqual(self.cats(), [])
        self.assertEqual(len(self.app.cfg["level_profiles"]), 3)
        self.assertEqual(self.category_of("id:1"), "")
        self.assertEqual(self.app.cfg["levels_filter"], "all")

    def test_filter_only_takes_a_category(self) -> None:
        self.api.set_setting("levels_filter", "cat:Waves")
        self.assertEqual(self.app.cfg["levels_filter"], "cat:Waves")
        self.api.set_setting("levels_filter", "cat:")
        self.assertEqual(self.app.cfg["levels_filter"], "cat:Waves")
        self.api.set_setting("levels_filter", "something")
        self.assertEqual(self.app.cfg["levels_filter"], "cat:Waves")

    def test_the_page_cant_set_the_list_directly(self) -> None:
        self.api.set_setting("level_categories", ["x"] * 500)
        self.assertEqual(self.cats(), [])

    def test_rules_can_read_the_category(self) -> None:
        self.api.set_level_category("id:1", "Waves")
        self.app._active_level_key = "id:1"
        self.assertEqual(self.app._rule_values().get("level.category"), "Waves")


class ListTests(unittest.TestCase):
    def test_categories_from_synced_levels_are_listed(self) -> None:
        cfg = {
            "level_categories": ["Waves", "waves", "", 5],
            "level_profiles": {"a": {"category": "Ship"}, "b": {"category": "Waves"}, "c": {"category": 3}, "d": "x"},
        }
        self.assertEqual(categories_of(cfg), ["Waves", "Ship"])

    def test_names_are_cleaned(self) -> None:
        self.assertEqual(clean_category("  a \n b  "), "a b")
        self.assertEqual(len(clean_category("x" * 100)), 40)
        self.assertEqual(clean_category(None), "")

    def test_a_bad_saved_category_is_dropped_on_load(self) -> None:
        fixed = config._fix_level({"name": "A", "category": ["not", "text"]})
        self.assertNotIn("category", fixed)


if __name__ == "__main__":
    unittest.main()
