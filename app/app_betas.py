"""Beta packs in the app: finding them with the update check, downloading them, and
Settings > Beta updates (only with beta updates on).

A beta that has a pack is installed as the newest stable GD Quiet plus the pack (see
beta_overlay.py and beta_packs.py), not as a whole new app:

- The update check finds a newer beta with a pack for the stable version that's running:
  the pack is downloaded in the background and used the next time GD Quiet opens (or
  now, with Install update, which restarts GD Quiet).
- A pack for another stable version: Install update downloads it, then restarts through
  the launcher asking for exactly that stable version, so both are in place together.
- A beta without a pack (its build couldn't make one) installs as a whole app, as before.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from typing import Any

import beta_overlay
import beta_packs
import online_api
from app_helpers import AppPart
from diagnostics import log
from updater import (APP_VERSION, RELEASES_LIST_API_URL, is_newer_version, is_prerelease_version, launcher_path,
                     restart_through_launcher)

BETA_LIST_FRESH_S = 600
BETA_LIST_SHOWN = 8
# The helper's list with today's download links (links=2): without it, links are in an
# older form that a beta pack's address check (beta_packs.DOWNLOAD_PREFIX) turns down.
HELPER_RELEASES_URL = online_api.RELEASES_URL + "&links=2"


def fetch_release_list(timeout_s: float = 10.0) -> list[Any] | None:
    """The release list for beta packs: from GD Quiet's helper, else from GitHub."""
    if online_api.enabled():
        try:
            data = online_api.get_json(HELPER_RELEASES_URL, f"GDQuiet/{APP_VERSION}")
            if isinstance(data, list):
                return data
        except Exception:
            pass
    req = urllib.request.Request(RELEASES_LIST_API_URL, headers={
        "Accept": "application/vnd.github+json", "User-Agent": f"GDQuiet/{APP_VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return data if isinstance(data, list) else None


class BetasMixin(AppPart):
    """Beta packs and Settings > Beta updates. Part of GDQuietWebApp (web_ui.py)."""

    # ---- with the update check ----

    def _beta_pack_for(self, info: Any) -> bool:
        """After an update check with betas on: the newer beta's pack, if it has one (and
        downloaded straight away when it's for the stable version that's running).

        True if that beta should not be offered yet: its pack is for an older stable
        than the one running (a stable came out without a beta). Installing it would
        mean going back to that stable, which the launcher would then update again on
        the next start, round and round; the next beta is made for this stable."""
        self._pending_pack = None
        if info is None or not getattr(info, "update_available", False):
            return False
        releases = self._beta_release_list(force=True)
        release = next((r for r in releases if isinstance(r, dict) and r.get("tag_name") == info.tag_name), None)
        pack = beta_packs.pack_asset(release)
        if pack is None:
            return False
        running = beta_overlay.running_version()
        if running and not is_prerelease_version(running) and is_newer_version(running, pack["base"]):
            return True
        pack["version"] = str(info.latest_version)
        pack["tag"] = str(info.tag_name)
        self._pending_pack = pack
        if pack["base"] == running:
            self._stage_pack(pack, quiet=True)
        return False

    def _stage_pack(self, pack: dict[str, Any], quiet: bool = False) -> bool:
        """Download and check `pack` into beta.next (once per version). True if it's there."""
        with self._pack_lock:
            ready = beta_packs.staged()
            if ready and ready.get("version") == pack["version"] and ready.get("base") == pack["base"]:
                return True
            self._pack_busy = f"Downloading the {pack['version']} beta pack..."
            try:
                zip_path = beta_overlay.data_dir() / "download" / pack["name"]
                beta_packs.download(pack, zip_path)
                try:
                    beta_packs.stage(zip_path, pack["version"], pack["base"])
                finally:
                    zip_path.unlink(missing_ok=True)
                log().info("Beta pack %s downloaded (for %s): used the next time GD Quiet opens",
                           pack["version"], pack["base"])
                self._pack_error = ""
                return True
            except beta_packs.PackError as exc:
                self._pack_error = str(exc)
                (log().info if quiet else log().warning)("Beta pack %s: %s", pack["version"], exc)
                return False
            finally:
                self._pack_busy = ""

    def _install_pack(self, info: Any, restore_btn_text: str) -> bool:
        """Install update for a beta with a pack (on the updater's worker thread). True if
        it was handled here (GD Quiet is restarting, or it said why not)."""
        pack = getattr(self, "_pending_pack", None)
        if not pack or pack.get("version") != str(info.latest_version):
            return False
        self._update_btn_text = "Downloading..."
        self._footer_message = f"Downloading the {pack['version']} beta pack..."
        if not self._stage_pack(pack):
            self._updating = False
            self._update_btn_text = restore_btn_text
            self._footer_message = f"Update failed: {self._pack_error}"
            return True
        launcher = launcher_path()
        if launcher is None:
            self._updating = False
            self._update_btn_text = restore_btn_text
            self._footer_message = f"Beta {pack['version']} is downloaded. Close and open GD Quiet to use it."
            return True
        same = pack["base"] == beta_overlay.running_version()
        try:
            self._update_btn_text = "Restarting to update..."
            self._footer_message = f"Restarting to install v{pack['version']}..."
            self._save_cfg()
            # Another stable version under it: the launcher installs exactly that one.
            restart_through_launcher(launcher, os.getpid(), target_tag="" if same else f"v{pack['base']}")
            log().info("Restarting to use beta pack %s (on %s)", pack["version"], pack["base"])
        except Exception as exc:
            log().warning("Couldn't start the launcher to update: %s", exc)
            self._updating = False
            self._update_btn_text = restore_btn_text
            self._footer_message = f"Update failed: {exc}"
            return True
        self._exit_for_update()
        return True

    # ---- Settings > Beta updates ----

    def _beta_release_list(self, force: bool = False) -> list[Any]:
        now = time.monotonic()
        cached = getattr(self, "_beta_releases", None)
        if not force and cached is not None and now - self._beta_releases_at < BETA_LIST_FRESH_S:
            return cached
        data = fetch_release_list()
        if isinstance(data, list):
            self._beta_releases = data
            self._beta_releases_at = now
            return data
        return cached or []

    def _beta_list_refresh(self) -> None:
        try:
            self._beta_release_list(force=True)
        except Exception as exc:
            log().info("Couldn't list beta updates: %s", exc)
        finally:
            self._beta_loading = False

    def get_beta_updates(self) -> dict[str, Any]:
        """What Settings > Beta updates shows: this copy (stable + pack, a whole beta, or
        stable), what's in its pack, a pack waiting for the next start, and recent betas."""
        with self.cfg_lock:
            on = bool(self.cfg.get("beta_updates", False))
        cached = getattr(self, "_beta_releases", None)
        stale = cached is None or time.monotonic() - getattr(self, "_beta_releases_at", 0.0) >= BETA_LIST_FRESH_S
        if stale and not getattr(self, "_beta_loading", False):
            self._beta_loading = True
            threading.Thread(target=self._beta_list_refresh, daemon=True).start()
        st = dict(beta_overlay.state)
        if st.get("active"):
            mode = "pack"
        elif self._is_beta_build:
            mode = "full"
        else:
            mode = "stable"
        ready = beta_packs.staged()
        releases = []
        for r in cached or []:
            if not isinstance(r, dict) or r.get("draft") or not r.get("prerelease"):
                continue
            tag = str(r.get("tag_name") or "")
            version = tag.lstrip("vV")
            if not version:
                continue
            pack = beta_packs.pack_asset(r)
            releases.append({
                "version": version,
                "date": str(r.get("published_at") or "")[:10],
                "notes": beta_packs.whats_new(str(r.get("body") or "")),
                "pack_size": int(pack["size"]) if pack else 0,
                "pack_base": pack["base"] if pack else "",
                "full_size": beta_packs.asset_size(r, beta_packs.APP_ASSET),
                "running": version == APP_VERSION,
                "newer": is_newer_version(version, APP_VERSION),
                "ready": bool(ready and ready.get("version") == version),
            })
        releases.sort(key=lambda x: x["date"], reverse=True)
        return {
            "on": on,
            "running": APP_VERSION,
            "mode": mode,
            "pack": {
                "present": bool(st.get("present")),
                "active": bool(st.get("active")),
                "version": st.get("version") or "",
                "base": st.get("base") or "",
                "running_base": st.get("running_base") or "",
                "reason": st.get("reason") or "",
                "files": st.get("files") or [],
                "bytes": int(st.get("bytes") or 0),
                "full_size": int(st.get("full_size") or 0),
                "features": st.get("features") or [],
            },
            "ready": {"version": str(ready.get("version") or ""), "base": str(ready.get("base") or "")} if ready else None,
            "busy": getattr(self, "_pack_busy", ""),
            "error": getattr(self, "_pack_error", ""),
            "loading": bool(getattr(self, "_beta_loading", False)) and cached is None,
            "releases": releases[:BETA_LIST_SHOWN],
        }

    def restart_for_beta_pack(self) -> dict[str, Any]:
        """Settings > Beta updates > Restart now: use the downloaded pack straight away."""
        ready = beta_packs.staged()
        launcher = launcher_path()
        if not ready or self._updating:
            return self.get_state()
        if launcher is None:
            self._footer_message = "Close and open GD Quiet to use the new beta."
            return self.get_state()
        same = str(ready.get("base") or "") == beta_overlay.running_version()
        self._updating = True
        try:
            self._save_cfg()
            restart_through_launcher(launcher, os.getpid(), target_tag="" if same else f"v{ready.get('base')}")
            log().info("Restarting to use beta pack %s", ready.get("version"))
        except Exception as exc:
            self._updating = False
            self._footer_message = f"Couldn't restart: {exc}"
            return self.get_state()
        threading.Thread(target=self._exit_for_update, daemon=True).start()
        return self.get_state()
