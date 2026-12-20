"""Settings > Backup > Daily snapshots: a backup a day, the newest 14 kept, and Restore
(off until turned on)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import app_snapshots  # noqa: E402
import backup  # noqa: E402
from config import app_data_dir  # noqa: E402


class SnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        for p in app_snapshots.snapshot_files():
            p.unlink()
        self.addCleanup(lambda: [p.unlink() for p in app_snapshots.snapshot_files()])
        backup.cancel_restore(app_data_dir())
        self.addCleanup(backup.cancel_restore, app_data_dir())

    def test_off_until_turned_on(self) -> None:
        self.assertFalse(self.app.cfg["auto_snapshots"])
        self.assertFalse(self.app._snapshots_on())
        self.assertEqual(self.app.get_state(False, True)["snapshots"]["count"], 0)

    def test_one_a_day_and_the_newest_14_kept(self) -> None:
        self.app.cfg["level_profiles"] = {"id:1": {"name": "Stereo Madness", "level_id": "1"}}
        for day in range(1, 18):
            self.assertTrue(self.app._make_snapshot(today=f"2026-12-{day:02d}"))
        self.assertFalse(self.app._make_snapshot(today="2026-12-17"))    # already made today
        files = app_snapshots.snapshot_files()
        self.assertEqual(len(files), app_snapshots.SNAPSHOT_KEEP)
        self.assertEqual(files[0].name, "GD Quiet snapshot 2026-12-17.gdqbackup")
        self.assertEqual(files[-1].name, "GD Quiet snapshot 2026-12-04.gdqbackup")
        listed = self.api.get_snapshots()
        self.assertEqual(listed["snapshots"][0]["counts"]["levels"], 1)  # each one is a real backup
        self.assertEqual(listed["newest"], "2026-12-17")

    def test_an_old_error_goes_once_a_snapshot_saves(self) -> None:
        self.app._snapshot_message = {"kind": "error", "text": "Couldn't save today's snapshot: disk full"}
        self.app._make_snapshot(today="2026-12-02")
        self.assertEqual(self.app.get_state(False, True)["snapshots"]["message"]["text"], "")

    def test_restored_levels_win_at_the_next_sync(self) -> None:
        import level_sync

        self.app._make_snapshot(today="2026-12-03")
        with patch.object(self.app, "_restart_to_import", return_value={"ok": True, "restarting": True}):
            self.api.restore_snapshot(app_snapshots.snapshot_files()[0].name)
        self.assertTrue((app_data_dir() / backup.PENDING_LEVELS_WIN).is_file())
        self.assertEqual(backup.RESTORED_WINS_FLAG, level_sync.RESTORED_WINS_FLAG)
        # Applied at the next start (in a folder of its own: this app has its files open).
        import tempfile

        start = Path(tempfile.mkdtemp())
        backup.stage_restore(app_snapshots.snapshot_files()[0], start, levels_win=True)
        backup.apply_pending_restore(start)
        self.assertTrue((start / backup.RESTORED_WINS_FLAG).is_file())
        self.assertFalse((start / backup.PENDING_LEVELS_WIN).exists())
        backup.stage_restore(app_snapshots.snapshot_files()[0], start)          # an import: no flag
        self.assertFalse((start / backup.PENDING_LEVELS_WIN).exists())
        local = {"id:1": {"name": "Bloodbath", "mute_at_percent": 60.0}}
        remote = {"id:1": {"name": "Bloodbath", "mute_at_percent": 99.0, "updated_at": 5.0}}
        merged, _d, _s = level_sync.merge_levels(local, None, {}, remote, {}, 100.0)
        self.assertEqual(merged["id:1"]["mute_at_percent"], 99.0)                # an import: the account wins
        merged, _d, _s = level_sync.merge_levels(local, None, {}, remote, {}, 100.0, local_wins=True)
        self.assertEqual(merged["id:1"]["mute_at_percent"], 60.0)                # a snapshot restore: this PC's

    def test_turning_it_on_makes_todays_straight_away(self) -> None:
        with patch.object(self.app, "snapshot_now") as now:
            self.api.set_setting("auto_snapshots", True)
        now.assert_called_once()

    def test_restore_puts_that_day_back_like_importing_a_backup(self) -> None:
        self.app._make_snapshot(today="2026-12-01")
        name = app_snapshots.snapshot_files()[0].name
        with patch.object(self.app, "_restart_to_import", return_value={"ok": True, "restarting": True}) as restart:
            self.assertEqual(self.api.restore_snapshot(name), {"ok": True, "restarting": True})
        restart.assert_called_once()
        self.assertTrue(backup.restore_pending(app_data_dir()))            # applied at the next start
        self.assertFalse(self.api.restore_snapshot("../config.json")["ok"])
        self.assertFalse(self.api.restore_snapshot("GD Quiet snapshot 1999-01-01.gdqbackup")["ok"])


if __name__ == "__main__":
    unittest.main()
