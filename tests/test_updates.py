"""Update checks, and GD Quiet updating its own launcher."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
sys.path.insert(0, str(APP_DIR.parent / "scripts"))   # release_tools (packaging the app update)
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import updater  # noqa: E402


class UpdateCheckTests(unittest.TestCase):
    def test_1_asking_while_the_automatic_check_runs_still_answers(self) -> None:
        web_ui, app, done = make_app()
        try:
            info = web_ui.UpdateInfo(current_version="1", latest_version="1", tag_name="v1", update_available=False,
                                     download_url="", release_url="", asset_name="", size_bytes=0, sha256="",
                                     release_notes="")
            # (As a stable build, whatever version the release build stamped in: a beta's
            # message offers the latest stable instead of "up to date".)
            app._is_beta_build = False
            app._refresh_latest_stable_locked = lambda: None
            app._update_check_lock.acquire()           # the automatic check is running
            threading.Timer(0.3, app._update_check_lock.release).start()
            with patch("app_updates.check_for_update", return_value=info):
                app._checking_updates = True
                app._check_updates_sync(silent=False)
            self.assertFalse(app._checking_updates)
            self.assertIn("up to date", app._footer_message)   # was stuck on "Checking for updates..."
        finally:
            done()

    def test_2_the_arrow_finds_a_newer_one_than_the_one_waiting(self) -> None:
        """An update that's waiting was only ever installed by a click: nothing looked for a newer one by hand."""
        web_ui, app, done = make_app()
        try:
            found = lambda v: web_ui.UpdateInfo(current_version="1", latest_version=v, tag_name="v" + v, update_available=True,
                                                download_url="", release_url="", asset_name="", size_bytes=0, sha256="", release_notes="")
            app._is_beta_build = False
            app._refresh_latest_stable_locked = lambda: None
            app._notify_update = lambda _v: None
            app._pending_update, app._dismissed_update_version = found("98.0.0"), "98.0.0"

            def press(answer) -> dict:
                with patch("app_updates.check_for_update", side_effect=answer), patch.object(app, "install_pending_update") as installs:
                    app.check_update_again()
                    until = time.monotonic() + 10
                    while app._checking_updates and time.monotonic() < until:
                        time.sleep(0.01)
                installs.assert_not_called()
                return app.get_state()

            state = press(OSError("offline"))
            self.assertEqual((state["pending_update"]["latest_version"], state["update_btn_text"]), ("98.0.0", "Install v98.0.0 update"))
            self.assertFalse(press([found("98.0.0")])["show_update_banner"], "put off, and still the newest")
            state = press([found("99.0.0")])
            self.assertEqual((state["pending_update"]["latest_version"], state["update_btn_text"]), ("99.0.0", "Install v99.0.0 update"))
            self.assertTrue(state["show_update_banner"], "a newer one is said again")
            app._updating = True
            with patch("app_updates.check_for_update", side_effect=AssertionError("checked while updating")):
                app.check_update_again()
            self.assertFalse(app._checking_updates)
        finally:
            app._updating = False
            done()


class LauncherSelfUpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.installed = self.tmp / "Programs" / "GD Quiet" / "GDQuiet.exe"
        self.installed.parent.mkdir(parents=True)
        self.installed.write_bytes(b"MZ old launcher")
        self.app = self.tmp / "app"
        (self.app / "launcher").mkdir(parents=True)

    def ship(self, version: int, data: bytes = b"MZ new launcher") -> None:
        (self.app / "launcher" / "GDQuiet.exe").write_bytes(data)
        (self.app / "launcher" / "version.txt").write_text(str(version), encoding="utf-8")

    def test_newer_launcher_is_swapped_in_once(self) -> None:
        self.ship(2)
        self.assertEqual(updater.update_installed_launcher(self.installed, self.app), "updated")
        self.assertEqual(self.installed.read_bytes(), b"MZ new launcher")
        self.assertEqual((self.installed.parent / "launcher_version.txt").read_text(), "2")
        self.assertEqual(updater.update_installed_launcher(self.installed, self.app), "current")

    def test_same_or_older_is_left_alone(self) -> None:
        self.ship(1)
        self.assertEqual(updater.update_installed_launcher(self.installed, self.app), "current")
        self.assertEqual(self.installed.read_bytes(), b"MZ old launcher")

    def test_running_launcher_is_tried_again_later(self) -> None:
        self.ship(2)
        with patch.object(updater.os, "replace", side_effect=PermissionError("in use")):
            self.assertEqual(updater.update_installed_launcher(self.installed, self.app), "busy")
        self.assertEqual(self.installed.read_bytes(), b"MZ old launcher")
        self.assertFalse(self.installed.with_name("GDQuiet.exe.new").exists())

    def test_one_thats_really_running_is_left_alone_until_it_closes(self) -> None:
        shutil.copy2(Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE", self.installed)
        self.ship(2)
        running = subprocess.Popen([str(self.installed), "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            with patch.object(updater.Path, "write_bytes") as wrote:
                self.assertEqual(updater.update_installed_launcher(self.installed, self.app), "busy")
            wrote.assert_not_called()
            self.assertIsNone(running.poll())   # (it was still running)
        finally:
            running.kill()
            running.wait()
        until = time.monotonic() + 10
        while (got := updater.update_installed_launcher(self.installed, self.app)) == "busy" and time.monotonic() < until:
            time.sleep(0.05)   # (Windows lets go of the file a moment later)
        self.assertEqual(got, "updated")
        self.assertEqual(self.installed.read_bytes(), b"MZ new launcher")

    def test_its_in_within_seconds_of_opening(self) -> None:
        """Closing GD Quiet soon after an update, and opening it again, used the old launcher once more."""
        import app_updates
        slept: list[float] = []
        clock = MagicMock(wraps=time)
        clock.sleep = slept.append
        tries = iter(["busy", "busy", "updated"])   # (the old launcher closes as GD Quiet gets ready)
        with patch.object(app_updates, "time", clock), patch.object(app_updates, "launcher_path", return_value=self.installed), \
                patch.object(app_updates, "update_installed_launcher", side_effect=lambda *_a: next(tries)):
            app_updates.UpdatesMixin._keep_launcher_current(SimpleNamespace(_closing=False))
        self.assertIsNone(next(tries, None))
        self.assertLessEqual(sum(slept), 10)

    def test_nothing_shipped_or_not_an_exe(self) -> None:
        self.assertEqual(updater.update_installed_launcher(self.installed, self.app), "missing")
        self.ship(3, b"not an exe")
        self.assertEqual(updater.update_installed_launcher(self.installed, self.app), "missing")

    def test_package_puts_the_launcher_in_the_app_update(self) -> None:
        import release_tools

        root = self.tmp / "repo"
        (root / "dist" / "launcher").mkdir(parents=True)
        (root / "app").mkdir()
        app = root / "dist" / "GDQuietApp"
        (app / "_internal" / "ui").mkdir(parents=True)
        (app / "GDQuietApp.exe").write_bytes(b"MZ app")
        (app / "GDQuietWatcher.exe").write_bytes(b"MZ background")
        (app / "_internal" / "ui" / "index.html").write_text("page", encoding="utf-8")
        (root / "dist" / "launcher" / "GDQuiet.exe").write_bytes(b"MZ launcher")
        (root / "app" / "launcher.py").write_text("LAUNCHER_VERSION = 7\n", encoding="utf-8")
        with patch.object(release_tools, "ROOT", root):
            release_tools.package("6.4.2")
        with zipfile.ZipFile(root / "dist" / "GDQuiet-App.zip") as zf:
            self.assertEqual(sorted(zf.namelist()),
                             ["GDQuietApp.exe", "GDQuietWatcher.exe", "_internal/ui/index.html", "launcher/GDQuiet.exe",
                              "launcher/version.txt", "version.txt"])
            self.assertEqual(zf.read("launcher/version.txt"), b"7")
        self.assertTrue((root / "dist" / "bundled" / "launcher" / "GDQuiet.exe").is_file())

    def test_real_launcher_has_a_version(self) -> None:
        import launcher

        self.assertGreaterEqual(launcher.LAUNCHER_VERSION, 2)


if __name__ == "__main__":
    unittest.main()
