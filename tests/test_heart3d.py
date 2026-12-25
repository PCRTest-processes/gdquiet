"""The Heart rate tab's 3D heart (app/ui/app-heart.js): beats missed while the tab wasn't showing,
the heart monitor line at a fast BPM, and readings that aren't a heart rate (heart3d_check.js, in Node)."""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
class Heart3DTests(unittest.TestCase):
    def test_the_heart_after_a_while_away_at_a_fast_bpm_and_with_bad_readings(self) -> None:
        out = subprocess.run(["node", str(ROOT / "tests" / "heart3d_check.js"), str(ROOT / "app" / "ui" / "app-heart.js")],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("FAIL", out.stdout)


if __name__ == "__main__":
    unittest.main()
