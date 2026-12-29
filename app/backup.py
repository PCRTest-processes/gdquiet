"""Back up GD Quiet's settings and stats to one file, and bring them back (Settings).

A backup is a zip (".gdqbackup") holding:

    manifest.json     what it is, when and which GD Quiet made it, and counts
    config.json       settings, levels, rules, goals... without anything tied to
                      this PC or this Windows account (THIS_PC_KEYS)
    runs.json         Levels > Runs
    deaths.json       Levels > Where you die
    performance.json  Processing (FPS and lag)
    play_time.json    when Geometry Dash was open (the Overview's play time, GD Replay)
    heart_rate.db     Heart rate history (a consistent copy of the SQLite file)

Importing never writes over files GD Quiet has open: the checked backup is put
aside (PENDING) and applied the next time GD Quiet starts, before anything is
loaded. The files it replaces are copied to a "before-restore-<time>" folder
first, so an import can be undone by hand.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Callable

FORMAT = "gdquiet-backup"
VERSION = 1
EXTENSION = ".gdqbackup"
PENDING = "restore-pending.gdqbackup"
# A snapshot restore (app_snapshots.py): its levels win over the account's copy at the next
# sync. PENDING_LEVELS_WIN goes with the pending backup; once applied it becomes
# level_sync.RESTORED_WINS_FLAG (the same name, kept here so this file imports nothing).
PENDING_LEVELS_WIN = "restore-pending.levels-win"
RESTORED_WINS_FLAG = "level_sync_restored_wins.flag"
KEEP_SAFETY_COPIES = 3

JSON_FILES = ("runs.json", "deaths.json", "performance.json", "play_time.json")
HEART_DB = "heart_rate.db"
MAX_BYTES = {
    "manifest.json": 64 * 1024,
    "config.json": 32 * 1024 * 1024,
    "runs.json": 64 * 1024 * 1024,
    "deaths.json": 16 * 1024 * 1024,
    "performance.json": 16 * 1024 * 1024,
    "play_time.json": 4 * 1024 * 1024,
    HEART_DB: 1024 * 1024 * 1024,
}
MAX_FILE_BYTES = sum(MAX_BYTES.values()) + 1024 * 1024

# Settings that belong to this PC or this Windows account: encrypted sign-ins and
# passwords (they only open on the Windows account that saved them), audio devices,
# IDs made for this PC, and the Windows startup entry. Left out of a backup, and
# kept from this PC when one is imported.
THIS_PC_KEYS = (
    "custom_sounds",   # (the sound files themselves stay in this PC's GD Quiet folder)
    "remote_enabled", "remote_token", "remote_port",   # (the phone remote: this PC's network)
    "pulsoid_token_enc", "heart_widget_url_enc", "heart_widget_host", "rules_webhook_enc", "deck_token",
    # The Tracker add-on's (here too, for while it isn't installed): its sign-in, and which sheet it is.
    "google_refresh_enc", "tracker_google_scope", "tracker_sheet_id", "tracker_sheet_title", "tracker_tab", "tracker_memory", "tracker_last_sync",
    "heart_online_id", "heart_online_key_enc", "obs_ws_password_enc",
    "stats_install_id", "recording_output_id", "recording_output_renamed", "recording_output_history",
    "routed_apps_history", "start_with_windows", "heart_ble_address", "heart_ble_name",
    "discord_app_id", "discord_app_secret_enc", "discord_app_tokens_enc", "discord_deafen_mode",
    "addons_moved", "beta_updates", "leaderboard_to_save",
    # GD Quiet Watcher is agreed to on each PC: never turned on by a backup or another PC's settings.
    "background_on", "background_terms", "background_agreed_at", "background_autostart", "background_popup", "background_last", "background_added",
    "background_paused_until", "background_runs", "background_numbers", "background_time", "background_open", "background_coins",
    "background_messages", "background_messages_key_enc", "friend_inbox", "inbox_had",   # (friends' messages stay on this PC)
    "popup_screen", "popup_at", "popup_size",   # (this PC's screens)
    # ... and so are the additional terms: someone else's settings never agree to them for you.
    "terms_agreed",
)


# Settings > Backup > Online backup (settings_cloud.py): the settings without this PC's
# own (above) and without the levels, which sync on their own (level_sync.py).
CLOUD_LEAVE_OUT = frozenset(THIS_PC_KEYS) | {"level_profiles"}
PENDING_SETTINGS = "settings-restore-pending.json"


def cloud_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in cfg.items() if k not in CLOUD_LEAVE_OUT}


def apply_pending_settings(data_dir: Path, log: Callable[[str], None] = lambda _m: None) -> bool:
    """At startup, before anything is loaded: put in the online settings Restore set aside.
    This PC's own settings and its levels are kept; config.json is copied first."""
    pending = data_dir / PENDING_SETTINGS
    if not pending.is_file():
        return False
    try:
        data = json.loads(pending.read_text(encoding="utf-8"))
        settings = data.get("settings") if isinstance(data, dict) else None
        if not isinstance(settings, dict) or not settings:
            raise ValueError("no settings in it")
        current: dict[str, Any] = {}
        path = data_dir / "config.json"
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                current = loaded
            # Its own folder: a backup file imported at the same start makes "before-restore-<time>"
            # in the same second, and copied the already-merged settings over this one.
            safety = data_dir / time.strftime("before-restore-%Y%m%d-%H%M%S-online")
            safety.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, safety / "config.json")
        merged = dict(current)
        merged.update({k: v for k, v in settings.items() if isinstance(k, str) and k not in CLOUD_LEAVE_OUT})
        _write_atomic(path, json.dumps(merged, indent=2, allow_nan=False).encode("utf-8"))
        log(f"Restored {len(settings)} settings from the online backup")
    except Exception as exc:
        log(f"Online settings not restored: {exc}")
        pending.replace(pending.with_name(pending.name + ".failed"))
        return False
    pending.unlink(missing_ok=True)
    _prune_safety_copies(data_dir)
    return True


