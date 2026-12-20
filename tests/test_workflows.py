"""The GitHub workflows: release order and the release list pushed to GD Quiet's helper."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)


ROOT = APP_DIR.parent


class WorkflowTests(unittest.TestCase):
    def test_8_both_workflows_add_the_installer_release(self) -> None:
        for name in ("cloudflare-sync.yml", "release.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertIn('releases/tags/installer', text, name)
            self.assertNotIn("unique_by", text, name)        # it sorted the list oldest first
            self.assertIn("index($inst.id)", text, name)


class ReleaseOrderTests(unittest.TestCase):
    def test_2_workflows_keep_the_order(self) -> None:
        for name in ("cloudflare-sync.yml", "release.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertNotIn("unique_by", text, name)
        self.assertIn("function newestFirst", (ROOT / "cloudflare" / "src" / "index.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
