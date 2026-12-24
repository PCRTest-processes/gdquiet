"""Levels and settings history (Settings > Backup > History): a perk for supporters (boosting the GD
Quiet Discord, or given it: GD Quiet's helper says so, the "history" perk).

GD Quiet sends a snapshot of your levels at most once a day, and of your settings (the same ones the
online backup keeps: backup.cloud_settings) when they've changed, at most every few hours. GD Quiet's
helper keeps the newest few of each (cloudflare/src/history.js). Going back:
- settings: the snapshot is put aside and applied the next time GD Quiet starts (like restoring the
  online backup), so nothing changes under a running GD Quiet;
- levels: the levels that snapshot has and this PC doesn't any more (deleted by mistake, or lost) are
  brought back with their numbers. Levels you still have are left as they are, so going back never
  lowers anything; level sync then shares them with your other PCs.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
from copy import deepcopy
from typing import Any

import online_api
from app_helpers import AppPart
from diagnostics import log
from updater import APP_VERSION

HISTORY_URL = f"{online_api.API_BASE}/v1/history/{{kind}}"
UA = f"GDQuiet/{APP_VERSION}"
EVERY_S = {"levels": 24 * 3600, "settings": 6 * 3600}
KINDS = ("levels", "settings")


class HistoryMixin(AppPart):
    _history_failed_at = float("-inf")

    def _history_on(self) -> bool:
        return "history" in (self._discord_status().get("perks") or [])

    def _history_call(self, method: str, url: str, body: Any = None) -> Any:
        token = self.auth.access_token() if self.auth.user_id() and online_api.allowed() else None
        if not token:
            raise RuntimeError("Sign in with Discord first (Settings › Discord account).")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {token}", "User-Agent": UA, **({"Content-Type": "application/json"} if data else {})})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            try:
                said = json.loads(exc.read().decode("utf-8")).get("error")
            except Exception:
                said = None
            raise RuntimeError(str(said or f"GD Quiet's helper said {exc.code}")) from exc

    def _history_snapshot(self, kind: str) -> dict[str, Any]:
        from backup import cloud_settings

        with self.cfg_lock:
            if kind == "levels":
                return {"levels": deepcopy(self.cfg.get("level_profiles") or {})}
            return {"settings": cloud_settings(dict(self.cfg))}

    def _history_tick(self) -> None:
        """Each minute (the community loop): a snapshot of what changed, when it's due."""
        if not self.auth.user_id() or not online_api.allowed() or not self._history_on():
            return
        if time.monotonic() - self._history_failed_at < 600:
            return
        for kind in KINDS:
            with self.cfg_lock:
                done = dict(self.cfg.get("history_sent") or {})
            last = done.get(kind) or {}
            if time.time() - float(last.get("at") or 0) < EVERY_S[kind]:
                continue
            snap = self._history_snapshot(kind)
            fp = hashlib.sha256(json.dumps(snap, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]
            if fp == last.get("fp"):
                continue
            try:
                self._history_call("PUT", HISTORY_URL.format(kind=kind), {"data": snap, "app_version": APP_VERSION})
            except Exception as exc:
                self._history_failed_at = time.monotonic()
                log().info("History: couldn't send the %s snapshot: %s", kind, exc)
                return
            done[kind] = {"at": time.time(), "fp": fp}
            self._set_cfg_quietly("history_sent", done)
            log().info("History: %s snapshot sent", kind)

    def history_list(self) -> dict[str, Any]:
        """Both histories, for the Backup page."""
        out: dict[str, Any] = {"allowed": False, "message": ""}
        if not self.auth.user_id():
            out["message"] = "Sign in with Discord (Settings) to use history."
            return out
        try:
            for kind in KINDS:
                data = self._history_call("GET", HISTORY_URL.format(kind=kind))
                out["allowed"] = bool(data.get("allowed")) or out["allowed"]
                out[kind] = [i for i in data.get("items") or [] if isinstance(i, dict)][:20]
        except Exception as exc:
            out["message"] = str(exc)
        return out

    def history_restore(self, kind: Any, snap_id: Any) -> dict[str, Any]:
        kind, sid = str(kind or ""), str(snap_id or "")
        if kind not in KINDS or len(sid) != 36 or any(c not in "0123456789abcdef-" for c in sid):
            return {"ok": False, "message": "That snapshot wasn't found."}
        try:
            data = (self._history_call("GET", HISTORY_URL.format(kind=kind) + "/" + sid).get("data") or {})
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
        if kind == "settings":
            return self._history_restore_settings(data)
        return self._history_restore_levels(data)

    def _history_restore_settings(self, data: dict[str, Any]) -> dict[str, Any]:
        from backup import PENDING_SETTINGS
        from config import app_data_dir

        settings = data.get("settings")
        if not isinstance(settings, dict) or not settings:
            return {"ok": False, "message": "That snapshot has no settings in it."}
        (app_data_dir() / PENDING_SETTINGS).write_text(json.dumps({"settings": settings, "app_version": "", "saved_at": ""}), encoding="utf-8")
        log().info("History: settings snapshot put aside for the next start")
        return {"ok": True, "message": "Those settings are applied the next time GD Quiet starts. Restart it to use them now."}

    def _history_restore_levels(self, data: dict[str, Any]) -> dict[str, Any]:
        levels = data.get("levels")
        if not isinstance(levels, dict):
            return {"ok": False, "message": "That snapshot has no levels in it."}
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            back = {k: deepcopy(v) for k, v in levels.items() if isinstance(v, dict) and k not in profiles}
            if back:
                profiles.update(back)
                self.cfg["level_profiles"] = profiles
        if not back:
            return {"ok": True, "message": "Every level in that snapshot is still here: nothing to bring back."}
        self._save_cfg()
        try:
            self.level_sync.request_sync()   # (shared with your other PCs too)
        except Exception:
            pass
        log().info("History: brought back %d levels", len(back))
        return {"ok": True, "message": f"Brought back {len(back)} level{'s' if len(back) != 1 else ''}."}