class BackupError(ValueError):
    """A file that isn't a GD Quiet backup, or a damaged one. The message is for players."""


def default_name(today: str | None = None) -> str:
    return f"GD Quiet backup {today or time.strftime('%Y-%m-%d')}{EXTENSION}"


def shareable_config(cfg: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in cfg.items() if k not in THIS_PC_KEYS}


def _counts(cfg: dict[str, Any], runs: Any, heart_attempts: int | None) -> dict[str, Any]:
    levels = cfg.get("level_profiles")
    run_levels = runs.get("levels") if isinstance(runs, dict) else None
    return {
        "levels": len(levels) if isinstance(levels, dict) else 0,
        "rules": len(cfg.get("rules") or []) if isinstance(cfg.get("rules"), list) else 0,
        "goals": len(cfg.get("goals") or []) if isinstance(cfg.get("goals"), list) else 0,
        "runs": sum(len(v.get("runs") or []) for v in run_levels.values() if isinstance(v, dict))
        if isinstance(run_levels, dict) else 0,
        "heart_attempts": heart_attempts,
    }


def export_backup(dest: Path, cfg: dict[str, Any], data_dir: Path, app_version: str,
                  copy_heart: Callable[[Path], None] | None = None) -> dict[str, Any]:
    """Write a backup to `dest`. `copy_heart(path)` writes a consistent copy of the
    heart-rate database there (the app's open store); without it, the file is copied.
    Returns the manifest."""
    dest = Path(dest)
    config = shareable_config(cfg)
    runs: Any = None
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)
        heart_copy = tmp / HEART_DB
        heart_attempts: int | None = None
        try:
            if copy_heart is not None:
                copy_heart(heart_copy)
            elif (data_dir / HEART_DB).is_file():
                _sqlite_copy(data_dir / HEART_DB, heart_copy)
            if heart_copy.is_file():
                heart_attempts = _heart_attempts(heart_copy)
        except Exception:
            heart_copy.unlink(missing_ok=True)   # no heart rate in this backup rather than none at all
            heart_attempts = None
        files = ["config.json"]
        damaged = []   # can't be read (and couldn't be from the backup either): left out, and said so
        for name in JSON_FILES:
            if (data_dir / name).is_file():
                (files if _readable(data_dir / name) else damaged).append(name)
        if heart_copy.is_file():
            files.append(HEART_DB)
        try:
            runs = json.loads((data_dir / "runs.json").read_text(encoding="utf-8"))
        except Exception:
            runs = None
        manifest = {
            "format": FORMAT, "version": VERSION, "app_version": app_version,
            "created": int(time.time()), "files": files, "counts": _counts(config, runs, heart_attempts),
        }
        if damaged:
            manifest["damaged"] = damaged
        part = dest.with_name(dest.name + ".part")
        with zipfile.ZipFile(part, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest, indent=1))
            z.writestr("config.json", json.dumps(config, indent=1, allow_nan=False))
            for name in JSON_FILES:
                if name in files:
                    z.write(data_dir / name, name)
            if HEART_DB in files:
                z.write(heart_copy, HEART_DB)
        part.replace(dest)
    return manifest


