"""Settings > Back up and move: export everything to one file, import it on another PC.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

import webview

import backup
from app_helpers import AppPart
from config import app_data_dir
from diagnostics import log
from updater import APP_VERSION, launcher_path, restart_through_launcher

BACKUP_FILE_TYPES = ("GD Quiet backup (*.gdqbackup)", "All files (*.*)")


class BackupMixin(AppPart):
    """Export and import backups. Part of GDQuietWebApp (web_ui.py)."""

    _backup_busy = False
    _backup_pick: str = ""            # the file picked to import, checked (never a path from the page)
    _backup_message: dict[str, Any] | None = None

    def _backup_state(self) -> dict[str, Any]:
        return {
            "busy": self._backup_busy,
            "cloud": self.settings_cloud.to_state(),
            "pending": backup.restore_pending(app_data_dir()),
            "message": self._backup_message,
            "can_restart": launcher_path() is not None,
        }

    def _backup_flush(self) -> None:
        """Everything kept in memory written to disk, so the backup has the latest."""
        self._save_cfg()
        for part in (self.run_stats, self.deaths, self.perf, self.play_time):
            try:
                part.save()
            except Exception as exc:
                log().warning("Couldn't save before the backup: %s", exc)

    def _file_dialog(self, kind: int, file_types: tuple[str, ...] = BACKUP_FILE_TYPES, **kwargs: Any) -> str:
        if self.window is None:
            return ""
        try:
            picked = self.window.create_file_dialog(kind, file_types=file_types, **kwargs)
        except Exception as exc:
            log().warning("File dialog failed: %s", exc)
            return ""
        if isinstance(picked, (list, tuple)):
            picked = picked[0] if picked else ""
        return str(picked or "")

    def export_backup(self) -> dict[str, Any]:
        if self._backup_busy:
            return {"ok": False, "error": "A backup is already being made."}
        dest = self._file_dialog(webview.SAVE_DIALOG, save_filename=backup.default_name())
        if not dest:
            return {"ok": False, "cancelled": True}
        path = Path(dest)
        if path.suffix.lower() != backup.EXTENSION:
            path = path.with_name(path.name + backup.EXTENSION)
        self._backup_busy = True
        try:
            self._backup_flush()
            with self.cfg_lock:
                cfg = dict(self.cfg)
            manifest = backup.export_backup(path, cfg, app_data_dir(), APP_VERSION, copy_heart=self.heart_store.backup_to)
        except Exception as exc:
            log().warning("Backup failed: %s", exc)
            self._backup_message = {"kind": "error", "text": f"Couldn't save the backup: {exc}"}
            return {"ok": False, "error": self._backup_message["text"]}
        finally:
            self._backup_busy = False
        log().info("Backup saved (%s levels)", manifest["counts"]["levels"])
        self._backup_message = {"kind": "ok", "text": f"Saved {path.name}.", "counts": manifest["counts"]}
        return {"ok": True, "name": path.name, "counts": manifest["counts"], "note": backup.damaged_note(manifest)}

    def pick_backup_to_import(self) -> dict[str, Any]:
        """Pick a backup file and say what's in it. Nothing changes until it's confirmed."""
        picked = self._file_dialog(webview.OPEN_DIALOG)
        if not picked:
            return {"ok": False, "cancelled": True}
        try:
            info = backup.read_backup(Path(picked))
        except backup.BackupError as exc:
            self._backup_pick = ""
            return {"ok": False, "error": str(exc)}
        self._backup_pick = picked
        return {"ok": True, "name": Path(picked).name, **info, "note": backup.damaged_note(info)}

    def confirm_backup_import(self) -> dict[str, Any]:
        """Put the picked backup aside and restart GD Quiet to apply it."""
        picked, self._backup_pick = self._backup_pick, ""
        if not picked:
            return {"ok": False, "error": "Pick the backup file again."}
        try:
            backup.stage_restore(Path(picked), app_data_dir())
        except backup.BackupError as exc:
            return {"ok": False, "error": str(exc)}
        except OSError as exc:
            return {"ok": False, "error": f"Couldn't get the backup ready: {exc}"}
        log().info("Backup ready to import at the next start")
        return self._restart_to_import()

    def _restart_to_import(self) -> dict[str, Any]:
        """A backup is put aside (backup.stage_restore): restart GD Quiet to apply it."""
        launcher = launcher_path()
        if launcher is None:
            self._backup_message = {"kind": "pending", "text": "Close GD Quiet and open it again to finish importing."}
            return {"ok": True, "restarting": False}
        try:
            restart_through_launcher(launcher, os.getpid())
        except Exception as exc:
            log().warning("Couldn't restart to import the backup: %s", exc)
            self._backup_message = {"kind": "pending", "text": "Close GD Quiet and open it again to finish importing."}
            return {"ok": True, "restarting": False}
        threading.Timer(0.3, self._exit_for_update).start()
        return {"ok": True, "restarting": True}

    def cancel_backup_import(self) -> dict[str, Any]:
        backup.cancel_restore(app_data_dir())
        self._backup_message = {"kind": "ok", "text": "The import was cancelled. Nothing changed."}
        return {"ok": True}

    def get_backup_state(self) -> dict[str, Any]:
        return self._backup_state()

    # ---- Online backup (settings_cloud.py) ----

    def cloud_backup_now(self) -> dict[str, Any]:
        self.settings_cloud.request_save()
        return {"ok": True}

    def cloud_restore(self) -> dict[str, Any]:
        """Restore: the online settings are put aside, and GD Quiet restarts to put them in."""
        try:
            count = self.settings_cloud.stage_restore()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        log().info("Online settings (%d) ready to restore at the next start", count)
        launcher = launcher_path()
        if launcher is None:
            self._backup_message = {"kind": "pending", "text": "Close GD Quiet and open it again to finish restoring."}
            return {"ok": True, "restarting": False}
        try:
            restart_through_launcher(launcher, os.getpid())
        except Exception as exc:
            log().warning("Couldn't restart to restore the settings: %s", exc)
            self._backup_message = {"kind": "pending", "text": "Close GD Quiet and open it again to finish restoring."}
            return {"ok": True, "restarting": False}
        threading.Timer(0.3, self._exit_for_update).start()
        return {"ok": True, "restarting": True}

    def cloud_restore_cancel(self) -> dict[str, Any]:
        self.settings_cloud.cancel_restore()
        self._backup_message = {"kind": "ok", "text": "The restore was cancelled. Nothing changed."}
        return {"ok": True}

    def cloud_check(self) -> dict[str, Any]:
        """Look for the online copy again (the panel's first look, and after signing in)."""
        threading.Thread(target=self.settings_cloud.refresh_online, daemon=True).start()
        return {"ok": True}
