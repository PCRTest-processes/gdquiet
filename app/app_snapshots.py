"""Settings > Backup > Daily snapshots (off until turned on): once a day, a backup of the
settings and stats (the same file as Export backup: backup.py) in GD Quiet's snapshots
folder, the newest SNAPSHOT_KEEP kept. A safety net for a mistake, a bug or a sync that
removed levels: Restore puts that day back, the same way importing a backup does (applied
at the next start, with what was there kept in a "before-restore" folder).

Kept on this PC only, like Export backup's file (sign-ins, passwords and devices aren't in
it, and a restore keeps this PC's own).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import backup
from app_helpers import AppPart
from config import app_data_dir
from diagnostics import log
from updater import APP_VERSION

SNAPSHOT_KEEP = 14
SNAPSHOT_CHECK_S = 600.0          # how often it looks whether today's snapshot is made
SNAPSHOT_RE = re.compile(r"^GD Quiet snapshot (\d{4}-\d{2}-\d{2})\.gdqbackup$")


def snapshot_dir() -> Path:
    return app_data_dir() / "snapshots"


def snapshot_files() -> list[Path]:
    """The snapshots there are, newest first."""
    try:
        found = [p for p in snapshot_dir().iterdir() if SNAPSHOT_RE.match(p.name) and p.is_file()]
    except OSError:
        return []
    return sorted(found, key=lambda p: p.name, reverse=True)


class SnapshotsMixin(AppPart):
    _snapshot_lock = threading.Lock()
    _snapshot_message: dict[str, Any] = {"kind": "", "text": ""}

    def _snapshots_on(self) -> bool:
        with self.cfg_lock:
            return bool(self.cfg.get("auto_snapshots", False))

    def _snapshot_loop(self) -> None:
        while not self._closing:
            if self._snapshots_on():
                self._make_snapshot()
            for _ in range(int(SNAPSHOT_CHECK_S)):
                if self._closing:
                    return
                time.sleep(1.0)

    def _make_snapshot(self, today: str | None = None) -> bool:
        """Today's snapshot, if there isn't one yet. True if one was made."""
        today = today or time.strftime("%Y-%m-%d")
        dest = snapshot_dir() / f"GD Quiet snapshot {today}.gdqbackup"
        if dest.exists() or not self._snapshot_lock.acquire(blocking=False):
            return False
        try:
            snapshot_dir().mkdir(parents=True, exist_ok=True)
            self._backup_flush()   # (what's in memory first, like Export backup)
            with self.cfg_lock:
                cfg = dict(self.cfg)
            part = dest.with_name(dest.name + ".part")
            backup.export_backup(part, cfg, app_data_dir(), APP_VERSION, copy_heart=self.heart_store.backup_to)
            os.replace(part, dest)
            self._snapshot_message = {"kind": "", "text": ""}   # (an earlier failure is over)
            for old in snapshot_files()[SNAPSHOT_KEEP:]:
                try:
                    old.unlink()
                except OSError:
                    pass
            log().info("Snapshot: saved %s", dest.name)
            return True
        except Exception as exc:
            log().warning("Snapshot: couldn't save today's: %s", exc)
            self._snapshot_message = {"kind": "error", "text": f"Couldn't save today's snapshot: {exc}"}
            return False
        finally:
            self._snapshot_lock.release()

    def _snapshots_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        files = snapshot_files()
        return {
            "enabled": bool(cfg.get("auto_snapshots", False)),
            "count": len(files),
            "newest": SNAPSHOT_RE.match(files[0].name)[1] if files else "",
            "keep": SNAPSHOT_KEEP,
            "message": dict(self._snapshot_message),
        }

    def get_snapshots(self) -> dict[str, Any]:
        """The snapshots, with what's in each (read from each file's own summary)."""
        rows = []
        for path in snapshot_files():
            row: dict[str, Any] = {"name": path.name, "date": SNAPSHOT_RE.match(path.name)[1], "size": 0}
            try:
                row["size"] = path.stat().st_size
                info = backup.read_backup(path)
                row["counts"] = info.get("counts") or {}
                row["version"] = info.get("app_version") or ""
            except Exception:
                row["broken"] = True
            rows.append(row)
        with self.cfg_lock:
            cfg = dict(self.cfg)
        return {"snapshots": rows, **self._snapshots_state(cfg)}

    def snapshot_now(self) -> dict[str, Any]:
        """Turning snapshots on makes today's straight away (it also runs daily after)."""
        threading.Thread(target=self._make_snapshot, daemon=True, name="GDQuiet-Snapshot").start()
        return self.get_state()

    def restore_snapshot(self, name: Any) -> dict[str, Any]:
        """Put that day back: like importing a backup (GD Quiet restarts to apply it)."""
        path = next((p for p in snapshot_files() if p.name == name), None) if isinstance(name, str) else None
        if path is None:
            return {"ok": False, "error": "That snapshot isn't there any more."}
        try:
            # This PC's own earlier levels: they win over the account's copy at the next sync
            # (an import from elsewhere defers to the account, as its own text says).
            backup.stage_restore(path, app_data_dir(), levels_win=True)
        except backup.BackupError as exc:
            return {"ok": False, "error": str(exc)}
        except OSError as exc:
            return {"ok": False, "error": f"Couldn't get the snapshot ready: {exc}"}
        log().info("Snapshot: %s ready to restore at the next start", path.name)
        return self._restart_to_import()

    def open_snapshot_folder(self) -> bool:
        try:
            snapshot_dir().mkdir(parents=True, exist_ok=True)
            os.startfile(str(snapshot_dir()))
            return True
        except OSError:
            return False