def _readable(path: Path) -> bool:
    try:
        return isinstance(json.loads(path.read_text(encoding="utf-8")), dict)
    except Exception:
        return False


def damaged_note(info: dict[str, Any]) -> str:
    """What to say about a backup's parts that couldn't be read, or ""."""
    names = {"runs.json": "your runs", "deaths.json": "your deaths", "performance.json": "the performance history", "play_time.json": "your play time"}
    parts = [names.get(n, n) for n in info.get("damaged") or []]
    if not parts:
        return ""
    return f"Not in it, because the file on this PC is damaged: {', '.join(parts)}."


def _damaged_parts(z: zipfile.ZipFile, manifest: Any) -> list[str]:
    """The parts of a backup that can't be read, or were left out because of that."""
    said = manifest.get("damaged") if isinstance(manifest, dict) else None
    names = set(z.namelist())
    return [name for name in JSON_FILES if (isinstance(said, list) and name in said)
            or (name in names and not isinstance(_json_member(z, name), dict))]


def _sqlite_copy(src: Path, dest: Path) -> None:
    a = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=5.0)
    try:
        b = sqlite3.connect(str(dest))
        try:
            a.backup(b)
        finally:
            b.close()
    finally:
        a.close()


def _heart_attempts(path: Path) -> int | None:
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return int(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0])
    except sqlite3.Error:
        return None
    finally:
        db.close()


def read_backup(path: Path) -> dict[str, Any]:
    """Check a backup file and say what's in it. Raises BackupError if it can't be used."""
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError:
        raise BackupError("That file can't be opened.") from None
    if size > MAX_FILE_BYTES:
        raise BackupError("That file is too big to be a GD Quiet backup.")
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise BackupError("That isn't a GD Quiet backup file.") from None
    with z:
        names = {i.filename: i for i in z.infolist()}
        if "manifest.json" not in names or "config.json" not in names:
            raise BackupError("That isn't a GD Quiet backup file.")
        for name, info in names.items():
            if name in MAX_BYTES and info.file_size > MAX_BYTES[name]:
                raise BackupError("That backup is damaged (a part of it is far too big).")
        manifest = _json_member(z, "manifest.json")
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
            raise BackupError("That isn't a GD Quiet backup file.")
        if not isinstance(manifest.get("version"), int) or manifest["version"] > VERSION:
            raise BackupError("That backup was made by a newer GD Quiet. Update GD Quiet, then import it.")
        config = _json_member(z, "config.json")
        if not isinstance(config, dict):
            raise BackupError("That backup is damaged (its settings can't be read).")
        # A damaged runs, deaths or performance file: the rest can still be used (this PC
        # keeps its own copy of that one). The whole backup was refused.
        damaged = _damaged_parts(z, manifest)
        runs = _json_member(z, "runs.json") if "runs.json" in names and "runs.json" not in damaged else None
        heart = None
        if HEART_DB in names:
            with z.open(HEART_DB) as f:
                if f.read(16) != b"SQLite format 3\x00":
                    raise BackupError("That backup is damaged (its heart-rate history can't be read).")
            heart = manifest.get("counts", {}).get("heart_attempts") if isinstance(manifest.get("counts"), dict) else None
    counts = _counts(config, runs, heart if isinstance(heart, int) else None)
    created = manifest.get("created")
    return {
        "app_version": str(manifest.get("app_version") or "")[:20],
        "created": int(created) if isinstance(created, (int, float)) and not isinstance(created, bool) else None,
        "counts": counts,
        "has_heart": HEART_DB in names,
        "has_runs": "runs.json" in names and "runs.json" not in damaged,
        "damaged": damaged,
    }


def _json_member(z: zipfile.ZipFile, name: str) -> Any:
    try:
        with z.open(name) as f:
            raw = f.read(MAX_BYTES[name] + 1)
        if len(raw) > MAX_BYTES[name]:
            raise BackupError("That backup is damaged (a part of it is far too big).")
        return json.loads(raw.decode("utf-8"))
    except BackupError:
        raise
    except Exception:
        return None


