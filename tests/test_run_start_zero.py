"""8.2.11: a run from the start is saved as starting at 0%. The first % read after a
respawn is often a hair past 0 ("Last run 0.03% → 15.92%" looked like a start position)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

from run_stats import RunStats  # noqa: E402


class RunStartTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(tempfile.mkdtemp()) / "runs.json"
        self.stats = RunStats(self.path)

    def test_from_the_start_is_zero(self) -> None:
        for start in (0.03, 0.4, 2.9, 3.0):
            with self.subTest(start=start):
                self.stats.reset("id:1")
                self.stats.add("id:1", "Level", start, 15.92)
                self.assertEqual(self.stats.runs_of("id:1")[-1][:2], [0.0, 15.92])

    def test_a_start_position_keeps_its_start(self) -> None:
        self.stats.add("id:1", "Level", 42.5, 60.0)
        self.assertEqual(self.stats.runs_of("id:1")[-1][:2], [42.5, 60.0])

    def test_dying_straight_away_is_still_not_a_run(self) -> None:
        self.stats.add("id:1", "Level", 0.03, 0.05)
        self.assertEqual(self.stats.runs_of("id:1"), [])

    def test_runs_saved_before_are_fixed_when_loaded(self) -> None:
        self.path.write_text(json.dumps({"levels": {"id:1": {"name": "Level", "runs": [[0.03, 15.92, 1700000000], [42.5, 60.0]]}}}),
                             encoding="utf-8")
        runs = RunStats(self.path).runs_of("id:1")
        self.assertEqual([r[:2] for r in runs], [[0.0, 15.92], [42.5, 60.0]])


if __name__ == "__main__":
    unittest.main()
