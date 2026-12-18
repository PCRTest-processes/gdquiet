"""8.2.5: "matches" in rule conditions: loose text matching (any capitals, spaces or
symbols, look-alike characters, anywhere in the text; * for anything, | for choices)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import rules as R  # noqa: E402


def cond(op: str, value: str, name: str) -> bool:
    return R.condition_true(R.clean_condition({"var": "level.name", "op": op, "value": value}), {"level.name": name})


class MatchesTests(unittest.TestCase):
    def test_any_capitals_spaces_and_symbols(self) -> None:
        for name in ("Straight Fly", "straight fly", "StraightFly", "STRAIGHT-FLY", "Straight Fly Startpos", "straight_fly (SP)"):
            with self.subTest(name=name):
                self.assertTrue(cond("matches", "Straight Fly", name))
        for name in ("Straight Up", "Fly Straight", "Bloodbath", ""):
            with self.subTest(name=name):
                self.assertFalse(cond("matches", "Straight Fly", name))

    def test_look_alike_characters_from_screen_reading(self) -> None:
        self.assertTrue(cond("matches", "Straight Fly", "Stra1ght F1y"))
        self.assertTrue(cond("matches", "Sonic Wave", "S0nic Wave"))
        self.assertTrue(cond("matches", "Slaughterhouse", "5laughterhouse"))

    def test_wildcards_and_choices(self) -> None:
        self.assertTrue(cond("matches", "straight*2", "Straight Fly 2"))
        self.assertFalse(cond("matches", "straight*2", "Straight Fly"))
        self.assertTrue(cond("matches", "bloodbath|straight fly", "StraightFly"))
        self.assertTrue(cond("matches", "bloodbath|straight fly", "Bloodbath"))
        self.assertFalse(cond("matches", "bloodbath|straight fly", "Sonic Wave"))
        self.assertTrue(cond("nomatch", "startpos|sp", "Straight Fly"))
        self.assertFalse(cond("nomatch", "startpos", "Straight Fly Startpos"))

    def test_needs_something_to_match(self) -> None:
        for value in ("", "*", "|", " - "):
            with self.subTest(value=value):
                with self.assertRaises(R.RuleError):
                    R.clean_condition({"var": "level.name", "op": "matches", "value": value})
        self.assertEqual(R.clean_condition({"var": "level.name", "op": "matches", "value": 2})["value"], "2")

    def test_written_as_code_and_back(self) -> None:
        rule = R.parse_rule('rule "Fly"\nwhen level_starts\nif level.name matches "Straight Fly" and level.name nomatch startpos\ndo\n  alert "go"\nend')
        self.assertEqual([c["op"] for c in rule["if"]], ["matches", "nomatch"])
        self.assertEqual(R.parse_rule(R.rule_code(rule))["if"], rule["if"])
        self.assertIn("matches Straight Fly", R.describe(rule))


if __name__ == "__main__":
    unittest.main()
