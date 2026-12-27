from __future__ import annotations

import hashlib
import http.server
import io
import os
import subprocess
import sys
import tempfile
import threading
import time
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


class Proc:
    """A started GD Quiet: `code` None while it runs."""

    pid = 777

    def __init__(self, code: int | None) -> None:
        self.code = code

    def poll(self) -> int | None:
        return self.code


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

    def _update(self, version: str = "6.0.1", sha256: str = "") -> dict:
        data = app_zip(version)
        return {"version": version, "url": self._serve(data), "sha256": sha256 or hashlib.sha256(data).hexdigest(),
                "size": len(data)}

    def test_an_update_is_installed_then_gd_quiet_opens(self) -> None:
        make_app(self.base / "app", "6.0.0")
        at_launch = []
        updater = L.Updater(self.base, self.base / "bundled", quiet=True,
                            launch=lambda: at_launch.append((updater.step, updater.status, L.read_version(self.base / "app"))))
        with patch.object(L, "fetch_releases", return_value=[]), patch.object(L, "pick_release", return_value=self._update()):
            updater.run()
        # Opened once, updated, with the bar not yet full: 100% is when GD Quiet's window shows.
        self.assertEqual(at_launch, [("start", "Opening GD Quiet", "6.0.1")])
        self.assertIn("download", updater.plan)
        self.assertTrue(updater.launched and not updater.failed and not updater.updating)

    def test_the_bar_follows_what_gd_quiet_says_while_it_opens(self) -> None:
        make_app(self.base / "app", "6.0.0")
        said = [{"step": "settings", "done": 0, "total": 5, "label": "Settings"}, {"step": "settings", "done": 4, "total": 5, "label": "Your apps"},
                {"step": "window"}, {"step": "tabs", "done": 6, "total": 12, "label": "Goals"},
                {"step": "settings", "done": 1, "total": 5, "label": "late"}, {"step": "something new", "done": 1, "total": 2},
                {"step": "addons", "done": 1, "total": 2, "label": "Phone"}]
        seen = []

        class News:
            def read(self):
                return said.pop(0) if said else None

        updater = L.Updater(self.base, self.base / "bundled", check=False, launch=lambda: Proc(None), news=News())

        def window(_pid):
            seen.append((updater.step, updater.status, updater.detail, updater.display_fraction()))
            return 0 if said else 4242

        with patch.object(L, "app_window", window), patch.object(L, "bring_to_front"), patch.object(L.time, "sleep"):
            updater.run()
        self.assertEqual([s[0] for s in seen], ["start", "settings", "settings", "window", "tabs", "tabs", "tabs", "addons"])   # never back, unknown ones left out
        self.assertEqual(seen[4][1:3], ("Opening GD Quiet", "Getting your tabs ready: Goals"))
        bar = [s[3] for s in seen]
        self.assertEqual(bar, sorted(bar))
        plan = updater.plan
        self.assertAlmostEqual(seen[4][3], sum(plan["tabs"]) / 2, places=2)   # 6 of 12 tabs: half of their part
        self.assertEqual((updater.step, updater.display_fraction()), ("done", 1.0))

    def test_every_step_carries_on_from_the_last(self) -> None:
        for update in (False, True):
            plan = L.make_plan(L.OPENING_STEPS, update)
            order = ["close", "check", *(["download", "install"] if update else []), *L.OPENING_STEPS]
            self.assertEqual(list(plan), order)
            self.assertEqual(plan["close"][0], 0.0)
            self.assertAlmostEqual(plan["addons"][1], 1.0)
            for one, two in zip(order, order[1:]):
                self.assertAlmostEqual(plan[one][1], plan[two][0])
                self.assertLess(plan[one][0], plan[one][1])
        # GD Quiet's own steps get as much of the bar as they usually take here.
        slow = L.make_plan({**L.OPENING_STEPS, "tabs": 40.0}, False)["tabs"]
        self.assertGreater(slow[1] - slow[0], 0.7)

        updater = L.Updater(self.base, self.base / "bundled")
        updater.plan = L.make_plan(updater.times, True)
        updater._go("check")
        reads = [updater.display_fraction(now=updater.step_since), updater.display_fraction(now=updater.step_since + 60)]
        updater._go("download")
        for done in (0, 25, 50, 100):
            updater._progress(done * L.MAX_APP_BYTES // 300, 100 * L.MAX_APP_BYTES // 300)
            reads.append(updater.display_fraction())
        self.assertEqual(updater.detail, "Downloading: 100.0 MB of 100.0 MB")
        self.assertAlmostEqual(reads[-1], L.DOWNLOAD_END)
        updater._unpacking()
        self.assertEqual(updater.detail, "Installing")
        t0 = updater.step_since
        reads += [updater.display_fraction(now=t0), updater.display_fraction(now=t0 + 2), updater.display_fraction(now=t0 + 99)]
        updater._go("start")
        t1 = updater.step_since
        reads += [updater.display_fraction(now=t1), updater.display_fraction(now=t1 + 99)]
        updater._go("done")
        reads.append(updater.display_fraction())
        self.assertEqual(reads, sorted(reads), reads)   # never backwards
        self.assertEqual(reads[-1], 1.0)

    def test_bar_never_dips_back_at_the_end(self) -> None:
        # The window reads display_fraction() from another thread at any moment,
        # so every step at the end must keep the bar where it is or move it up.
        make_app(self.base / "app", "6.0.0")
        updater = L.Updater(self.base, self.base / "bundled", check=False, launch=lambda: Proc(None))
        reads: list[float] = []
        original = L.Updater.__setattr__

        def spy(obj, name, value):
            original(obj, name, value)
            if obj is updater and name in ("step_state", "count") and updater.launched:
                reads.append(updater.display_fraction())

        def opened_after_a_while(_proc):
            updater.step_since -= 10.0      # GD Quiet took 10 s: the bar is near its cap
            return True

        with patch.object(updater, "follow", opened_after_a_while), patch.object(L.time, "sleep"), \
                patch.object(L.Updater, "__setattr__", spy):
            updater.run()
        self.assertEqual(reads[-1], 1.0)
        self.assertEqual(reads, sorted(reads), reads)

    def test_how_long_installing_took_is_remembered(self) -> None:
        make_app(self.base / "app", "6.0.0")
        saved = []
        updater = L.Updater(self.base, self.base / "bundled", launch=lambda: None, quiet=True)
        with patch.object(L, "fetch_releases", return_value=[]), patch.object(L, "pick_release", return_value=self._update()), \
                patch.object(L, "save_seconds", lambda base, name, default, secs: saved.append(name)):
            updater.run()
        self.assertEqual(saved, [L.INSTALL_TIME_FILE])
        self.assertEqual(L.read_seconds(self.base, L.INSTALL_TIME_FILE, 4.0), 4.0)   # nothing saved yet: the usual

    def test_how_long_each_step_took_is_remembered_but_not_after_an_update(self) -> None:
        make_app(self.base / "app", "6.0.0")
        clock = [100.0]

        def follow(updater):
            def run(_proc):
                for step, took in (("settings", 5.0), ("window", 2.0), ("tabs", 1.0)):
                    clock[0] += took   # (how long the step before it took)
                    updater.heard({"step": step})
                clock[0] += 0.5
                return True
            return run

        for update in (None, self._update()):
            updater = L.Updater(self.base, self.base / "bundled", launch=lambda: Proc(None))
            with patch.object(L.time, "monotonic", lambda: clock[0]), patch.object(L.time, "sleep"), \
                    patch.object(updater, "follow", follow(updater)), \
                    patch.object(L, "fetch_releases", return_value=[]), patch.object(L, "pick_release", return_value=update):
                updater.run()
            if update is None:
                times = L.read_opening_times(self.base)
                self.assertEqual((times["start"], times["settings"], times["window"], times["tabs"]), (5.0, 2.0, 1.0, 0.5))
                self.assertEqual(times["addons"], 0.1)   # (none here)
        self.assertEqual(L.read_opening_times(self.base), times)   # the first start after an update is slower: not learned from
        L.save_opening_times(self.base, {"start": 10.0})
        self.assertAlmostEqual(L.read_opening_times(self.base)["start"], 7.0)   # averaged
        (self.base / L.OPENING_TIMES_FILE).write_text('{"start": "x", "tabs": NaN}')
        self.assertEqual(L.read_opening_times(self.base), L.OPENING_STEPS)      # a damaged file: the usual

    def test_gd_quiet_is_let_forward_and_brought_to_the_front(self) -> None:
        make_app(self.base / "app", "6.0.0")
        order = []

        def start():
            order.append("launch")
            return Proc(None)

        updater = L.Updater(self.base, self.base / "bundled", check=False, launch=start)
        with (
            patch.object(L, "let_app_come_forward", lambda: order.append("allowed")),
            patch.object(L, "app_window", return_value=4242),
            patch.object(L, "bring_to_front", lambda hwnd: order.append(("front", hwnd))),
            patch.object(L.time, "sleep"),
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

    def test_a_failed_update_says_so_and_opens_the_installed_version(self) -> None:
        make_app(self.base / "app", "6.0.0")
        statuses = []

        def start():
            statuses.append(updater.status)

        updater = L.Updater(self.base, self.base / "bundled", launch=start)
        updater.shown = True
        with (
            patch.object(L, "fetch_releases", return_value=[]),
            patch.object(L, "pick_release", return_value=self._update(sha256="0" * 64)),
            patch.object(L.time, "sleep", lambda _s: statuses.append((updater.failed, updater.status))),
        ):
            updater.run()
        self.assertEqual(statuses[0], (True, "Couldn't update. Opening 6.0.0 instead"))
        self.assertEqual(statuses[1], "Opening GD Quiet")
        self.assertFalse(updater.failed)   # (from then on it's opening as usual)
        self.assertEqual(L.read_version(self.base / "app"), "6.0.0")

    def test_waits_for_the_app_window_but_not_if_it_closed(self) -> None:
        updater = L.Updater(self.base, self.base / "bundled")
        self.assertFalse(updater.follow(None))
        # (app_window is patched: the real one would look at this PC's windows.)
        with patch.object(L, "app_window", return_value=0):
            started = L.time.monotonic()
            self.assertFalse(updater.follow(Proc(0)))           # exited: don't hang
            with patch.object(L, "APP_SILENT_S", 0.3):
                self.assertFalse(updater.follow(Proc(None)))    # still starting, but nothing heard for too long
            self.assertLess(L.time.monotonic() - started, 10)   # (0.3 s; more on a busy PC, but never the full minute)
        fronted = []
        with patch.object(L, "app_window", return_value=4242), patch.object(L, "bring_to_front", fronted.append):
            self.assertTrue(updater.follow(Proc(None)))
        self.assertEqual(fronted, [4242])                       # and put in front
        # ...unless GD Quiet says it's staying behind (past your mute % in a level).
        updater.news = type("News", (), {"read": lambda self: {"step": "window", "behind": True}})()
        with patch.object(L, "app_window", return_value=4242), patch.object(L, "bring_to_front", fronted.append):
            self.assertTrue(updater.follow(Proc(None)))
        self.assertEqual(fronted, [4242])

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

        with patch.object(Path, "rename", flaky), patch.object(L, "SWAP_RETRY_S", 0.3), self.assertRaises(L.LaunchError):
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


class OpenedAgainTests(unittest.TestCase):
    """Closed and opened again right away: the last GD Quiet still needs a few seconds to finish. (It was
    taken for one that's open, and no loading window showed.)"""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        make_app(self.base / "app", "6.0.0")

    def open(self, running: list[bool], closing: bool) -> tuple[list, list, list]:
        """GD Quiet opened with the launcher: what its window said, how each start was asked for, and whether
        the last one was still there then. `running`: what each look at it finds (the last one stays)."""
        said, started = [], []

        def there() -> bool:
            return running.pop(0) if len(running) > 1 else running[0]

        def window(updater: L.Updater) -> None:
            before = L.Updater._go

            def go(self, step: str) -> None:
                before(self, step)
                said.append((step, self.status))

            with patch.object(L.Updater, "_go", go):
                self.assertTrue(updater.finished.wait(10))

        def start(_live, args, opening=""):
            started.append((args, bool(opening), there()))
            return Proc(None)

        with patch.object(L, "app_is_running", there), patch.object(L, "app_is_closing", return_value=closing), patch.object(L, "_show_window", window), \
                patch.object(L, "start_app", start), patch.object(L, "app_window", return_value=4242), patch.object(L, "bring_to_front"), \
                patch.object(L, "remember_launcher"), patch.object(L, "fetch_releases", return_value=[]), patch.object(L, "data_dir", return_value=self.base), \
                patch.object(L, "CLOSING_WAIT_S", 0.3), patch.object(L, "DONE_HOLD_S", 0.0):
            self.assertEqual(L.main([]), 0)
        return said, started, running

    def test_the_window_waits_for_the_last_one_then_shows_it_opening(self) -> None:
        said, started, _ = self.open([True, True, True, True, False], closing=True)
        self.assertEqual(started, [([], True, False)])   # once it was gone, and with somewhere to say how far it is
        self.assertIn(("start", "Opening GD Quiet"), said)
        self.assertLess([s for s, _ in said].index("check"), [s for s, _ in said].index("start"), "and it still looks for an update")

    def test_one_thats_really_open_just_comes_forward(self) -> None:
        said, started, _ = self.open([True], closing=False)
        self.assertEqual((said, started), ([], [([], False, True)]))

    def test_one_that_never_finishes_isnt_waited_for_forever(self) -> None:
        with patch.object(L.wait_until_closed, "__defaults__", (0.3,)):
            _said, started, _ = self.open([True], closing=True)
        self.assertEqual([args for args, _opening, _there in started], [[]])

    def test_gd_quiet_says_so_as_it_closes(self) -> None:
        import ctypes

        import single_instance as S

        self.assertEqual((L.CLOSING_EVENT, L.MUTEX_NAME), (S.CLOSING_EVENT, S.MUTEX_NAME))
        name = f"Local\\gdq-test-closing-{os.getpid()}"
        with patch.object(S, "CLOSING_EVENT", name), patch.object(L, "CLOSING_EVENT", name), patch.object(S, "_closing", None):
            self.assertFalse(L.app_is_closing())
            S.say_closing()
            S.say_closing()   # (each way of closing says it: once is enough)
            self.assertTrue(L.app_is_closing())
            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(S._closing))   # (Windows does, once it has closed)
            self.assertFalse(L.app_is_closing())


class TwiceInARowTests(unittest.TestCase):
    """A double-click on the pin: two launchers at once both installed the update, and got in each
    other's way (it failed, and the old version opened). The second now leaves it to the first."""

    def setUp(self) -> None:
        for name, value in (("LAUNCHER_MUTEX", f"Local\\gdq-test-twice-{os.getpid()}-{id(self)}"), ("OTHER_WAIT_S", 0.3)):
            p = patch.object(L, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(L.let_go)

    def first(self):
        """Another launcher at work. Call what's returned when it ends."""
        import ctypes

        k32 = ctypes.WinDLL("kernel32")
        k32.CreateMutexW.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(k32.CreateMutexW(None, False, L.LAUNCHER_MUTEX))
        return lambda: k32.CloseHandle(handle)

    def test_the_only_one_goes_on(self) -> None:
        for _ in range(2):   # (and the next one, once it's done)
            began = time.monotonic()
            self.assertFalse(L.another_is_opening_it())
            self.assertLess(time.monotonic() - began, 0.2)
            self.assertTrue(L._ours)
            L.let_go()
            self.assertIsNone(L._ours)

    def test_one_with_no_window_isnt_left_to_it(self) -> None:
        end = self.first()
        began = time.monotonic()
        self.assertFalse(L.another_is_opening_it())   # (it'd look like nothing happened)
        self.assertGreaterEqual(time.monotonic() - began, 0.25)
        self.assertIsNone(L._ours)
        threading.Timer(0.1, end).start()             # ...and one that ends meanwhile isn't waited for
        with patch.object(L, "OTHER_WAIT_S", 5.0):
            began = time.monotonic()
            self.assertFalse(L.another_is_opening_it())
        self.assertLess(time.monotonic() - began, 2.0)
        self.assertTrue(L._ours)

    def test_it_does_nothing_more_itself(self) -> None:
        with patch.object(L, "another_is_opening_it", return_value=True), patch.object(L, "_open_it", return_value=7) as opened:
            self.assertEqual(L.main([]), 0)
            self.assertEqual(L.main(["--autostart"]), 0)
            opened.assert_not_called()
            self.assertEqual(L.main(["--relaunch-after", "123"]), 7)   # GD Quiet restarting counts on it
        with patch.object(L, "_open_it", side_effect=lambda *_a: self.assertTrue(L._ours)):
            L.main([])                                                 # held all along, and let go of at the end
        self.assertIsNone(L._ours)


class BlockedTests(unittest.TestCase):
    """Windows or an antivirus doesn't let GD Quiet start: it was Python's raw error box."""

    def _main(self, popen, args: list[str] | None = None, running: bool = False, language: str = "") -> tuple[int, list[str], list[float]]:
        told: list[str] = []
        waits: list[float] = []
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            make_app(base / "app", "6.0.0")
            with (
                patch.object(L, "data_dir", return_value=base),
                patch.object(L, "launcher_dir", return_value=base),
                patch.object(L, "app_is_running", return_value=running),
                patch.object(L, "app_is_closing", return_value=False),
                patch.object(L, "fetch_releases", return_value=[]),
                patch.object(L, "_settings", return_value={"language": language}),
                patch.object(L, "_language", ""),
                patch.object(L, "_show_window", lambda u: u.finished.wait(5)),
                patch.object(L, "_tell", told.append),
                patch.object(L, "app_window", return_value=1),
                patch.object(L.time, "sleep", waits.append),
                patch.object(L.subprocess, "Popen", side_effect=popen),
            ):
                code = L.main(args or [])
            self.log = (base / L.LOG_FILE).read_text(encoding="utf-8") if (base / L.LOG_FILE).is_file() else ""
        return code, told, waits

    def test_blocked_for_a_moment_it_tries_again(self) -> None:
        code, told, waits = self._main([PermissionError(13, "in use"), object()])
        self.assertEqual((code, told, waits[:1]), (0, [], [L.START_AGAIN_S[0]]))

    def test_blocked_for_good_it_says_what_to_do(self) -> None:
        for running in (False, True):   # (also when it's already open, and only has to come forward)
            code, told, waits = self._main(OSError(225, "the file contains a virus"), running=running)
            self.assertEqual((code, len(told), waits), (1, 1, list(L.START_AGAIN_S)))
            for part in ("didn't let GD Quiet open", L.DOWNLOAD_PAGE, "(the file contains a virus)"):
                self.assertIn(part, told[0])
            self.assertIn("Windows didn't start GD Quiet: the file contains a virus", self.log)

    def test_in_the_players_language(self) -> None:
        _code, told, _waits = self._main(OSError(225, "x"), language="es")
        self.assertIn("Permite GD Quiet en tu antivirus", told[0])


class HandOffTests(unittest.TestCase):
    """Opening the app directly (a taskbar pin) goes through the launcher, so it updates."""

    def _run(self, env: dict, launcher: Path | None = Path("C:/GD Quiet/GDQuiet.exe"), packaged: bool = True, args: tuple = ("--autostart",)):
        import gdquiet

        with (
            patch.dict("os.environ", env, clear=True),
            patch.object(gdquiet.sys, "frozen", packaged, create=True),
            patch.object(gdquiet, "installed_launcher", return_value=launcher),
            patch.object(gdquiet, "ctypes"),
            patch.object(gdquiet.subprocess, "Popen") as popen,
            patch.object(gdquiet.sys, "argv", ["GDQuietApp.exe", *args]),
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
        for check in ("--self-check", "--check-imports"):   # (the release build trying this very copy)
            self.assertFalse(self._run({}, args=(check,))[0])

    def test_the_same_launcher_the_rest_of_gd_quiet_finds(self) -> None:
        import gdquiet
        import updater

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "GDQuiet").mkdir()
            app, launcher, noted = base / "GDQuietApp.exe", base / "GD Quiet" / "GDQuiet.exe", base / "GDQuiet" / "launcher.txt"
            launcher.parent.mkdir()
            app.write_bytes(b"MZ")
            launcher.write_bytes(b"MZ")
            with patch.dict("os.environ", {"LOCALAPPDATA": tmp}), patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(app)):
                os.environ.pop("GDQUIET_LAUNCHER", None)
                self.assertEqual((gdquiet.installed_launcher(), updater.launcher_path()), (None, None))
                for text, found in ((str(launcher), launcher), (f"{launcher}\n", launcher), (str(app), None), (str(base / "gone.exe"), None), ("", None)):
                    noted.write_text(text, encoding="utf-8")
                    self.assertEqual((gdquiet.installed_launcher(), updater.launcher_path()), (found, found), text)

    def test_from_a_pin_nothing_of_gd_quiets_is_loaded_and_no_start_is_counted(self) -> None:
        # (Counted as a start that didn't finish, twice, it put an update aside: beta_overlay.MAX_UNFINISHED.)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "GDQuiet").mkdir()
            does_nothing = Path(os.environ["SystemRoot"]) / "System32" / "hostname.exe"
            (Path(tmp) / "GDQuiet" / "launcher.txt").write_text(str(does_nothing), encoding="utf-8")
            app = Path(__file__).resolve().parent.parent / "app"
            code = (f"import runpy, sys; sys.path.insert(0, {str(app)!r}); sys.argv = ['GDQuietApp.exe']; sys.frozen = True\n"
                    f"try: runpy.run_path({str(app / 'gdquiet.py')!r}, run_name='__main__')\n"
                    "except SystemExit as end: print(end.code, sorted({'beta_overlay', 'opening', 'updater', 'web_ui'} & set(sys.modules)))")
            env = {k: v for k, v in os.environ.items() if not k.startswith("GDQUIET")}
            got = subprocess.run([sys.executable, "-c", code], env={**env, "LOCALAPPDATA": tmp, "APPDATA": tmp}, capture_output=True, text=True, timeout=60)
            self.assertEqual(got.stdout.strip(), "0 []", got.stderr[-800:])
            self.assertEqual([p.name for p in (Path(tmp) / "GDQuiet").iterdir()], ["launcher.txt"])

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
