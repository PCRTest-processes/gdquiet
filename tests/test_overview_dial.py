"""The Overview's live % dial and the Processing tab's FPS speedometer (overview_dial_check.js, in
Node): a platformer level and 0%, which of apps or Discord is muted, a run that won't mute (the % still
shows, the dial says "Not muting" and why), and a steady FPS scale."""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
class OverviewDialTests(unittest.TestCase):
    def test_the_dial_and_the_speedometer(self) -> None:
        out = subprocess.run(["node", str(ROOT / "tests" / "overview_dial_check.js"), str(ROOT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("FAIL", out.stdout)


if __name__ == "__main__":
    unittest.main()
