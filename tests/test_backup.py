"""Settings > Back up and move: export to one file, import at the next start."""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import backup  # noqa: E402
from heart_rate import HeartRateStore  # noqa: E402


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


class Folders(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.old_pc = base / "old"
        self.new_pc = base / "new"
        self.old_pc.mkdir()
        self.new_pc.mkdir()
        self.file = base / "b.gdqbackup"

    def make_old_pc(self) -> dict:
        cfg = {"mute_at_percent": 42.0, "level_profiles": {"id:1": {"name": "Bloodbath (1)", "threshold": 60}},
               "rules": [{"id": "r1"}], "goals": [{"id": "g1"}],
               "obs_ws_password_enc": "OLD-SECRET", "deck_token": "old-token", "recording_output_id": "{old-device}",
               "start_with_windows": True}
        write_json(self.old_pc / "runs.json", {"levels": {"id:1": {"name": "Bloodbath", "runs": [[0, 40], [0, 55], [30, 100]]}}})
        write_json(self.old_pc / "deaths.json", {"levels": {}})
        store = HeartRateStore(self.old_pc / "heart_rate.db")
        store.add_sample(1.5, 120, "id:1", 20.0, True)
        store.add_attempt("id:1", "Bloodbath", 1.0, 2.0, 0.0, 40.0, True, False)
        self.addCleanup(store.close)
        self.store = store
        return cfg


class ExportImportTests(Folders):
    def test_round_trip_keeps_this_pcs_own_settings(self) -> None:
        cfg = self.make_old_pc()
        manifest = backup.export_backup(self.file, cfg, self.old_pc, "7.5.0", copy_heart=self.store.backup_to)
        self.assertEqual(manifest["counts"], {"levels": 1, "rules": 1, "goals": 1, "runs": 3, "heart_attempts": 1})
        with zipfile.ZipFile(self.file) as z:
            exported = json.loads(z.read("config.json"))
        for key in ("obs_ws_password_enc", "deck_token", "recording_output_id", "start_with_windows"):
            self.assertNotIn(key, exported)   # never leaves this PC

        info = backup.read_backup(self.file)
        self.assertEqual(info["app_version"], "7.5.0")
        self.assertEqual(info["counts"]["runs"], 3)
        self.assertTrue(info["has_heart"])

        write_json(self.new_pc / "config.json", {"mute_at_percent": 50.0, "obs_ws_password_enc": "NEW-SECRET",
                                                 "recording_output_id": "{new-device}", "level_profiles": {}})
        write_json(self.new_pc / "runs.json", {"levels": {"id:9": {"name": "Other", "runs": [[0, 1]]}}})
        (self.new_pc / "heart_rate.db-wal").write_bytes(b"old journal")
        sync_state = self.new_pc / "level_sync_abc.json"
        write_json(sync_state, {"baseline": {"id:9": {}}})
        backup.stage_restore(self.file, self.new_pc)
        self.assertTrue(backup.restore_pending(self.new_pc))

        self.assertTrue(backup.apply_pending_restore(self.new_pc))
        self.assertFalse(backup.restore_pending(self.new_pc))
        new_cfg = json.loads((self.new_pc / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(new_cfg["mute_at_percent"], 42.0)
        self.assertIn("id:1", new_cfg["level_profiles"])
        self.assertEqual(new_cfg["obs_ws_password_enc"], "NEW-SECRET")       # this PC's own
        self.assertEqual(new_cfg["recording_output_id"], "{new-device}")
        self.assertNotIn("deck_token", new_cfg)                               # the old PC's isn't brought over
        runs = json.loads((self.new_pc / "runs.json").read_text(encoding="utf-8"))
        self.assertEqual(list(runs["levels"]), ["id:1"])
        self.assertFalse((self.new_pc / "heart_rate.db-wal").exists())        # the old journal can't be replayed
        db = sqlite3.connect(self.new_pc / "heart_rate.db")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 1)
        db.close()
        # Level sync starts over (a first sync), so levels missing here aren't deleted online.
        self.assertFalse(sync_state.exists())
        # What was here before is kept.
        safety = [p for p in self.new_pc.glob("before-restore-*") if p.is_dir()]
        self.assertEqual(len(safety), 1)
        self.assertEqual(json.loads((safety[0] / "config.json").read_text(encoding="utf-8"))["mute_at_percent"], 50.0)
        self.assertIn("id:9", (safety[0] / "runs.json").read_text(encoding="utf-8"))

    def test_nothing_pending_changes_nothing(self) -> None:
        self.assertFalse(backup.apply_pending_restore(self.new_pc))
        self.assertEqual(list(self.new_pc.iterdir()), [])

    def test_cancel(self) -> None:
        cfg = self.make_old_pc()
        backup.export_backup(self.file, cfg, self.old_pc, "7.5.0")
        backup.stage_restore(self.file, self.new_pc)
        self.assertTrue(backup.cancel_restore(self.new_pc))
        self.assertFalse(backup.apply_pending_restore(self.new_pc))

    def test_bad_files_are_refused_with_a_reason(self) -> None:
        cases = {}
        cases["not a zip"] = b"hello"
        for name, members in {
            "no manifest": {"config.json": "{}"},
            "wrong format": {"manifest.json": json.dumps({"format": "other", "version": 1}), "config.json": "{}"},
            "newer": {"manifest.json": json.dumps({"format": backup.FORMAT, "version": 99}), "config.json": "{}"},
            "bad config": {"manifest.json": json.dumps({"format": backup.FORMAT, "version": 1}), "config.json": "[1]"},
            "bad heart": {"manifest.json": json.dumps({"format": backup.FORMAT, "version": 1}), "config.json": "{}",
                          "heart_rate.db": "not sqlite at all"},
        }.items():
            path = Path(self._tmp.name) / f"{name}.zip"
            with zipfile.ZipFile(path, "w") as z:
                for member, text in members.items():
                    z.writestr(member, text)
            cases[name] = path.read_bytes()
        for name, data in cases.items():
            self.file.write_bytes(data)
            with self.assertRaises(backup.BackupError, msg=name) as ctx:
                backup.read_backup(self.file)
            self.assertTrue(str(ctx.exception), name)
        # Only its runs damaged: the rest can be used, and it says so (test_bug_hunt_app.py).
        with zipfile.ZipFile(self.file, "w") as z:
            z.writestr("manifest.json", json.dumps({"format": backup.FORMAT, "version": 1}))
            z.writestr("config.json", "{}")
            z.writestr("runs.json", "nope")
        self.assertEqual(backup.read_backup(self.file)["damaged"], ["runs.json"])
        if True:   # and a pending one that turns out bad is set aside, changing nothing
            (self.new_pc / backup.PENDING).write_bytes(b"garbage")
            write_json(self.new_pc / "config.json", {"a": 1})
            self.assertFalse(backup.apply_pending_restore(self.new_pc))
            self.assertEqual(json.loads((self.new_pc / "config.json").read_text(encoding="utf-8")), {"a": 1})
            self.assertTrue((self.new_pc / (backup.PENDING + ".failed")).exists())

    def test_other_files_in_the_zip_are_never_written(self) -> None:
        cfg = self.make_old_pc()
        backup.export_backup(self.file, cfg, self.old_pc, "7.5.0")
        with zipfile.ZipFile(self.file, "a") as z:
            z.writestr("../../evil.txt", "x")
            z.writestr("session.bin", "x")
        backup.stage_restore(self.file, self.new_pc)
        backup.apply_pending_restore(self.new_pc)
        self.assertFalse((self.new_pc / "session.bin").exists())
        self.assertFalse((Path(self._tmp.name) / "evil.txt").exists())

    def test_only_the_newest_safety_copies_are_kept(self) -> None:
        for i in range(5):
            (self.new_pc / f"before-restore-2026010{i}-000000").mkdir()
        backup._prune_safety_copies(self.new_pc)
        self.assertEqual(sorted(p.name for p in self.new_pc.glob("before-restore-*")),
                         [f"before-restore-2026010{i}-000000" for i in (2, 3, 4)])


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, self.done = make_app()
        self.addCleanup(self.done)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def dialog(self, answer):
        class Window:
            def create_file_dialog(self, kind, **kwargs):
                return answer

            def destroy(self):
                pass
        self.app.window = Window()

    def test_export_then_import_through_the_app(self) -> None:
        import app_backup

        self.app.cfg["mute_at_percent"] = 33.0
        for lv in self.app.run_stats.levels():   # (the test folder is shared: no runs from other tests)
            self.app.run_stats.reset(lv["key"])
        self.app.run_stats.add("id:5", "Level", 0.0, 50.0)
        self.dialog(str(self.dir / "mine"))   # no extension typed: one is added
        res = self.app.export_backup()
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["name"], "mine.gdqbackup")
        self.assertEqual(res["counts"]["runs"], 1)   # the run still in memory was saved first

        self.dialog((str(self.dir / "mine.gdqbackup"),))
        res = self.app.pick_backup_to_import()
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["counts"]["runs"], 1)
        with patch.object(app_backup, "launcher_path", return_value=None):
            res = self.app.confirm_backup_import()
        self.assertEqual(res, {"ok": True, "restarting": False})
        self.assertTrue(self.app.get_state(False, True)["backup"]["pending"])
        self.assertEqual(self.app.confirm_backup_import()["ok"], False)   # the pick is used once
        self.app.cancel_backup_import()
        self.assertFalse(self.app.get_state(False, True)["backup"]["pending"])

    def test_a_cancelled_dialog_does_nothing(self) -> None:
        self.dialog(None)
        self.assertEqual(self.app.export_backup(), {"ok": False, "cancelled": True})
        self.assertEqual(self.app.pick_backup_to_import(), {"ok": False, "cancelled": True})

    def test_a_bad_file_is_refused(self) -> None:
        bad = self.dir / "x.gdqbackup"
        bad.write_bytes(b"nope")
        self.dialog(str(bad))
        res = self.app.pick_backup_to_import()
        self.assertFalse(res["ok"])
        self.assertIn("isn't a GD Quiet backup", res["error"])
        self.assertFalse(self.app.confirm_backup_import()["ok"])

    def test_restarts_through_the_launcher(self) -> None:
        import app_backup

        self.dialog(str(self.dir / "b.gdqbackup"))
        self.app.export_backup()
        self.app.pick_backup_to_import()
        with patch.object(app_backup, "launcher_path", return_value=Path("GDQuiet.exe")), \
                patch.object(app_backup, "restart_through_launcher") as restart, \
                patch.object(app_backup.threading, "Timer") as timer:
            res = self.app.confirm_backup_import()
        self.assertEqual(res, {"ok": True, "restarting": True})
        restart.assert_called_once()
        timer.assert_called_once()


class SafetyCopyTests(unittest.TestCase):
    def test_8_both_restores_at_one_start_keep_the_settings_from_before(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        (tmp / "config.json").write_text(json.dumps({"mute_at_percent": 50}), encoding="utf-8")
        (tmp / backup.PENDING_SETTINGS).write_text(json.dumps({"settings": {"mute_at_percent": 33}}), encoding="utf-8")
        self.assertTrue(backup.apply_pending_settings(tmp))
        copies = [p for p in tmp.iterdir() if p.is_dir() and p.name.startswith("before-restore-")]
        self.assertEqual(len(copies), 1)
        self.assertTrue(copies[0].name.endswith("-online"))   # (not the folder a file import uses in the same second)
        self.assertEqual(json.loads((copies[0] / "config.json").read_text(encoding="utf-8")), {"mute_at_percent": 50})


if __name__ == "__main__":
    unittest.main()