def stage_restore(path: Path, data_dir: Path, levels_win: bool = False) -> dict[str, Any]:
    """Check the backup and put it aside to be applied when GD Quiet next starts.
    `levels_win`: its levels win over the account's copy at the next level sync."""
    info = read_backup(path)
    target = data_dir / PENDING
    part = target.with_name(target.name + ".part")
    shutil.copyfile(path, part)
    part.replace(target)
    flag = data_dir / PENDING_LEVELS_WIN
    if levels_win:
        flag.write_text("1", encoding="utf-8")
    else:
        flag.unlink(missing_ok=True)
    return info


def cancel_restore(data_dir: Path) -> bool:
    (data_dir / PENDING_LEVELS_WIN).unlink(missing_ok=True)
    try:
        (data_dir / PENDING).unlink()
        return True
    except FileNotFoundError:
        return False


def restore_pending(data_dir: Path) -> bool:
    return (data_dir / PENDING).is_file()


def apply_pending_restore(data_dir: Path, log: Callable[[str], None] = lambda _m: None) -> bool:
    """At startup, before anything is loaded: apply a backup put aside by stage_restore.

    Returns True if one was applied. A backup that turns out to be unusable is
    renamed (".failed") and nothing is changed. Online settings set aside by Restore
    (apply_pending_settings) go in first."""
    apply_pending_settings(data_dir, log)
    pending = data_dir / PENDING
    if not pending.is_file():
        return False
    try:
        read_backup(pending)
    except BackupError as exc:
        log(f"Backup not imported: {exc}")
        pending.replace(pending.with_name(pending.name + ".failed"))
        return False
    safety = data_dir / time.strftime("before-restore-%Y%m%d-%H%M%S")
    safety.mkdir(parents=True, exist_ok=True)
    current_cfg: dict[str, Any] = {}
    for name in ("config.json", *JSON_FILES, HEART_DB, HEART_DB + "-wal", HEART_DB + "-shm"):
        src = data_dir / name
        if src.is_file():
            shutil.copy2(src, safety / name)
    try:
        loaded = json.loads((data_dir / "config.json").read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            current_cfg = loaded
    except Exception:
        pass
    with zipfile.ZipFile(pending) as z:
        names = set(z.namelist())
        cfg = _json_member(z, "config.json")
        merged = {k: v for k, v in cfg.items() if k not in THIS_PC_KEYS}
        for key in THIS_PC_KEYS:
            if key in current_cfg:
                merged[key] = current_cfg[key]
        _write_atomic(data_dir / "config.json", json.dumps(merged, indent=2, allow_nan=False).encode("utf-8"))
        damaged = _damaged_parts(z, _json_member(z, "manifest.json"))
        for name in JSON_FILES:
            if name in damaged:
                continue   # can't be read: this PC's own stays
            if name in names:
                with z.open(name) as f:
                    _write_atomic(data_dir / name, f.read())
            else:
                (data_dir / name).unlink(missing_ok=True)   # the backup had none: start empty, like the PC it came from
        if HEART_DB in names:
            part = data_dir / (HEART_DB + ".part")
            with z.open(HEART_DB) as f, open(part, "wb") as out:
                shutil.copyfileobj(f, out, 1024 * 1024)
            for extra in (HEART_DB + "-wal", HEART_DB + "-shm"):
                (data_dir / extra).unlink(missing_ok=True)   # the old database's journal must not be applied to the new one
            part.replace(data_dir / HEART_DB)
    # Level sync remembers which levels it last saw. Levels the backup doesn't have
    # would look deleted on this PC and be deleted from the account too: forgetting
    # it makes the next sync a first one (the account's copy of a level wins, levels
    # only in the backup are added, nothing is deleted).
    for state in data_dir.glob("level_sync_*.json"):
        state.unlink(missing_ok=True)
    # A snapshot of this PC: its levels win at that first sync instead (they were what the
    # player had; the account may hold the very change being undone).
    wins = data_dir / PENDING_LEVELS_WIN
    if wins.is_file():
        wins.replace(data_dir / RESTORED_WINS_FLAG)
    pending.unlink(missing_ok=True)
    _prune_safety_copies(data_dir)
    log(f"Backup imported; the files it replaced are in {safety.name}")
    return True


def _write_atomic(path: Path, data: bytes) -> None:
    part = path.with_name(path.name + ".part")
    part.write_bytes(data)
    part.replace(path)


def _prune_safety_copies(data_dir: Path) -> None:
    old = sorted((p for p in data_dir.glob("before-restore-*") if p.is_dir()), key=lambda p: p.name)
    for folder in old[:-KEEP_SAFETY_COPIES]:
        shutil.rmtree(folder, ignore_errors=True)
