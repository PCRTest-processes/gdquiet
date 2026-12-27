"""Heart rate: Pulsoid readings, local storage and stats, the terms gate, Save online."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)

from _helpers import make_app, some  # noqa: E402

import config  # noqa: E402
import heart_rate as hr  # noqa: E402
import online_api  # noqa: E402


class PulsoidTests(unittest.TestCase):
    def test_latest_reading_and_its_answers(self) -> None:
        with patch.object(hr, "_request", return_value=(200, {"measured_at": 1_700_000_000_000, "data": {"heart_rate": 87}})):
            self.assertEqual(hr.latest_bpm("t"), (87, 1_700_000_000.0))
        with patch.object(hr, "_request", return_value=(412, {"error_code": 7000})):
            self.assertIsNone(hr.latest_bpm("t"))                     # no monitor sending
        with patch.object(hr, "_request", return_value=(200, {"measured_at": 1, "data": {"heart_rate": 999}})):
            self.assertIsNone(hr.latest_bpm("t"))                     # a sensor glitch
        with patch.object(hr, "_request", return_value=(401, None)):
            with self.assertRaises(hr.PulsoidError) as err:
                hr.latest_bpm("t")
            self.assertTrue(err.exception.auth)

    def test_a_token_must_be_able_to_read_heart_rate(self) -> None:
        with patch.object(hr, "_request", return_value=(200, {"scopes": ["profile:read"]})):
            with self.assertRaises(hr.PulsoidError):
                hr.validate_token("t")
        with patch.object(hr, "_request", return_value=(200, {"scopes": [hr.SCOPE]})):
            self.assertEqual(hr.validate_token("t")["scopes"], [hr.SCOPE])

    def test_connecting_through_pulsoid_needs_a_client_id(self) -> None:
        login = hr.DeviceLogin(client_id="")
        login.start(lambda _t: None)
        self.assertEqual(login.status, "failed")


class StoreTests(unittest.TestCase):
    def test_attempts_and_stats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = hr.HeartRateStore(Path(tmp) / "hr.db")
            t0 = time.time() - 100
            for i in range(40):   # a run from 0% to 39%, heart rate climbing
                store.add_sample(t0 + i, 80 + i, "id:18", float(i), True)
            for i in range(5):    # menus
                store.add_sample(t0 + 50 + i, 70, "", None, False)
            got = store.add_attempt("id:18", "Theory of Everything 2", t0, t0 + 39, 0.0, 39.0, True, False)
            assert got is not None
            self.assertEqual((got["max_bpm"], got["end_bpm"]), (119, 119))
            self.assertIsNone(store.add_attempt("id:1", "x", t0 + 1000, t0 + 1001, 0.0, 1.0, True, False))   # no readings
            levels = store.levels()
            self.assertEqual(levels[0]["key"], "id:18")
            self.assertEqual(levels[0]["death_bpm"], 119)
            detail = store.level_detail("id:18")
            self.assertEqual(detail["by_pct"][0]["from"], 0.0)
            self.assertLess(detail["by_pct"][0]["avg"], detail["by_pct"][-1]["avg"])
            session = store.session(t0 - 1)
            self.assertEqual(session["menus_avg"], 70.0)
            self.assertGreater(session["playing_avg"], 80)
            up = store.summary_for_upload()
            self.assertNotIn("samples", up)                           # a summary, never every reading
            self.assertEqual(up["levels"][0]["name"], "Theory of Everything 2")
            self.assertEqual(len(store.recent(600, now=t0 + 60)), 45)
            store.delete_all()
            self.assertEqual(store.levels(), [])
            store.close()

    def test_monitor_stores_readings_with_what_was_happening(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = hr.HeartRateStore(Path(tmp) / "hr.db")
            now = time.time()
            mon = hr.HeartRateMonitor(store, lambda: ("pulsoid", "tok"), lambda: True, lambda: ("id:18", "ToE 2", 55.5, True))
            ticks = iter(range(1, 10_000))   # Pulsoid sends a new reading (a new measured_at) each time
            with patch.object(hr, "latest_bpm", side_effect=lambda _t: (101, now + next(ticks))),                     patch.object(hr, "POLL_S", 0.05):
                mon.start()
                deadline = time.monotonic() + 3
                while mon.live_bpm is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                mon.stop()
                time.sleep(0.2)
            self.assertEqual(mon.live_bpm, 101)
            self.assertEqual(store.recent(60)[-1][1:], [101, 1])
            store.close()

    def test_nothing_is_read_while_switched_off(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = hr.HeartRateStore(Path(tmp) / "hr.db")
            mon = hr.HeartRateMonitor(store, lambda: ("pulsoid", "tok"), lambda: False, lambda: ("", "", None, False))
            with patch.object(hr, "latest_bpm", side_effect=AssertionError("asked Pulsoid while off")):
                mon.start()
                time.sleep(0.3)
                mon.stop()
            self.assertEqual(mon.status, "off")
            store.close()


class BluetoothTests(unittest.TestCase):
    def test_heart_rate_measurement(self) -> None:
        self.assertEqual(hr.parse_hr_measurement(bytes([0x00, 72])), 72)            # 8-bit
        self.assertEqual(hr.parse_hr_measurement(bytes([0x01, 0x8C, 0x00])), 140)   # 16-bit
        self.assertEqual(hr.parse_hr_measurement(bytes([0x16, 95, 0x10, 0x03])), 95)  # with RR intervals after it
        self.assertIsNone(hr.parse_hr_measurement(bytes([0x06, 0])))                 # no contact: 0
        self.assertIsNone(hr.parse_hr_measurement(b""))

    def test_monitor_reads_a_bluetooth_monitor(self) -> None:
        class FakeBT:
            def __init__(self, address: str) -> None:
                self.address, self.status, self.message = address, "live", ""
                self.stopped = False

            def latest(self):
                return 88, time.time()

            def stop(self) -> None:
                self.stopped = True

        with tempfile.TemporaryDirectory() as tmp:
            store = hr.HeartRateStore(Path(tmp) / "hr.db")
            mon = hr.HeartRateMonitor(store, lambda: ("bluetooth", "AA:BB"), lambda: True, lambda: ("", "", None, False))
            with patch.object(hr, "BluetoothHeartRate", FakeBT), patch.object(hr, "POLL_S", 0.05),                     patch.object(hr, "latest_bpm", side_effect=AssertionError("asked Pulsoid")):
                mon.start()
                deadline = time.monotonic() + 3
                while mon.live_bpm is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                mon.stop()
                time.sleep(0.2)
            self.assertEqual(mon.live_bpm, 88)
            self.assertEqual(mon.status, "live")
            self.assertTrue(store.recent(60))
            store.close()


class WidgetTests(unittest.TestCase):
    def test_widget_links(self) -> None:
        self.assertEqual(hr.check_widget_url(" pulsoid.net/widget/view/abc "), "https://pulsoid.net/widget/view/abc")
        self.assertEqual(hr.check_widget_url("https://app.hyperate.io/1A2B"), "https://app.hyperate.io/1A2B")
        for bad in ("", "http://pulsoid.net/widget/view/abc", "file:///C:/x.html", "https://localhost/x",
                    "https://192.168.1.5/x", "javascript:alert(1)", "https://nodot/x"):
            with self.assertRaises(ValueError, msg=bad):
                hr.check_widget_url(bad)

    def test_reads_the_number_a_widget_shows(self) -> None:
        shown = [None, 72, 74.0, True, "x", 999, 75]

        class Page:
            closed = False

            def evaluate(self, js: str):
                assert "querySelectorAll" in js
                return shown.pop(0) if shown else 75

            def close(self) -> None:
                Page.closed = True

        opened = []
        with patch.object(hr.WidgetHeartRate, "READ_S", 0.01):
            w = hr.WidgetHeartRate("https://pulsoid.net/widget/view/abc", lambda url: opened.append(url) or Page())
            seen = set()
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and (len(seen) < 3 or shown):
                r = w.latest()
                if r:
                    seen.add(r[0])
                time.sleep(0.002)
            w.stop()
        self.assertEqual(opened, ["https://pulsoid.net/widget/view/abc"])
        self.assertTrue({72, 74, 75} <= seen)            # True, "x" and 999 are never readings
        self.assertNotIn(1, seen)
        self.assertNotIn(999, seen)
        self.assertEqual(w.status, "live")
        self.assertTrue(Page.closed)

    def test_reloads_a_widget_that_stops_showing_a_number(self) -> None:
        opened = []

        class Page:
            def evaluate(self, js: str):
                return None

            def close(self) -> None:
                pass

        with patch.object(hr.WidgetHeartRate, "READ_S", 0.01), patch.object(hr.WidgetHeartRate, "RELOAD_AFTER_S", 0.1),                 patch.object(hr.WidgetHeartRate, "NO_DATA_AFTER_S", 0.05):
            w = hr.WidgetHeartRate("https://x.example/w", lambda url: opened.append(url) or Page())
            time.sleep(1.5)
            w.stop()
        self.assertGreaterEqual(len(opened), 2)
        self.assertIsNone(w.latest())

    def test_monitor_reads_a_widget_link(self) -> None:
        class Page:
            def evaluate(self, js: str):
                return 91

            def close(self) -> None:
                pass

        with tempfile.TemporaryDirectory() as tmp:
            store = hr.HeartRateStore(Path(tmp) / "hr.db")
            mon = hr.HeartRateMonitor(store, lambda: ("widget", "https://x.example/w"), lambda: True,
                                      lambda: ("", "", None, False), open_page=lambda url: Page())
            with patch.object(hr, "POLL_S", 0.05), patch.object(hr.WidgetHeartRate, "READ_S", 0.02):
                mon.start()
                deadline = time.monotonic() + 3
                while mon.live_bpm is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                mon.stop()
                time.sleep(0.2)
            self.assertEqual(mon.live_bpm, 91)
            self.assertTrue(store.recent(60))
            store.close()



class WidgetSpeedTests(unittest.TestCase):
    def test_read_fast_but_saved_once_a_second(self) -> None:
        self.assertLessEqual(hr.WidgetHeartRate.READ_S, 0.25)
        self.assertLessEqual(hr.READER_POLL_S, 0.25)
        values = iter(range(60, 200))

        class Page:
            def evaluate(self, js):
                return next(values, 199)

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            store = hr.HeartRateStore(Path(tmp) / "hr.db")
            mon = hr.HeartRateMonitor(store, lambda: ("widget", "https://x.example/w"), lambda: True,
                                      lambda: ("", "", None, False), open_page=lambda url: Page())
            with patch.object(hr.WidgetHeartRate, "READ_S", 0.05), patch.object(hr, "READER_POLL_S", 0.05):
                started = time.monotonic()
                mon.start()
                time.sleep(2.2)
                mon.stop()
                time.sleep(0.2)
                took = time.monotonic() - started         # (longer than that on a busy PC)
            rows = store.recent(60)
            store.close()
            self.assertGreaterEqual(len(rows), 2)
            self.assertLessEqual(len(rows), int(took) + 1)   # ~40 readings came in: saved once a second

    def test_run_web_app_turns_off_hidden_page_throttling(self) -> None:
        src = (APP_DIR / "web_ui.py").read_text(encoding="utf-8")
        self.assertIn("--disable-background-timer-throttling", src)
        self.assertIn("__gdqHrEl", hr.WIDGET_READ_JS)     # remembers where the number is

class AppTests(unittest.TestCase):
    def test_terms_first_then_local_only_until_save_online(self) -> None:
        web_ui, app, done = make_app()
        try:
            api = web_ui.WebApi(app)
            h = api.get_heart()
            self.assertFalse(h["accepted"])
            self.assertNotIn("levels", h)                             # nothing before the terms are accepted
            api.heart_set_enabled(True)
            self.assertFalse(app.cfg["heart_rate_enabled"])           # can't switch on before accepting
            api.heart_accept(True)
            # The page can't set the token (or the online key) through set_setting.
            api.set_setting("pulsoid_token_enc", "abc")
            self.assertEqual(app.cfg["pulsoid_token_enc"], "")
            with patch("app_heart.validate_token", return_value={"scopes": [hr.SCOPE]}):
                api.heart_set_token("  secret-token  ")
            self.assertEqual(app._pulsoid_token(), "secret-token")
            self.assertNotIn("secret-token", app.cfg["pulsoid_token_enc"])   # stored encrypted
            self.assertTrue(app.cfg["heart_rate_enabled"])
            self.assertNotIn("pulsoid_token_enc", api.get_state(False, True)["cfg"])
            # Save online: a summary, and the returned key kept encrypted.
            sent = []
            os.environ.pop("GDQUIET_NO_ONLINE_API", None)
            try:
                with patch.object(online_api, "post_json", side_effect=lambda u, b, ua, timeout_s=15.0: sent.append(b) or {"id": "a" * 20, "key": "k" * 48}):
                    h = api.heart_save_online()
            finally:
                os.environ["GDQUIET_NO_ONLINE_API"] = "1"
            self.assertEqual(set(sent[0]), {"summary"})
            self.assertTrue(h["online"]["url"].endswith("/heart/" + "a" * 20))
            self.assertEqual(app._secret("heart_online_key_enc"), "k" * 48)
            # Withdrawing consent switches it off.
            api.heart_accept(False)
            self.assertFalse(app.cfg["heart_rate_enabled"])
        finally:
            done()

    def test_picking_a_bluetooth_monitor(self) -> None:
        web_ui, app, done = make_app()
        try:
            api = web_ui.WebApi(app)
            api.heart_accept(True)
            self.assertEqual(app._heart_source(), ("", ""))                  # nothing picked yet
            with patch("app_heart.scan_heart_monitors", return_value=[{"address": "AA:BB", "name": "Polar H10", "rssi": -60}]):
                h = api.heart_scan()
            self.assertEqual(h["scan"]["devices"][0]["name"], "Polar H10")
            h = api.heart_use_device("AA:BB", "Polar H10")
            self.assertEqual(app._heart_source(), ("bluetooth", "AA:BB"))
            self.assertTrue(app.cfg["heart_rate_enabled"])
            self.assertEqual(h["device"]["name"], "Polar H10")
            api.heart_set_source("pulsoid")
            self.assertEqual(app._heart_source(), ("", ""))                  # no Pulsoid token
            with patch("app_heart.scan_heart_monitors", side_effect=OSError("no adapter")):
                self.assertTrue(api.heart_scan()["scan"]["error"])
        finally:
            done()

    def test_widget_link_is_kept_encrypted(self) -> None:
        web_ui, app, done = make_app()
        try:
            api = web_ui.WebApi(app)
            api.heart_accept(True)
            api.set_setting("heart_widget_url_enc", "abc")
            self.assertEqual(app.cfg["heart_widget_url_enc"], "")        # only heart_set_widget sets it
            api.heart_set_widget("http://pulsoid.net/widget/view/x")
            self.assertEqual(app._heart_source(), ("", ""))              # refused: not https
            h = api.heart_set_widget("pulsoid.net/widget/view/secret-id")
            self.assertEqual(app._heart_source(), ("widget", "https://pulsoid.net/widget/view/secret-id"))
            self.assertNotIn("secret-id", app.cfg["heart_widget_url_enc"])
            self.assertEqual(h["widget"], {"set": True, "host": "pulsoid.net"})
            self.assertNotIn("heart_widget_url_enc", api.get_state(False, True)["cfg"])
            self.assertNotIn("secret-id", str(h))
            with self.assertRaises(RuntimeError):
                app._open_widget_page("https://pulsoid.net/widget/view/secret-id")   # no window yet
            api.heart_forget_widget()
            self.assertEqual(app._heart_source(), ("", ""))
        finally:
            done()

    def test_only_known_links_open(self) -> None:
        _web_ui, app, done = make_app()
        try:
            with patch("web_ui.webbrowser.open") as opened:
                self.assertTrue(app.open_url("https://pulsoid.net/ui/keys"))
                self.assertFalse(app.open_url("https://evil.example/"))
                self.assertFalse(app.open_url("file:///C:/Windows/System32/calc.exe"))
            self.assertEqual(opened.call_count, 1)
        finally:
            done()

    def test_bpm_on_the_overlay_only_when_on(self) -> None:
        _web_ui, app, done = make_app()
        try:
            app.heart.bpm, app.heart.measured_at = 99, time.time()
            self.assertIsNone(app._get_obs_overlay_status()["bpm"])   # not accepted / switched on
            with app.cfg_lock:
                app.cfg["heart_rate_accepted"] = app.cfg["heart_rate_enabled"] = True
            self.assertEqual(app._get_obs_overlay_status()["bpm"], 99)
            with app.cfg_lock:
                app.cfg["heart_overlay"] = False
            self.assertIsNone(app._get_obs_overlay_status()["bpm"])
        finally:
            done()


class PulsoidLoginTests(unittest.TestCase):
    def test_1_slow_down_keeps_waiting(self) -> None:
        answers = [(200, {"device_code": "d", "user_code": "U", "verification_uri": "https://pulsoid.net/x", "interval": 0.01}),
                   (400, {"error": "slow_down"}), (400, {"error": "authorization_pending"}), (200, {"access_token": "tok"})]
        got = []
        with patch.object(hr, "_request", side_effect=lambda *a, **k: answers.pop(0)), \
                patch.object(hr.threading.Event, "wait", lambda self, t=None: self.is_set()):
            login = hr.DeviceLogin(client_id="c")
            login.start(got.append)
            deadline = time.monotonic() + 3
            while login.status == "waiting" and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(login.status, "done")      # "slow_down" used to end it as "expired"
        self.assertEqual(got, ["tok"])

    def test_1_a_denied_login_says_so(self) -> None:
        answers = [(200, {"device_code": "d", "interval": 0.01}), (400, {"error": "access_denied"})]
        with patch.object(hr, "_request", side_effect=lambda *a, **k: answers.pop(0)), \
                patch.object(hr.threading.Event, "wait", lambda self, t=None: self.is_set()):
            login = hr.DeviceLogin(client_id="c")
            login.start(lambda _t: None)
            deadline = time.monotonic() + 3
            while login.status == "waiting" and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(login.message, "Not approved on Pulsoid.")


class MonitorStopTests(unittest.TestCase):
    def test_3_no_reader_is_opened_once_stopping(self) -> None:
        opened = []
        store = hr.HeartRateStore(Path(tempfile.mkdtemp()) / "hr.db")
        self.addCleanup(store.close)
        mon = hr.HeartRateMonitor(store, lambda: ("widget", "https://x.example/w"), lambda: True,
                                  lambda: ("", "", None, False), open_page=lambda url: opened.append(url))
        mon._stop.set()
        self.assertIsNone(mon._reader("widget", "https://x.example/w"))
        self.assertIsNone(mon._ble)

    def test_3_the_loop_closes_its_reader_when_it_ends(self) -> None:
        class Page:
            closed = threading.Event()

            def evaluate(self, js):
                return 80

            def close(self):
                Page.closed.set()

        store = hr.HeartRateStore(Path(tempfile.mkdtemp()) / "hr.db")
        self.addCleanup(store.close)
        mon = hr.HeartRateMonitor(store, lambda: ("widget", "https://x.example/w"), lambda: True,
                                  lambda: ("", "", None, False), open_page=lambda url: Page())
        with patch.object(hr, "POLL_S", 0.02), patch.object(hr.WidgetHeartRate, "READ_S", 0.02):
            mon.start()
            deadline = time.monotonic() + 3
            while mon.live_bpm is None and time.monotonic() < deadline:
                time.sleep(0.02)
            mon._stop.set()                 # the loop ends on its own (not through stop())
            some(mon._thread).join(2)
        self.assertTrue(Page.closed.wait(2))
        self.assertIsNone(mon._ble)

    def test_9_waits_for_gd_quiet_to_start_without_an_error(self) -> None:
        calls = []

        def open_page(url):
            calls.append(url)
            if len(calls) < 3:
                raise hr.NotReady("starting")

            class Page:
                def evaluate(self, js):
                    return 77

                def close(self):
                    pass
            return Page()

        statuses = []
        with patch.object(hr.WidgetHeartRate, "READ_S", 0.02), \
                patch.object(hr.threading.Event, "wait", lambda self, t=None: self.is_set() or time.sleep(0.01)):
            w = hr.WidgetHeartRate("https://x.example/w", open_page)
            deadline = time.monotonic() + 3
            while w.latest() is None and time.monotonic() < deadline:
                statuses.append(w.status)
                time.sleep(0.005)
            w.stop()
        self.assertEqual(some(w.latest())[0], 77)
        self.assertNotIn("lost", statuses)       # it said "Couldn't open your widget link" and backed off


class HeartTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.store = hr.HeartRateStore(self.dir / "hr.db")
        self.addCleanup(self.store.close)

    def test_10_a_levels_name_not_its_id(self) -> None:
        t0 = time.time() - 300
        for i in range(30):
            self.store.add_sample(t0 + i, 90, "id:7", float(i), True)
        self.store.add_attempt("id:7", "", t0, t0 + 5, 0.0, 5.0, True, False)            # name not known yet
        self.store.add_attempt("id:7", "Bloodbath", t0 + 6, t0 + 12, 0.0, 9.0, True, False)
        self.assertEqual(self.store.levels()[0]["name"], "Bloodbath")              # was "id:7"

    def test_11_readings_at_100_percent_count(self) -> None:
        t0 = time.time() - 300
        for i in range(5):
            self.store.add_sample(t0 + i, 180, "id:8", 100.0, True)
        detail = self.store.level_detail("id:8", bucket=5.0)
        self.assertEqual([b["from"] for b in detail["by_pct"]], [95.0])           # was a 100-100 group nothing drew
        self.assertEqual(detail["by_pct"][0]["max"], 180)

    def test_5_and_14_app_side(self) -> None:
        web_ui, app, done = make_app()
        try:
            api = web_ui.WebApi(app)
            api.heart_accept(True)
            h = api.get_heart("id:gone")
            self.assertIsNone(h["level"])                       # 5: a deleted level isn't shown
            saved = []
            app._heart_on = lambda: True                        # type: ignore[method-assign]
            app.heart.bpm, app.heart.measured_at = None, 0.0    # the reading blipped right at the death
            app.heart_store.add_attempt = lambda *a, **k: saved.append(a)   # type: ignore[method-assign]
            app._heart_attempt({"type": "run_end", "level": "id:1", "started_at": time.monotonic() - 20,
                                "start": 0.0, "peak": 40.0, "full": True, "completed": False})
            self.assertEqual(len(saved), 1)                     # 14: it was dropped
        finally:
            done()

    def test_4_each_source_in_its_own_words(self) -> None:
        js = "\n".join(p.read_text(encoding="utf-8") for p in sorted((APP_DIR / "ui").glob("app*.js")))
        self.assertIn('widget: "Live from your widget link"', js)
        self.assertNotIn('const ble = h.source !== "pulsoid";', js)


class PulsoidClockTests(unittest.TestCase):
    def _run(self, skew_s: float) -> tuple[hr.HeartRateMonitor, hr.HeartRateStore]:
        store = hr.HeartRateStore(Path(tempfile.mkdtemp()) / "hr.db")
        self.addCleanup(store.close)
        ticks = iter(range(1, 100_000))
        # Pulsoid's clock is `skew_s` off this PC's, and a new reading arrives each poll.
        reading = lambda _t: (95, time.time() + skew_s + next(ticks) * 0.001)  # noqa: E731
        mon = hr.HeartRateMonitor(store, lambda: ("pulsoid", "tok"), lambda: True, lambda: ("id:1", "L", 10.0, True))
        with patch.object(hr, "latest_bpm", side_effect=reading), patch.object(hr, "POLL_S", 0.03):
            mon.start()
            deadline = time.monotonic() + 3
            while mon.live_bpm is None and time.monotonic() < deadline:
                time.sleep(0.03)
            time.sleep(0.15)
            mon.stop()
            time.sleep(0.1)
        return mon, store

    def test_4_a_pc_clock_ahead_of_pulsoid(self) -> None:
        mon, store = self._run(-120.0)          # this PC is 2 minutes ahead
        self.assertEqual(mon.live_bpm, 95)      # every reading looked 2 minutes old
        rows = store.recent(60)
        self.assertTrue(rows)                   # stored on this PC's clock
        self.assertTrue(all(-60 <= r[0] <= 1 for r in rows))

    def test_4_a_pc_clock_behind_pulsoid(self) -> None:
        mon, store = self._run(+300.0)
        self.assertEqual(mon.live_bpm, 95)
        self.assertTrue(all(r[0] <= 1 for r in store.recent(600)))   # not stored 5 minutes in the future

    def test_4_one_old_reading_alone_isnt_live(self) -> None:
        store = hr.HeartRateStore(Path(tempfile.mkdtemp()) / "hr.db")
        self.addCleanup(store.close)
        mon = hr.HeartRateMonitor(store, lambda: ("pulsoid", "tok"), lambda: True, lambda: ("", "", None, False))
        with patch.object(hr, "latest_bpm", return_value=(80, 1_000.0)), patch.object(hr, "POLL_S", 0.03):
            mon.start()
            time.sleep(0.3)
            mon.stop()
        self.assertIsNone(mon.live_bpm)          # the monitor stopped sending long ago
        self.assertEqual(store.recent(600), [])


if __name__ == "__main__":
    unittest.main()
