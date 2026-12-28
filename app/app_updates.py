"""Checking for, downloading and installing updates.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import os
import threading
import time
import webbrowser
from typing import Any

import beta_overlay
import online_api
from app_helpers import AppPart
from diagnostics import log
from updater import (
    APP_VERSION,
    UpdateError,
    UpdateInfo,
    check_for_update,
    check_latest_stable_release,
    current_executable_path,
    download_update,
    is_packaged_executable,
    is_prerelease_version,
    launch_update_swap_and_restart,
    launcher_path,
    restart_through_launcher,
    update_installed_launcher,
)


class UpdatesMixin(AppPart):
    """Checking for, downloading and installing updates. Part of GDQuietWebApp (web_ui.py)."""

    # ---- Updater ----

    def _update_scheduler_loop(self) -> None:
        time.sleep(1.5)
        if not self._closing and self.cfg.get("auto_check_updates", True):
            self._check_updates_sync(silent=True)
        if not self._closing:
            self._check_known_problems()
        while not self._closing:
            for _ in range(300):
                if self._closing:
                    return
                time.sleep(1.0)
            if not self._updating and self.cfg.get("auto_check_updates", True):
                self._check_updates_sync(silent=True)
            self._check_known_problems()

    # ---- Going back to an older version ----
    # Only when the developer approved one for a version with a major bug (Creator tools): the server then
    # stops offering the broken one, or the older one would update itself right back to it. Nobody is moved
    # by it: the player gets a button.

    _go_back_to: UpdateInfo | None = None
    _go_back_hidden = ""

    def _go_back_state(self) -> dict[str, Any] | None:
        info = self._go_back_to
        if info is None:
            return None
        return {"version": info.latest_version, "why": info.go_back or "", "show": self._go_back_hidden != info.latest_version}

    def dismiss_go_back(self) -> dict[str, Any]:
        """Later: the banner goes until GD Quiet is opened again. The button in Settings stays."""
        if self._go_back_to is not None:
            self._go_back_hidden = self._go_back_to.latest_version
        return self.get_state()

    def go_back_version(self) -> dict[str, Any]:
        info = self._go_back_to
        if info is None or self._updating or self._checking_updates:
            return self.get_state()
        if not is_packaged_executable() or launcher_path() is None:
            webbrowser.open(info.release_url)
            return self.get_state()
        log().info("Going back to v%s", info.latest_version)
        self._updating = True   # (like every update: no second one starts meanwhile)
        self._drop_update_packs()
        self._restart_for_packs(info.latest_version, self._idle_update_btn_text(), target_tag=info.tag_name)
        return self.get_state()

    def _drop_update_packs(self) -> None:
        """The broken version is often an update pack on top of the one to go back to, which would put it
        straight back on. Without its list of files a pack isn't used, by any version."""
        self._pending_patch = None
        for folder in (beta_overlay.data_dir() / beta_overlay.PATCH_NEXT_DIR, beta_overlay.patch_dir()):
            try:
                (folder / beta_overlay.MANIFEST).unlink(missing_ok=True)
            except OSError as exc:
                log().warning("Couldn't drop the update pack in %s: %s", folder.name, exc)
        beta_overlay.sync_version_file(beta_overlay.built_version())

    # ---- Known problems (the status page) ----

    KNOWN_PROBLEM_STATUSES = ("problems", "down")
    INCIDENT_STATUSES = ("INVESTIGATING", "IDENTIFIED", "MONITORING", "MAINTENANCE")

    def _check_known_problems(self) -> None:
        """Asks GD Quiet's server what's broken right now (every 5 minutes, with the
        update check). A failed ask keeps what was known: no note flickers away."""
        with self.cfg_lock:
            on = bool(self.cfg.get("known_problems_banner", True))
        if not on:
            self._known_problems = {"items": [], "page": "", "sig": ""}
            return
        if not online_api.allowed():
            return
        try:
            data = online_api.get_json(online_api.STATUS_URL, f"GDQuiet/{APP_VERSION}", timeout_s=6.0)
        except Exception:
            return
        self._known_problems = known_problems_from(data)
        self._notify_problems(self._known_problems)

    def _known_problems_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        kp = self._known_problems
        items = kp.get("items") or []
        hidden = bool(items) and str(cfg.get("known_problems_hidden") or "") == kp.get("sig")
        return {"items": items, "page": kp.get("page") or "", "show": bool(items) and not hidden
                and bool(cfg.get("known_problems_banner", True))}

    def dismiss_known_problems(self) -> dict[str, Any]:
        """Hide the note until the problems change."""
        with self.cfg_lock:
            self.cfg["known_problems_hidden"] = self._known_problems.get("sig") or ""
        self._save_cfg()
        return self.get_state()

    def open_status_page(self) -> None:
        page = str(self._known_problems.get("page") or "")
        if page.startswith("https://") and page.endswith(".instatus.com"):
            webbrowser.open(page)

    def _refresh_latest_stable_locked(self) -> None:
        if not self._is_beta_build:
            self._latest_stable = None
            return
        try:
            stable = check_latest_stable_release(current_version=APP_VERSION)
            if stable.download_url and (stable.is_downgrade or stable.update_available):
                self._latest_stable = stable
        except Exception:
            pass

    def _check_updates_sync(self, silent: bool = True) -> None:
        if self._updating or self._closing:
            if not silent:
                self._checking_updates = False
            return
        # A check you asked for waits for an automatic one that's running, then runs:
        # giving up left "Checking for updates..." on screen with no answer.
        got = self._update_check_lock.acquire(timeout=30.0) if not silent else self._update_check_lock.acquire(blocking=False)
        if not got:
            if not silent:
                self._checking_updates = False
                self._update_btn_text = "Check for updates"
                self._footer_message = "Couldn't check for updates right now. Try again in a moment."
            return
        try:
            # Only a check you asked for counts as "checking": a background one set it
            # too, and the button then ignored your click until it finished.
            if not silent:
                self._checking_updates = True
                self._update_btn_text = "Checking..."
                self._footer_message = "Checking for updates..."
            with self.cfg_lock:
                betas = bool(self.cfg.get("beta_updates", False))
            # The app follows the stable versions; add-ons are their own downloads (app_addons.py).
            # (A whole beta app from before add-ons follows betas.)
            include_pre = betas and self._is_beta_build
            info = check_for_update(current_version=APP_VERSION, include_prereleases=include_pre)
            result = f"v{info.latest_version} available" if info.update_available else "up to date"
            # Background checks run every few minutes: only log when the result changes.
            if not silent or result != getattr(self, "_last_update_log", None):
                log().info("Update check: %s", result)
            self._last_update_log = result
            self._go_back_to = info if info.go_back is not None and not info.update_available else None
            self._refresh_latest_stable_locked()
            try:
                self._stable_patch_for(info)   # (an update pack instead of the whole app: app_betas.py)
            except Exception as exc:
                log().info("Update pack check failed: %s", exc)
            try:
                self._addons_update()   # (add-ons: newer ones, downloaded for the next start)
            except Exception as exc:
                log().info("Add-on check failed: %s", exc)
            if info.update_available:
                self._pending_update = info
                self._notify_update(str(info.latest_version))
                self._update_btn_text = f"Install v{info.latest_version} update"
                self._footer_message = f"Update available: v{info.latest_version}"
            else:
                self._pending_update = None
                self._update_btn_text = "Check for updates"
                if not silent:
                    if self._is_beta_build and not include_pre and self._latest_stable and self._latest_stable.is_downgrade:
                        self._footer_message = (
                            f"On beta v{APP_VERSION}. Latest stable v{self._latest_stable.latest_version} is available to downgrade."
                        )
                    else:
                        self._footer_message = f"You are up to date (v{APP_VERSION})."
        except UpdateError as exc:
            log().warning("Update check failed: %s", exc)
            self._update_btn_text = self._idle_update_btn_text()
            if not silent:
                self._footer_message = f"Update check failed: {exc}"
        except Exception as exc:
            self._update_btn_text = self._idle_update_btn_text()
            if not silent:
                self._footer_message = f"Update check failed: {exc}"
        finally:
            if not silent:
                self._checking_updates = False
            self._update_check_lock.release()

    def _idle_update_btn_text(self) -> str:
        """The button's text when nothing is running: an update found earlier stays
        offered (a failed background check said "Check for updates", but a click
        then installed it)."""
        info = self._pending_update
        if info is not None and info.update_available:
            return f"Install v{info.latest_version} update"
        return "Check for updates"

    def check_or_install_update(self) -> dict[str, Any]:
        if self._updating or self._checking_updates:
            return self.get_state()
        if self._pending_update is not None and self._pending_update.update_available:
            return self.install_pending_update()
        self._dismissed_update_version = ""
        return self._start_update_check()

    def check_update_again(self) -> dict[str, Any]:
        """The arrow next to an update that's waiting: whether a newer one came out since it was found.
        The one that's waiting stays offered if the check fails."""
        if self._updating or self._checking_updates:
            return self.get_state()
        return self._start_update_check()

    def _start_update_check(self) -> dict[str, Any]:
        self._checking_updates = True
        self._update_btn_text = "Checking..."
        self._footer_message = "Checking for updates..."
        threading.Thread(target=lambda: self._check_updates_sync(silent=False), daemon=True).start()
        return self.get_state()

    def dismiss_update_banner(self) -> dict[str, Any]:
        if self._pending_update is not None:
            self._dismissed_update_version = self._pending_update.latest_version
        return self.get_state()

    def dismiss_downgrade_banner(self) -> dict[str, Any]:
        self._dismissed_downgrade = True
        return self.get_state()

    def _verified_update_info(self, info: UpdateInfo) -> UpdateInfo | None:
        """`info` with a SHA-256 to check the download against, or None.

        The backup update check (used when GitHub's API is rate-limited) has no
        hash, so ask the API once more; without one, don't run the download.
        """
        if info.sha256:
            return info
        try:
            fresh = check_for_update(
                current_version=APP_VERSION,
                include_prereleases=is_prerelease_version(info.latest_version),
            )
        except Exception:
            return None
        if fresh.latest_version == info.latest_version and fresh.sha256 and fresh.download_url:
            return fresh
        return None

    def _download_and_install(self, info: UpdateInfo, restore_btn_text: str, verb: str) -> None:
        """Download, verify and launch an installer (runs on a worker thread).

        The installer is launched before anything is shut down: its script waits
        for GD Quiet to exit. If it can't be launched, GD Quiet keeps running
        normally instead of being left with watching and hotkeys stopped.

        Installed with the launcher (6.0.0+), the launcher does the update
        instead: GD Quiet closes, the launcher downloads and checks the new
        version, then opens it again. No setup wizard.

        Clicking Install update always updates straight away, even in a level.

        A beta with a beta pack installs as the stable app plus the pack (app_betas.py).
        """
        if self._install_patch(info, restore_btn_text):
            return
        launcher = launcher_path()
        if launcher is not None:
            try:
                self._update_btn_text = "Restarting to update..."
                self._footer_message = f"Restarting to install v{info.latest_version}..."
                self._save_cfg()
                restart_through_launcher(
                    launcher, os.getpid(), target_tag=info.tag_name if info.is_downgrade else ""
                )
                log().info("Restarting through the launcher to install v%s", info.latest_version)
            except Exception as exc:
                log().warning("Couldn't start the launcher to update: %s", exc)
                self._updating = False
                self._update_btn_text = restore_btn_text
                self._footer_message = f"Update failed: {exc}"
                return
            self._exit_for_update()
            return
        try:
            verified = self._verified_update_info(info)
            if verified is None:
                webbrowser.open(info.release_url)
                self._updating = False
                self._update_btn_text = restore_btn_text
                self._footer_message = (
                    f"Couldn't verify the v{info.latest_version} download, so its release page was opened instead."
                )
                return
            target_exe = current_executable_path()

            def on_prog(done: int, total: int) -> None:
                pct = f"{int(done * 100 / total)}%" if total > 0 else f"{done // 1024} KB"
                self._update_btn_text = f"Downloading {pct}..."
                self._footer_message = f"{verb} v{info.latest_version} ({pct})..."

            staged_file = download_update(verified, target_exe, progress_cb=on_prog)
            self._update_btn_text = "Launching setup..." if verified.is_installer else "Restarting..."
            self._footer_message = "Starting installer..."
            self._save_cfg()
            launch_update_swap_and_restart(
                staged_file,
                target_exe,
                current_pid=os.getpid(),
                is_installer=verified.is_installer,
            )
        except Exception as exc:
            log().warning("Update to v%s failed: %s", info.latest_version, exc)
            self._updating = False
            self._update_btn_text = restore_btn_text
            self._footer_message = f"Update failed: {exc}"
            return
        self._exit_for_update()

    def _keep_launcher_current(self) -> None:
        """Swap in the launcher this update brought, once the old one has closed (it does when GD Quiet
        is ready). Within seconds: closed before that, GD Quiet opened with the old one once more."""
        launcher = launcher_path()
        if launcher is None:
            return
        app_dir = current_executable_path().parent
        for wait in (3, 3, 4, 5, 5, 60, 60, 120, 300, 600):
            for _ in range(wait):
                if self._closing:
                    return
                time.sleep(1.0)
            try:
                result = update_installed_launcher(launcher, app_dir)
            except Exception as exc:
                log().warning("Couldn't update the launcher: %s", exc)
                return
            if result == "updated":
                log().info("Updated the launcher (%s)", launcher)
            if result != "busy":
                return

    def restart_app(self) -> str:
        """Close GD Quiet and open it again, through the launcher (the consoles' restart).
        "" when it's on its way, or why it can't be done."""
        launcher = launcher_path()
        if launcher is None:
            return "This copy of GD Quiet has no launcher. Close it and open it yourself."
        if self._updating:
            return "An update is being installed right now."
        self._updating = True
        try:
            self._save_cfg()
            restart_through_launcher(launcher, os.getpid())
        except Exception as exc:
            self._updating = False
            return f"Couldn't restart: {exc}"
        threading.Timer(0.3, self._exit_for_update).start()   # (its answer is on the page first)
        return ""

    def _exit_for_update(self) -> None:
        """Close GD Quiet (audio restored, settings saved) so the update can run."""
        self._background_updating = True
        self._cleanup_sync()
        self._save_cfg()
        self._force_exit = True
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
        threading.Timer(1.2, lambda: os._exit(0)).start()

    def _start_installer_download(self, info: UpdateInfo, restore_btn_text: str, action_word: str) -> dict[str, Any]:
        if not is_packaged_executable():
            webbrowser.open(info.release_url)
            self._footer_message = f"Opened release page for v{info.latest_version}."
            return self.get_state()

        self._updating = True
        self._update_btn_text = "Downloading 0%..."
        self._footer_message = f"{action_word} v{info.latest_version}..."
        threading.Thread(
            target=self._download_and_install, args=(info, restore_btn_text, action_word), daemon=True
        ).start()
        return self.get_state()

    def install_pending_update(self) -> dict[str, Any]:
        info = self._pending_update
        if info is None or not info.update_available or self._updating:
            return self.get_state()
        return self._start_installer_download(
            info,
            restore_btn_text=f"Install v{info.latest_version} update",
            action_word="Downloading",
        )

    def downgrade_to_stable(self) -> dict[str, Any]:
        if self._updating or not self._is_beta_build:
            return self.get_state()

        def resolve_and_install() -> None:
            try:
                info = self._latest_stable or check_latest_stable_release(current_version=APP_VERSION)
            except Exception as exc:
                self._updating = False
                self._update_btn_text = "Check for updates"
                self._footer_message = f"Downgrade failed: {exc}"
                return
            if not info.download_url:
                self._updating = False
                self._update_btn_text = "Check for updates"
                self._footer_message = "No stable release installer found."
                return
            self._latest_stable = info
            if not is_packaged_executable():
                webbrowser.open(info.release_url)
                self._updating = False
                self._update_btn_text = "Check for updates"
                self._footer_message = f"Opened stable release page for v{info.latest_version}."
                return
            self._download_and_install(info, "Check for updates", "Downgrading to")

        if self._latest_stable is not None and not is_packaged_executable():
            webbrowser.open(self._latest_stable.release_url)
            self._footer_message = f"Opened stable release page for v{self._latest_stable.latest_version}."
            return self.get_state()

        self._updating = True
        self._update_btn_text = "Preparing downgrade..."
        self._footer_message = "Checking latest stable release..."
        threading.Thread(target=resolve_and_install, daemon=True).start()
        return self.get_state()


