from __future__ import annotations

import hashlib
import http.server
import io
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access)
from _helpers import some  # noqa: E402

import launcher  # noqa: E402
import launcher as L  # noqa: E402

FAKE_EXE = b"MZ" + b"\0" * 64


def app_zip(version: str, exe: bytes = FAKE_EXE, extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(L.APP_EXE, exe)
        zf.writestr(L.VERSION_FILE, version)
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


def make_app(folder: Path, version: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / L.APP_EXE).write_bytes(FAKE_EXE)
    (folder / L.VERSION_FILE).write_text(version)
    return folder


def release(tag: str, prerelease: bool = False, digest: str = "sha256:" + "a" * 64, with_app: bool = True) -> dict:
    assets: list[dict] = [{"name": "GDQuiet-Setup.exe", "browser_download_url": L.DOWNLOAD_PREFIX + f"{tag}/GDQuiet-Setup.exe"}]
    if with_app:
        assets.append({"name": L.APP_ASSET, "digest": digest, "size": 10,
                       "browser_download_url": L.DOWNLOAD_PREFIX + f"{tag}/{L.APP_ASSET}"})
    return {"tag_name": tag, "prerelease": prerelease, "draft": False, "assets": assets}


class VersionTests(unittest.TestCase):
    def test_compare(self) -> None:
        self.assertGreater(L.compare_versions("v6.0.1", "6.0.0"), 0)
        self.assertLess(L.compare_versions("6.0.0-beta.2", "6.0.0"), 0)
        self.assertGreater(L.compare_versions("6.0.0-beta.10", "6.0.0-beta.9"), 0)
        self.assertEqual(L.compare_versions("6.0", "6.0.0"), 0)
        self.assertLess(L.compare_versions("installer", "1.0.0"), 0)


class PickReleaseTests(unittest.TestCase):
    RELEASES = [release("installer"), release("v6.0.2-beta.1", prerelease=True), release("v6.0.1"),
                release("v6.0.0"), release("v5.5.1", with_app=False)]

    def test_newest_stable_with_the_app_file(self) -> None:
        pick = some(L.pick_release(self.RELEASES, "6.0.0", betas=False))
        self.assertEqual(pick["version"], "6.0.1")
        self.assertEqual(pick["sha256"], "a" * 64)

    def test_betas_only_when_switched_on(self) -> None:
        self.assertEqual(some(L.pick_release(self.RELEASES, "6.0.0", betas=True))["version"], "6.0.2-beta.1")

    def test_nothing_when_up_to_date(self) -> None:
        self.assertIsNone(L.pick_release(self.RELEASES, "6.0.1", betas=False))

    def test_target_tag_allows_going_back(self) -> None:
        self.assertEqual(some(L.pick_release(self.RELEASES, "6.0.2-beta.1", False, target_tag="v6.0.1"))["version"], "6.0.1")
        self.assertIsNone(L.pick_release(self.RELEASES, "6.0.1", False, target_tag="v5.5.1"))   # no app file

    def test_no_checksum_or_foreign_url_means_no_install(self) -> None:
        self.assertIsNone(L.pick_release([release("v7.0.0", digest="")], "6.0.0", False))
        bad = release("v7.0.0")
        bad["assets"][1]["browser_download_url"] = "https://evil.example/GDQuiet-App.zip"
        self.assertIsNone(L.pick_release([bad], "6.0.0", False))
        self.assertIsNone(L.pick_release({"message": "rate limited"}, "6.0.0", False))


class _Handler(http.server.BaseHTTPRequestHandler):
    payload = b""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.payload)))
        self.end_headers()
        self.wfile.write(self.payload)

    def log_message(self, format, *args):   # quiet test server
        pass


class InstallTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def _serve(self, payload: bytes) -> str:
        _Handler.payload = payload
        server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/GDQuiet-App.zip"

    def test_update_is_downloaded_checked_and_swapped_in(self) -> None:
        make_app(self.base / "app", "6.0.0")
        data = app_zip("6.0.1")
        update = {"version": "6.0.1", "url": self._serve(data), "sha256": hashlib.sha256(data).hexdigest(),
                  "size": len(data)}
        seen = []
        L.install_update(update, self.base, lambda d, t: seen.append((d, t)))
        self.assertEqual(L.read_version(self.base / "app"), "6.0.1")
        self.assertTrue(seen and seen[-1][0] == len(data))
        self.assertFalse((self.base / "app.old").exists())
        self.assertFalse((self.base / "app.new").exists())
        self.assertFalse((self.base / "download" / L.APP_ASSET).exists())

    def test_progress_reaches_100_then_gd_quiet_opens(self) -> None:
        make_app(self.base / "app", "6.0.0")
        data = app_zip("6.0.1")
        update = {"version": "6.0.1", "url": self._serve(data), "sha256": hashlib.sha256(data).hexdigest(),
                  "size": len(data)}
        at_launch = []
        updater = L.Updater(self.base, self.base / "bundled",
                            launch=lambda: at_launch.append((updater.step, updater.status, L.read_version(self.base / "app"))))
        with patch.object(L, "fetch_releases", return_value=[]), patch.object(L, "pick_release", return_value=update):
            updater.run()
        # Opened once, updated, with the bar not yet full: 100% is when GD Quiet's window shows.
        self.assertEqual(at_launch, [("open", "Opening GD Quiet", "6.0.1")])
        self.assertIs(updater.plan, L.UPDATE_PLAN)
        self.assertTrue(updater.launched and updater.downloading and not updater.failed)

    def test_with_no_update_the_bar_is_only_opening_from_0_to_100(self) -> None:
        # It started at 88% before (the share opening had after a download): it looked random.
        make_app(self.base / "app", "6.0.0")
        updater = L.Updater(self.base, self.base / "bundled", check=False, launch=lambda: None)
        updater.shown = True
        updater.expected_open_s = 4.0
        seen = []

        def opens(_proc, timeout_s=0):
            start = updater.step_since
            seen.append(updater.display_fraction(now=start))
            seen.append(updater.display_fraction(now=start + 4.0))
            seen.append(updater.display_fraction(now=start + 60.0))
            self.assertTrue(updater.showing_percent())
            return True

        saved = []
        with (
            patch.object(L, "wait_for_app_window", opens),
            patch.object(L.time, "sleep"),
            patch.object(L, "save_open_time", lambda base, secs: saved.append(secs)),
        ):
            updater.run()
        self.assertIs(updater.plan, L.OPEN_ONLY_PLAN)
        self.assertEqual(seen[0], 0.0)
        self.assertAlmostEqual(seen[1], L.TIMED_AT_USUAL, places=3)   # at the usual opening time
        self.assertEqual(seen[2], L.TIMED_CAP)                         # never 100% before the window is there
        self.assertEqual(updater.display_fraction(), 1.0)
        self.assertEqual(len(saved), 1)   # how long it took is remembered for next time

    def test_with_an_update_each_step_carries_on_from_the_last(self) -> None:
        updater = L.Updater(self.base, self.base / "bundled")
        updater.plan = L.UPDATE_PLAN
        self.assertFalse(updater.showing_percent())          # checking: no % yet
        reads = [updater.display_fraction()]
        updater._go("download")
        for done in (0, 25, 50, 100):
            updater._progress(done, 100)
            reads.append(updater.display_fraction())
        self.assertIn("Downloading: ", updater.detail)
        updater._unpacking()
        t0 = updater.step_since
        reads += [updater.display_fraction(now=t0), updater.display_fraction(now=t0 + 2), updater.display_fraction(now=t0 + 99)]
        updater._go("open")
        t1 = updater.step_since
        reads += [updater.display_fraction(now=t1), updater.display_fraction(now=t1 + 99)]
        updater._go("done")
        reads.append(updater.display_fraction())
        self.assertEqual(reads, sorted(reads), reads)          # never backwards, no jumps down
        self.assertEqual(reads[4], 0.75)                       # downloaded: 75%
        self.assertEqual(reads[5], 0.75)                       # installing starts there (it jumped to 86% before)
        self.assertLess(reads[7], 0.85)                        # and stays within its share
        self.assertEqual(reads[-1], 1.0)

    def test_bar_never_dips_back_at_the_end(self) -> None:
        # The window reads display_fraction() from another thread at any moment,
        # so every step at the end must keep the bar where it is or move it up.
        make_app(self.base / "app", "6.0.0")
        updater = L.Updater(self.base, self.base / "bundled", check=False, launch=lambda: None)
        updater.shown = True
        reads: list[float] = []
        original = L.Updater.__setattr__

        def spy(obj, name, value):
            original(obj, name, value)
            if obj is updater and name == "step_state" and updater.launched:
                reads.append(updater.display_fraction())

        def opened_after_a_while(_proc, timeout_s=0):
            updater.step_since -= 10.0      # GD Quiet took 10 s: the bar is near its cap
            return True

        with (
            patch.object(L, "wait_for_app_window", opened_after_a_while),
            patch.object(L.time, "sleep"),
            patch.object(L, "save_open_time"),
            patch.object(L.Updater, "__setattr__", spy),
        ):
            updater.run()
        self.assertEqual(reads[-1], 1.0)
        self.assertEqual(reads, sorted(reads), reads)

    def test_how_long_installing_took_is_remembered(self) -> None:
        make_app(self.base / "app", "6.0.0")
        data = app_zip("6.0.1")
        update = {"version": "6.0.1", "url": self._serve(data), "sha256": hashlib.sha256(data).hexdigest(),
                  "size": len(data)}
        saved = []
        updater = L.Updater(self.base, self.base / "bundled", launch=lambda: None)
        with patch.object(L, "fetch_releases", return_value=[]), patch.object(L, "pick_release", return_value=update), \
                patch.object(L, "save_seconds", lambda base, name, default, secs: saved.append(name)):
            updater.run()
        self.assertEqual(saved, [L.INSTALL_TIME_FILE])
        self.assertEqual(L.read_seconds(self.base, L.INSTALL_TIME_FILE, 4.0), 4.0)   # nothing saved yet: the usual

    def test_gd_quiet_is_let_forward_and_brought_to_the_front(self) -> None:
        make_app(self.base / "app", "6.0.0")
        order = []
        updater = L.Updater(self.base, self.base / "bundled", check=False, launch=lambda: order.append("launch"))
        updater.shown = True
        with (
            patch.object(L, "let_app_come_forward", lambda: order.append("allowed")),
            patch.object(L, "app_window", return_value=4242),
            patch.object(L, "bring_to_front", lambda hwnd: order.append(("front", hwnd))),
            patch.object(L.time, "sleep"),
            patch.object(L, "save_open_time"),
        ):
            updater.run()
        self.assertEqual(order, ["allowed", "launch", ("front", 4242)])   # allowed before it starts

    def test_a_minimized_window_is_left_minimized(self) -> None:
        class User32:
            def __init__(self, iconic):
                self.iconic, self.front = iconic, []

            def IsIconic(self, hwnd):
                return self.iconic

            def SetForegroundWindow(self, hwnd):
                self.front.append(hwnd)
                return 1

        import ctypes

        for iconic, want in ((True, []), (False, [77])):
            fake = User32(iconic)
            with patch.object(ctypes.windll, "user32", fake, create=True):
                L.bring_to_front(77)
            self.assertEqual(fake.front, want)
        self.assertFalse(L.bring_to_front(0))

    def test_open_time_is_remembered_and_averaged(self) -> None:
        self.assertEqual(L.read_open_time(self.base), L.DEFAULT_OPEN_S)
        L.save_open_time(self.base, 6.0)
        self.assertEqual(L.read_open_time(self.base), 6.0)
        L.save_open_time(self.base, 1.0)
        self.assertAlmostEqual(L.read_open_time(self.base), 4.0)
        L.save_open_time(self.base, 500.0)          # nonsense: ignored
        self.assertAlmostEqual(L.read_open_time(self.base), 4.0)

    def test_a_failed_update_says_so_and_opens_the_installed_version(self) -> None:
        make_app(self.base / "app", "6.0.0")
        data = app_zip("6.0.1")
        update = {"version": "6.0.1", "url": self._serve(data), "sha256": "0" * 64, "size": len(data)}
        statuses = []
        updater = L.Updater(self.base, self.base / "bundled", launch=lambda: statuses.append(updater.status))
        updater.shown = True
        with (
            patch.object(L, "fetch_releases", return_value=[]),
            patch.object(L, "pick_release", return_value=update),
            patch.object(L.time, "sleep", lambda _s: statuses.append(updater.status)),
            patch.object(L, "wait_for_app_window"),
        ):
            updater.run()
        self.assertTrue(updater.failed)
        self.assertEqual(statuses[0], "Couldn't update. Opening 6.0.0 instead")
        self.assertEqual(statuses[-1], "Opening GD Quiet")
        self.assertEqual(L.read_version(self.base / "app"), "6.0.0")

    def test_waits_for_the_app_window_but_not_if_it_closed(self) -> None:
        class Proc:
            def __init__(self, code):
                self.code = code

            def poll(self):
                return self.code

        # (app_window is patched: the real one would find a GD Quiet open on this PC.)
        with patch.object(L, "app_window", return_value=0):
            started = L.time.monotonic()
            self.assertFalse(L.wait_for_app_window(Proc(0), timeout_s=5))       # exited: don't hang
            self.assertLess(L.time.monotonic() - started, 1)
            self.assertFalse(L.wait_for_app_window(Proc(None), timeout_s=0.3))  # still starting: up to the timeout
        fronted = []
        with patch.object(L, "app_window", return_value=4242), patch.object(L, "bring_to_front", fronted.append):
            started = L.time.monotonic()
            self.assertTrue(L.wait_for_app_window(Proc(None), timeout_s=5))
            self.assertLess(L.time.monotonic() - started, 1)
        self.assertEqual(fronted, [4242])                                        # and put in front

    def test_wrong_checksum_keeps_the_installed_version(self) -> None:
        make_app(self.base / "app", "6.0.0")
        data = app_zip("6.0.1")
        update = {"version": "6.0.1", "url": self._serve(data), "sha256": "0" * 64, "size": len(data)}
        with self.assertRaises(L.LaunchError):
            L.install_update(update, self.base)
        self.assertEqual(L.read_version(self.base / "app"), "6.0.0")
        self.assertFalse(any((self.base / "download").glob("*")))

    def test_zip_that_isnt_the_app_or_escapes_is_refused(self) -> None:
        make_app(self.base / "app", "6.0.0")
        for data in (app_zip("6.0.1", exe=b"not an exe"), app_zip("6.0.9"),
                     app_zip("6.0.1", extra={"../evil.txt": b"x"})):
            update = {"version": "6.0.1", "url": self._serve(data), "sha256": hashlib.sha256(data).hexdigest(),
                      "size": len(data)}
            with self.assertRaises(L.LaunchError):
                L.install_update(update, self.base)
            self.assertEqual(L.read_version(self.base / "app"), "6.0.0")
        self.assertFalse((self.base.parent / "evil.txt").exists())

    def test_swap_is_undone_if_the_new_folder_cant_be_moved(self) -> None:
        live = make_app(self.base / "app", "6.0.0")
        new = make_app(self.base / "app.new", "6.0.1")
        real_rename = Path.rename

        def flaky(self_path, target):
            if self_path == new:
                raise OSError("locked")
            return real_rename(self_path, target)

        with patch.object(Path, "rename", flaky), self.assertRaises(L.LaunchError):
            L.swap_in(new, live)
        self.assertEqual(L.read_version(live), "6.0.0")

    def test_bundled_app_is_used_only_when_newer(self) -> None:
        bundle = make_app(self.base / "bundled", "6.0.0")
        live = self.base / "app"
        self.assertTrue(L.seed_from_bundle(bundle, live))        # fresh install
        self.assertEqual(L.read_version(live), "6.0.0")
        make_app(live, "6.0.3")                                   # launcher updated it since
        self.assertFalse(L.seed_from_bundle(bundle, live))       # reinstalling the old setup keeps 6.0.3
        self.assertEqual(L.read_version(live), "6.0.3")


