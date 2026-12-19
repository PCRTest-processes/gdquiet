"""Settings backed up online (Settings > Backup > Online backup), through the Discord
(Supabase) sign-in: one row per user in public.gdquiet_settings_backup (Row Level
Security: each user only reaches their own row).

What's saved is the settings without anything tied to one PC (backup.THIS_PC_KEYS:
sign-ins, passwords, audio devices, IDs) and without the levels, which sync on their own
(level_sync.py). It's saved a little after a change while "Back up my settings online"
is on. Restoring puts the online copy aside and applies it the next time GD Quiet starts
(backup.apply_pending_settings), like importing a backup file, so nothing is changed
under a running GD Quiet; this PC's own settings are kept."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable

import level_sync
from auth import DiscordAuth, supabase_settings
from backup import PENDING_SETTINGS, cloud_settings
from diagnostics import log

TABLE = "gdquiet_settings_backup"
CHECK_EVERY_S = 30.0
SETTLE_S = 45.0          # a change is saved once nothing more has changed for this long
ERROR_BACKOFF_S = 120.0


def fingerprint(settings: dict[str, Any]) -> str:
    return json.dumps(settings, sort_keys=True, default=str)


def fetch(base_url: str, api_key: str, token: str, user_id: str) -> dict[str, Any] | None:
    """The user's online copy: {"settings", "app_version", "saved_at"}, or None."""
    import urllib.parse

    query = urllib.parse.urlencode({"select": "settings,app_version,saved_at", "user_id": f"eq.{user_id}"})
    rows = level_sync._request("GET", f"{base_url}/rest/v1/{TABLE}?{query}", api_key, token)
    if not rows:
        return None
    row = rows[0] or {}
    settings = row.get("settings")
    if not isinstance(settings, dict):
        return None
    return {"settings": settings, "app_version": str(row.get("app_version") or ""), "saved_at": str(row.get("saved_at") or "")}


def push(base_url: str, api_key: str, token: str, user_id: str, settings: dict[str, Any], app_version: str) -> None:
    body = {"user_id": user_id, "settings": settings, "app_version": app_version[:40],
            "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    level_sync._request("POST", f"{base_url}/rest/v1/{TABLE}?on_conflict=user_id", api_key, token, body,
                        prefer="resolution=merge-duplicates,return=minimal")


