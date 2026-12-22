"""Update packs (GDQuiet-Patch-<version>.zip: only what changed, for the installed version):
found with the update check and downloaded, so a stable update is often a quick restart
instead of the whole app. Also the release list the Add-ons tab reads (app_addons.py).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import json
import os
import time
import urllib.request
from typing import Any

import beta_overlay
import beta_packs
import online_api
from app_helpers import AppPart
from diagnostics import log
from updater import APP_VERSION, RELEASES_LIST_API_URL, is_prerelease_version, launcher_path, restart_through_launcher

BETA_LIST_FRESH_S = 600
# The helper's list with today's download links (links=2): without it, links are in an
# older form that a beta pack's address check (beta_packs.DOWNLOAD_PREFIX) turns down.
HELPER_RELEASES_URL = online_api.RELEASES_URL + "&links=2"


def fetch_release_list(timeout_s: float = 10.0) -> list[Any] | None:
    """The release list (update packs, add-ons): from GD Quiet's helper, else from GitHub."""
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
    """Update packs and the release list. Part of GDQuietWebApp (web_ui.py)."""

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

    # ---- the release list ----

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
            log().info("Couldn't list releases: %s", exc)
        finally:
            self._beta_loading = False