def known_problems_from(data: Any) -> dict[str, Any]:
    """The server's /v1/status answer as the note's rows.

    A flagged part (with the developer's message for players) is one row each. The
    status page's open incidents are shown only when nothing is flagged: each problem
    is normally posted both ways, and the flag carries what to do for now."""
    items: list[dict[str, str]] = []
    page = ""
    if isinstance(data, dict):
        raw_page = data.get("page")
        if isinstance(raw_page, str) and raw_page.startswith("https://") and raw_page.endswith(".instatus.com"):
            page = raw_page
        for f in data.get("flagged") or []:
            if not isinstance(f, dict) or f.get("status") not in UpdatesMixin.KNOWN_PROBLEM_STATUSES:
                continue
            items.append({"kind": "part", "title": _clean(f.get("name"), 80), "status": str(f.get("status")),
                          "text": _clean(f.get("message"), 300)})
        if not items:
            for i in data.get("incidents") or []:
                if not isinstance(i, dict) or str(i.get("status") or "").upper() not in UpdatesMixin.INCIDENT_STATUSES:
                    continue
                items.append({"kind": "incident", "title": _clean(i.get("name"), 160),
                              "status": str(i.get("status")).lower(), "text": ""})
    items = [i for i in items if i["title"]][:4]
    sig = "|".join(f"{i['title']}:{i['status']}:{i['text']}" for i in items)
    return {"items": items, "page": page, "sig": sig}


def _clean(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]

