"""The beta add-on in the app (addons.py): finding it with the update check, downloading it,
and Settings > Beta updates (only with beta updates on).

With beta updates on, GD Quiet keeps updating along the stable versions like everyone
else, and the beta add-on (a release tagged v<its version>-beta, with
GDQuiet-Addon-<id>-<version>.zip) goes on top. One add-on works on every stable version
with the same hooks, so it's only downloaded again when the add-on itself has a new
version: in the background, used the next time GD Quiet opens (or now, with Restart now).

Stable update packs (GDQuiet-Patch-<version>.zip: only what changed, for the installed
version) are downloaded here too, with or without beta updates.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from typing import Any

import addons
import beta_overlay
import beta_packs
import online_api
from app_helpers import AppPart
from diagnostics import log
from updater import (APP_VERSION, RELEASES_LIST_API_URL, is_newer_version, is_prerelease_version, launcher_path, parse_version,
                     restart_through_launcher)

BETA_LIST_FRESH_S = 600
ADDON_LOOK_BACK_S = 12 * 3600   # past the newest 100 releases for the add-on: at most this often
ADDON_LOOK_BACK_PAGES = 9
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


def _failed(kind: str) -> set[str]:
    """Pack versions that kept GD Quiet from starting on this PC (never downloaded again)."""
    get = getattr(beta_overlay, "failed_versions", None)
    try:
        return get(kind) if get else set()
    except Exception:
        return set()


class BetasMixin(AppPart):
    """The beta add-on, update packs and Settings > Beta updates. Part of GDQuietWebApp (web_ui.py)."""

    _addon_refused: frozenset[str] | set[str] = frozenset()   # add-on versions turned down after downloading, this run
    _addon_looked_back_at = 0.0

    # ---- the beta add-on, with the update check ----

    def _installed_addon(self) -> str:
        """The add-on version this PC has (in use, waiting in the beta folder, or downloaded
        for the next start), or ""."""
        ready = beta_packs.staged() or {}
        if ready.get("kind") == "addon" and ready.get("version"):
            return str(ready["version"])
        st = beta_overlay.state
        if st.get("kind") == "addon" and st.get("present"):
            return str(st.get("version") or "")
        return ""

    def _addon_candidates(self, releases: list[Any]) -> list[dict[str, Any]]:
        """The add-on versions in `releases`, newest first, without the ones that can't be used
        here: set aside on this stable version (didn't start), or turned down this run (made
        for other hooks, or damaged)."""
        running = beta_overlay.running_version()
        failed = _failed("beta")
        found: dict[str, dict[str, Any]] = {}
        for r in releases:
            got = beta_packs.addon_asset(r)
            if not got or got["version"] in found or got["version"] in self._addon_refused:
                continue
            if f"{got['version']}@{running}" in failed:
                continue
            got["tag"] = str((r or {}).get("tag_name") or "")
            found[got["version"]] = got
        out = list(found.values())
        out.sort(key=lambda a: parse_version(a["version"]), reverse=True)
        return out

    def _older_release_pages(self) -> list[Any]:
        """Releases past the newest 100 (the list the helper and GitHub give): the add-on is
        released once and kept for every stable version after it, so enough releases push
        it off that list. Looked for at most every ADDON_LOOK_BACK_S."""
        now = time.monotonic()
        if os.environ.get("GDQUIET_NO_DOWNLOADS") or (self._addon_looked_back_at and now - self._addon_looked_back_at < ADDON_LOOK_BACK_S):
            return []
        self._addon_looked_back_at = now
        out: list[Any] = []
        for page in range(2, ADDON_LOOK_BACK_PAGES + 2):
            try:
                req = urllib.request.Request(f"{RELEASES_LIST_API_URL}&page={page}", headers={
                    "User-Agent": "GDQuiet-BetaAddon", "Accept": "application/vnd.github+json"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except Exception:
                break
            if not isinstance(data, list) or not data:
                break
            out += data
            if any(beta_packs.addon_asset(r) for r in data):
                break
        return out

    def _addon_update(self) -> None:
        """After an update check with beta updates on: download a newer beta add-on (or the
        first one), used from the next start. On the update checker's thread. The newest
        one that works here: one turned down after downloading (made for newer hooks, say)
        is remembered for this run, and the next older one is tried."""
        candidates = self._addon_candidates(self._beta_release_list(force=True))
        if not candidates and not self._installed_addon():
            candidates = self._addon_candidates(self._older_release_pages())
        have = self._installed_addon()
        for addon in candidates:
            if have and not is_newer_version(addon["version"], have):
                return
            done = self._stage_addon(addon, quiet=True)
            if done is not False:   # (True: it's there; None: couldn't download it now, so later)
                return

    def _stage_addon(self, addon: dict[str, Any], quiet: bool = False) -> bool | None:
        """Download and check `addon` into the beta folder's next copy. True if it's there,
        False if it was turned down (and remembered for this run), None if it couldn't be
        downloaded right now."""
        with self._pack_lock:
            ready = beta_packs.staged() or {}
            if ready.get("kind") == "addon" and ready.get("version") == addon["version"]:
                return True
            self._pack_busy = f"Downloading beta add-on {addon['version']}..."
            zip_path = beta_overlay.data_dir() / "download" / addon["name"]
            try:
                try:
                    beta_packs.download(addon, zip_path)
                except beta_packs.PackError as exc:
                    self._pack_error = str(exc)
                    (log().info if quiet else log().warning)("Beta add-on %s: %s", addon["version"], exc)
                    return None
                try:
                    beta_packs.stage(zip_path, addon["version"], "", kind="addon")
                except beta_packs.PackError as exc:
                    self._addon_refused = set(self._addon_refused) | {addon["version"]}   # (this app's own copy)
                    self._pack_error = str(exc)
                    (log().info if quiet else log().warning)("Beta add-on %s can't be used here: %s", addon["version"], exc)
                    return False
                log().info("Beta add-on %s %s downloaded (%d KB): used the next time GD Quiet opens",
                           addon["id"], addon["version"], int(addon.get("size") or 0) // 1024)
                self._pack_error = ""
                return True
            finally:
                zip_path.unlink(missing_ok=True)
                self._pack_busy = ""

    # ---- stable update packs (beta_overlay.py: the "patch" layer) ----

    def _patch_in(self, release: Any, version: str) -> dict[str, Any] | None:
        """`release`'s update pack for the installed app (not for a whole beta installed)."""
        built = beta_overlay.built_version()
        if not built or is_prerelease_version(built) or not release:
            return None
        patch = beta_packs.patch_asset(release, built)
        if patch:
            patch["version"], patch["tag"] = version, f"v{version}"
        return patch

    def _stable_patch_for(self, info: Any) -> None:
        """After an update check (stable): the new version's update pack for this installed
        app, downloaded straight away. version.txt then says the new version, so the
        launcher doesn't download the whole app; the pack is used from the next start."""
        self._pending_patch = None
        if info is None or not getattr(info, "update_available", False):
            return
        releases = self._beta_release_list(force=True)
        release = next((r for r in releases if isinstance(r, dict) and r.get("tag_name") == info.tag_name), None)
        patch = self._patch_in(release, str(info.latest_version))
        if patch is None:
            return
        self._pending_patch = patch
        self._stage_patch(patch, quiet=True)

    def _stage_patch(self, patch: dict[str, Any], quiet: bool = False) -> bool:
        if patch["version"] in _failed("patch"):
            self._pack_error = f"Update {patch['version']} didn't start on this PC, so it's installed as the whole app."
            return False
        with self._pack_lock:
            ready = beta_packs.staged(kind="patch")
            if not (ready and ready.get("version") == patch["version"] and ready.get("base") == patch["base"]):
                self._pack_busy = f"Downloading the {patch['version']} update..."
                try:
                    zip_path = beta_overlay.data_dir() / "download" / patch["name"]
                    beta_packs.download(patch, zip_path)
                    try:
                        beta_packs.stage(zip_path, patch["version"], patch["base"], kind="patch")
                    finally:
                        zip_path.unlink(missing_ok=True)
                    log().info("Update %s downloaded as an update pack (%d KB, for %s): used the next time GD Quiet opens",
                               patch["version"], int(patch.get("size") or 0) // 1024, patch["base"])
                    self._pack_error = ""
                except beta_packs.PackError as exc:
                    self._pack_error = str(exc)
                    (log().info if quiet else log().warning)("Update pack %s: %s", patch["version"], exc)
                    return False
                finally:
                    self._pack_busy = ""
            beta_overlay.sync_version_file(patch["version"])   # (so the launcher doesn't download the whole app)
            return True

    def _install_patch(self, info: Any, restore_btn_text: str) -> bool:
        """Install update for a stable version with an update pack: GD Quiet just restarts."""
        patch = getattr(self, "_pending_patch", None)
        if not patch or patch.get("version") != str(info.latest_version):
            return False
        self._update_btn_text = "Downloading..."
        self._footer_message = f"Downloading the {patch['version']} update..."
        if not self._stage_patch(patch):
            return False   # (the whole app through the launcher instead)
        return self._restart_for_packs(patch["version"], restore_btn_text)

    def _restart_for_packs(self, version: str, restore_btn_text: str, target_tag: str = "") -> bool:
        launcher = launcher_path()
        if launcher is None:
            self._updating = False
            self._update_btn_text = restore_btn_text
            self._footer_message = f"Version {version} is downloaded. Close and open GD Quiet to use it."
            return True
        try:
            self._update_btn_text = "Restarting to update..."
            self._footer_message = f"Restarting to install v{version}..."
            self._save_cfg()
            restart_through_launcher(launcher, os.getpid(), target_tag=target_tag)
            log().info("Restarting to use %s", version)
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
        """What Settings > Beta updates shows: the stable version running, the beta add-on on
        it (and what's in it), one waiting for the next start, and the add-on's versions."""
        with self.cfg_lock:
            on = bool(self.cfg.get("beta_updates", False))
        cached = getattr(self, "_beta_releases", None)
        stale = cached is None or time.monotonic() - getattr(self, "_beta_releases_at", 0.0) >= BETA_LIST_FRESH_S
        if stale and not getattr(self, "_beta_loading", False):
            self._beta_loading = True
            threading.Thread(target=self._beta_list_refresh, daemon=True).start()
        st = dict(beta_overlay.state)
        addon_on = bool(st.get("active")) and st.get("kind") == "addon"
        mode = "pack" if addon_on else "full" if self._is_beta_build else "stable"
        ready = beta_packs.staged() or {}
        ready = ready if ready.get("kind") == "addon" else {}
        running_addon = str(st.get("version") or "") if addon_on else ""
        releases = []
        for r in cached or []:
            addon = beta_packs.addon_asset(r)
            if addon is None:
                continue
            releases.append({
                "version": addon["version"],
                "date": str(r.get("published_at") or "")[:10],
                "notes": beta_packs.whats_new(str(r.get("body") or "")),
                "pack_size": int(addon["size"]),
                "running": addon["version"] == running_addon,
                "newer": bool(running_addon) and is_newer_version(addon["version"], running_addon),
                "ready": addon["version"] == str(ready.get("version") or ""),
            })
        releases.sort(key=lambda x: x["date"], reverse=True)
        return {
            "on": on,
            "running": APP_VERSION,
            "mode": mode,
            "pack": {
                "kind": str(st.get("kind") or ""),
                "present": bool(st.get("present")),
                "active": addon_on,
                "version": st.get("version") or "",
                "reason": st.get("reason") or addons.problem,
                "files": st.get("files") or [],
                "bytes": int(st.get("bytes") or 0),
                "features": st.get("features") or [],
            },
            "patch": {k: (st.get("patch") or {}).get(k) for k in ("active", "version", "base", "bytes", "reason")},
            "ready": {"version": str(ready.get("version") or "")} if ready else None,
            "busy": getattr(self, "_pack_busy", ""),
            "error": getattr(self, "_pack_error", ""),
            "loading": bool(getattr(self, "_beta_loading", False)) and cached is None,
            "releases": releases[:BETA_LIST_SHOWN],
        }

    def beta_back_to_stable(self) -> dict[str, Any]:
        """Settings > Beta updates > Go back to stable: beta updates off, and GD Quiet runs as
        the stable version. On a beta pack that's just a restart (the pack is left unused
        with beta updates off); on a whole beta, the stable version is installed."""
        if self._updating:
            return self.get_state()
        with self.cfg_lock:
            self.cfg["beta_updates"] = False
        self._save_cfg()
        log().info("Going back to stable (beta updates off)")
        if beta_overlay.state.get("active"):
            launcher = launcher_path()
            if launcher is None:
                self._footer_message = "Beta updates are off. Close and open GD Quiet to use the stable version."
                return self.get_state()
            self._updating = True
            try:
                restart_through_launcher(launcher, os.getpid())
            except Exception as exc:
                self._updating = False
                self._footer_message = f"Couldn't restart: {exc}"
                return self.get_state()
            self._footer_message = "Restarting as the stable version..."
            threading.Thread(target=self._exit_for_update, daemon=True).start()
            return self.get_state()
        if self._is_beta_build:
            return self.downgrade_to_stable()
        self._footer_message = "Beta updates are off."
        return self.get_state()

    def restart_for_beta_pack(self) -> dict[str, Any]:
        """Settings > Beta updates > Restart now: use the downloaded beta add-on straight away."""
        ready = beta_packs.staged()
        launcher = launcher_path()
        if not ready or self._updating:
            return self.get_state()
        if launcher is None:
            self._footer_message = "Close and open GD Quiet to use the new beta add-on."
            return self.get_state()
        self._updating = True
        try:
            self._save_cfg()
            restart_through_launcher(launcher, os.getpid())
            log().info("Restarting to use beta add-on %s", ready.get("version"))
        except Exception as exc:
            self._updating = False
            self._footer_message = f"Couldn't restart: {exc}"
            return self.get_state()
        threading.Thread(target=self._exit_for_update, daemon=True).start()
        return self.get_state()