class RunTests(unittest.TestCase):
    def test_args(self) -> None:
        self.assertEqual(L.parse_args(["--autostart", "--relaunch-after", "42", "--target-tag", "v6.0.0"]),
                         (42, "v6.0.0", ["--autostart"]))

    def test_offline_opens_the_installed_app(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            make_app(base / "bundled", "6.0.0")
            updater = L.Updater(base, base / "bundled")
            with patch.object(L, "fetch_releases", side_effect=OSError("offline")):
                updater.run()
            self.assertEqual(L.read_version(base / "app"), "6.0.0")
            self.assertTrue(updater.finished.is_set())

    def test_automatic_checks_off_skips_github_unless_install_update_was_clicked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            make_app(base / "app", "6.0.0")
            updater = L.Updater(base, base / "bundled", check=False)
            with patch.object(L, "fetch_releases") as fetch:
                updater.run()
            fetch.assert_not_called()
            settings = base / "config.json"
            settings.write_text('{"auto_check_updates": false}')
            with patch.object(L, "settings_path", return_value=settings):
                self.assertFalse(L.wants_update_checks())
                seen = []
                with (
                    patch.object(L, "data_dir", return_value=base),
                    patch.object(L, "launcher_dir", return_value=base),
                    patch.object(L, "app_is_running", return_value=False),
                    patch.object(L, "wait_for_exit"),
                    patch.object(L, "fetch_releases", side_effect=lambda: seen.append(1) or []),
                    patch.object(L, "_show_window", lambda u: u.finished.wait(5)),
                    patch.object(L.subprocess, "Popen"),
                ):
                    L.main([])
                    self.assertEqual(seen, [])                       # opened normally: no check
                    L.main(["--relaunch-after", "123"])
                    self.assertEqual(seen, [1])                      # "Install update": checks

    def test_opening_gd_quiet_always_checks_for_an_update(self) -> None:
        # Even with Geometry Dash open: GD Quiet isn't running yet, so nothing is muted.
        self.assertFalse(hasattr(L, "process_running"))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            make_app(base / "app", "6.0.0")
            seen = []
            with (
                patch.object(L, "data_dir", return_value=base),
                patch.object(L, "launcher_dir", return_value=base),
                patch.object(L, "app_is_running", return_value=False),
                patch.object(L, "wants_update_checks", return_value=True),
                patch.object(L, "fetch_releases", side_effect=lambda: seen.append(1) or []),
                patch.object(L, "_show_window", lambda u: u.finished.wait(5)),
                patch.object(L.subprocess, "Popen") as popen,
            ):
                L.main([])
            self.assertEqual(seen, [1])
            popen.assert_called_once()

    def test_main_starts_the_app_without_the_launchers_unpack_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            make_app(base / "app", "6.0.0")
            with (
                patch.object(L, "data_dir", return_value=base),
                patch.object(L, "launcher_dir", return_value=base),
                patch.object(L, "app_is_running", return_value=False),
                patch.object(L, "fetch_releases", return_value=[]),
                patch.object(L, "_show_window", lambda u: u.finished.wait(5)),
                patch.dict("os.environ", {"_MEIPASS2": "x", "_PYI_ARCHIVE_FILE": "y"}),
                patch.object(L.subprocess, "Popen") as popen,
            ):
                self.assertEqual(L.main(["--autostart"]), 0)
            args, kwargs = popen.call_args
            self.assertEqual(args[0], [str(base / "app" / L.APP_EXE), "--autostart"])
            self.assertNotIn("_MEIPASS2", kwargs["env"])
            self.assertNotIn("_PYI_ARCHIVE_FILE", kwargs["env"])


class HandOffTests(unittest.TestCase):
    """Opening the app directly (a taskbar pin) goes through the launcher, so it updates."""

    def _run(self, env: dict, launcher: Path | None = Path("C:/GD Quiet/GDQuiet.exe"), packaged: bool = True):
        import gdquiet
        import updater

        with (
            patch.dict("os.environ", env, clear=True),
            patch.object(updater, "is_packaged_executable", return_value=packaged),
            patch.object(updater, "launcher_path", return_value=launcher),
            patch.object(gdquiet.subprocess, "Popen") as popen,
            patch.object(gdquiet.sys, "argv", ["GDQuietApp.exe", "--autostart"]),
        ):
            handed = gdquiet.hand_off_to_launcher()
        return handed, popen

    def test_direct_start_hands_off_to_the_launcher_with_its_arguments(self) -> None:
        handed, popen = self._run({"PATH": "x", "_PYI_APPLICATION_HOME_DIR": "y"})
        self.assertTrue(handed)
        args, kwargs = popen.call_args
        self.assertEqual(args[0], [str(Path("C:/GD Quiet/GDQuiet.exe")), "--autostart"])
        self.assertEqual(kwargs["env"].get("GDQUIET_HANDOFF"), "1")
        self.assertNotIn("_PYI_APPLICATION_HOME_DIR", kwargs["env"])

    def test_no_hand_off_when_opened_by_the_launcher_or_it_could_loop(self) -> None:
        for env in ({"GDQUIET_LAUNCHER": "C:/GD Quiet/GDQuiet.exe"}, {"GDQUIET_LAUNCHER": ""}, {"GDQUIET_HANDOFF": "1"}):
            handed, popen = self._run(env)
            self.assertFalse(handed, env)
            popen.assert_not_called()

    def test_no_hand_off_without_a_launcher_or_from_source(self) -> None:
        self.assertFalse(self._run({}, launcher=None)[0])
        self.assertFalse(self._run({}, packaged=False)[0])

    def test_launcher_sets_the_variable_the_app_checks(self) -> None:
        with patch.object(L.subprocess, "Popen") as popen:
            L.start_app(Path("C:/x"), [])
        self.assertIn("GDQUIET_LAUNCHER", popen.call_args.kwargs["env"])


class UpdateRestartTests(unittest.TestCase):
    def test_launcher_waits_for_the_process_that_ends_last(self) -> None:
        import updater

        started: list[list[str]] = []
        with patch.object(updater, "_resolve_bootloader_parent_pid", return_value=9120), \
                patch.object(updater.subprocess, "Popen", side_effect=lambda args, **k: started.append(args)):
            updater.restart_through_launcher(Path("C:/GD Quiet/GDQuiet.exe"), 5864)
        self.assertEqual(started[0][1:3], ["--relaunch-after", "9120"])   # the PyInstaller parent, not 5864
        with patch.object(updater, "_resolve_bootloader_parent_pid", return_value=0), \
                patch.object(updater.subprocess, "Popen", side_effect=lambda args, **k: started.append(args)):
            updater.restart_through_launcher(Path("C:/GD Quiet/GDQuiet.exe"), 5864)
        self.assertEqual(started[1][1:3], ["--relaunch-after", "5864"])   # not packaged: this process


class InstallerScriptTests(unittest.TestCase):
    """installer/gdquiet.iss: what the permanent Setup checks and says about itself."""

    def setUp(self) -> None:
        self.iss = (Path(__file__).resolve().parent.parent / "installer" / "gdquiet.iss").read_text(encoding="utf-8")

    def test_windows_10_or_11_64_bit_only(self) -> None:
        self.assertIn("MinVersion=10.0", self.iss)
        self.assertIn("ArchitecturesAllowed=x64compatible", self.iss)
        self.assertIn("ArchitecturesInstallIn64BitMode=x64compatible", self.iss)

    def test_details_logging_and_no_admin(self) -> None:
        for line in ("VersionInfoProductName=GD Quiet", "VersionInfoDescription=GD Quiet Setup",
                     "VersionInfoVersion={#MyAppNumVersion}", "AppSupportURL=https://plugtopower.com/gdquiet",
                     "SetupLogging=yes", "PrivilegesRequired=lowest", "AppMutex=Local\\GDQuiet.SingleInstance"):
            self.assertIn(line, self.iss)
        self.assertNotIn("workers.dev", self.iss)

    def test_it_says_when_webview2_is_missing(self) -> None:
        self.assertIn("{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", self.iss)   # WebView2 Runtime's client ID
        self.assertIn("ssPostInstall", self.iss)
        self.assertIn("not WizardSilent", self.iss)                        # never asks in a silent install


class LauncherWindowTests(unittest.TestCase):
    def test_only_the_started_apps_visible_window_counts(self) -> None:
        import tkinter as tk

        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("no display")
        try:
            root.title("GD Quiet")
            root.geometry("200x100+-3000+-3000")   # off screen: still "visible" to Windows
            root.update()
            me = os.getpid()
            self.assertTrue(launcher.app_window_open(me))          # our process's visible "GD Quiet"
            self.assertFalse(launcher.app_window_open(4))          # another process: doesn't count
            root.withdraw()
            root.update()
            self.assertFalse(launcher.app_window_open(me))         # hidden: doesn't count
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