class SettingsCloud:
    """Saves the settings online in the background, and fetches them to restore."""

    def __init__(self, auth: DiscordAuth, data_dir: Path, get_cfg: Callable[[], dict[str, Any]],
                 app_version: str, clock: Callable[[], float] = time.monotonic) -> None:
        self._auth = auth
        self._data_dir = Path(data_dir)
        self._get_cfg = get_cfg
        self._version = app_version
        self._clock = clock
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._saved_fp = ""          # what's online (as far as this PC knows)
        self._seen_fp = ""           # the settings last looked at, and since when
        self._seen_at = 0.0
        self._failed_at = -1e9
        self._force = False          # Back up now: don't wait for the settings to settle
        self._last_forced = False    # ...and save even over an online copy this PC never saved
        self.status = "idle"         # idle | saving | saved | error | signed_out | off
        self.message = ""
        self.saved_at = 0.0          # when this PC last saved them (wall clock)
        self.online: dict[str, Any] | None = None   # the last online copy fetched (for Restore)
        self.online_checked = False

    # ---- control ----

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="settings-cloud", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def request_save(self) -> None:
        """Save now (Back up now): skips waiting for the settings to settle."""
        with self._lock:
            self._force = True
            self._last_forced = True
            self._saved_fp = ""
        self._wake.set()

    # ---- what the page shows ----

    def to_state(self) -> dict[str, Any]:
        with self._lock:
            online = self.online
            return {
                "status": self.status,
                "message": self.message,
                "saved_at": self.saved_at,
                "online": {"app_version": online.get("app_version", ""), "saved_at": online.get("saved_at", ""),
                           "count": len(online.get("settings") or {})} if online else None,
                "online_checked": self.online_checked,
                "pending": (self._data_dir / PENDING_SETTINGS).is_file(),
            }

    # ---- saving ----

    def _credentials(self) -> tuple[str, str, str, str] | None:
        if not self._auth.signed_in:
            return None
        url, key = supabase_settings()
        token = self._auth.access_token()
        user_id = self._auth.user_id()
        return (url, key, token, user_id) if url and key and token and user_id else None

    def tick(self) -> None:
        """One look: save if the settings changed and have settled (called by the loop)."""
        cfg = self._get_cfg()
        if not cfg.get("cloud_settings_backup", True):
            self.status, self.message = "off", ""
            return
        creds = self._credentials()
        self._follow_account(creds[3] if creds else "")
        if creds is None:
            self.status, self.message = "signed_out", ""
            return
        if not self.online_checked:
            self.refresh_online(creds)
            if not self.online_checked:
                # Couldn't look at the online copy (offline, Supabase down): saving now could
                # replace a copy this PC never saw (a new PC's defaults over the old PC's).
                return
        settings = cloud_settings(cfg)
        fp = fingerprint(settings)
        now = self._clock()
        with self._lock:
            if fp != self._seen_fp:
                # (The first look, at start: those settings aren't a change still being made.)
                self._seen_at = now - SETTLE_S if not self._seen_fp else now
                self._seen_fp = fp
            settled = self._force or now - self._seen_at >= SETTLE_S
            due = fp != self._saved_fp and settled and (self._force or now - self._failed_at >= ERROR_BACKOFF_S)
            self._force = False
        if not due:
            return
        forced = self._last_forced   # (Back up now)
        self._last_forced = False
        if self._saved_fp == "" and self.online and fingerprint(self.online.get("settings") or {}) == fp:
            with self._lock:
                self._saved_fp = fp   # (already what's online)
            self._mark_pc(creds[3])
            self.status = "saved"
            return
        if self.online and not forced and not self._pc_known(creds[3]):
            # A new PC (or a reinstall) with an online copy it never saved: its own settings
            # (often just the defaults) mustn't replace that copy before you can restore it.
            self.status, self.message = "choose", ""
            return
        self.status, self.message = "saving", ""
        try:
            url, key, token, user_id = creds
            push(url, key, token, user_id, settings, self._version)
        except level_sync.SyncError as exc:
            self._failed_at = now
            self.status, self.message = "error", str(exc)
            log().info("Online settings backup: %s", exc)
            return
        self._mark_pc(creds[3])
        with self._lock:
            self._saved_fp = fp
            self.saved_at = time.time()
            self.online = {"settings": settings, "app_version": self._version,
                           "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        self.status, self.message = "saved", ""

    def _follow_account(self, user_id: str) -> None:
        """Signed out, or into another Discord account: what's known about the online copy
        belonged to the other account."""
        with self._lock:
            if user_id == getattr(self, "_user", ""):
                return
            self._user = user_id
            self.online, self.online_checked = None, False
            self._saved_fp = self._seen_fp = ""
            self.saved_at = 0.0

    def _pc_file(self, user_id: str) -> Path:
        return self._data_dir / f"settings_cloud_{''.join(c for c in user_id if c.isalnum())[:12]}.json"

    def _pc_known(self, user_id: str) -> bool:
        """This PC has saved (or restored) this account's online settings before."""
        return self._pc_file(user_id).is_file()

    def _mark_pc(self, user_id: str) -> None:
        try:
            self._pc_file(user_id).write_text(json.dumps({"since": time.time()}), encoding="utf-8")
        except OSError:
            pass

    def refresh_online(self, creds: tuple[str, str, str, str] | None = None) -> dict[str, Any] | None:
        creds = creds or self._credentials()
        if creds is None:
            return None
        try:
            got = fetch(*creds)
        except level_sync.SyncError as exc:
            self.status, self.message = "error", str(exc)
            return None
        with self._lock:
            self.online = got
            self.online_checked = True
        return got

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:   # never let the thread die
                self.status, self.message = "error", str(exc)
            self._wake.wait(CHECK_EVERY_S)
            self._wake.clear()

    # ---- restoring ----

    def stage_restore(self) -> int:
        """Put the online copy aside for the next start. Returns how many settings it has."""
        creds = self._credentials()
        got = self.refresh_online(creds)
        if not got:
            raise level_sync.SyncError("There's no online backup of your settings yet.")
        path = self._data_dir / PENDING_SETTINGS
        path.write_text(json.dumps({"settings": got["settings"], "app_version": got.get("app_version", ""),
                                    "saved_at": got.get("saved_at", "")}), encoding="utf-8")
        if creds:
            # Restored here: from now on this PC saves by itself (a newer GD Quiet adds
            # settings, so after the restart its copy needn't match the online one exactly).
            self._mark_pc(creds[3])
        return len(got["settings"])

    def cancel_restore(self) -> bool:
        path = self._data_dir / PENDING_SETTINGS
        had = path.is_file()
        path.unlink(missing_ok=True)
        return had
