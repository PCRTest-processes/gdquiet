from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access)
from _helpers import some  # noqa: E402

import config  # noqa: E402
import obs_overlay  # noqa: E402
from obs_overlay import OverlayServer  # noqa: E402


class ObsOverlayTests(unittest.TestCase):
    def test_obs_overlay_is_disabled_by_default(self) -> None:
        self.assertFalse(config.DEFAULT_CONFIG["obs_overlay_enabled"])

    def setUp(self) -> None:
        self.control_received: list[dict[str, object]] = []

        def on_control(payload: dict[str, object]) -> bool:
            self.control_received.append(payload)
            return True

        self.server = OverlayServer(
            get_status=lambda: {
                "watching": True,
                "muted": False,
                "percent": 47.5,
                "threshold": 60.0,
                "testing": False,
            },
            on_control=on_control,
            port=0,
        )
        self.url = self.server.start()

    def tearDown(self) -> None:
        self.server.stop()

    def test_serves_overlay_and_live_status_on_loopback(self) -> None:
        with urlopen(self.url, timeout=2) as response:
            page = response.read().decode("utf-8")
            self.assertIn("<title>GD Quiet OBS Overlay</title>", page)
            self.assertIn("Pause watching", page)
            self.assertIn("Content-Security-Policy", response.headers)

        with urlopen(self.url + "api/status", timeout=2) as response:
            status = json.loads(response.read())
        self.assertEqual(status["percent"], 47.5)
        self.assertEqual(status["threshold"], 60.0)
        self.assertEqual(some(self.server._server).server_address[0], "127.0.0.1")

    def test_accepts_valid_watch_and_threshold_controls(self) -> None:
        for payload in (
            {"action": "watch", "enabled": False},
            {"action": "threshold", "value": 35},
        ):
            request = Request(
                self.url + "api/control",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                self.assertEqual(response.status, 202)

        self.assertEqual(len(self.control_received), 2)

    def test_rejects_invalid_or_cross_origin_controls(self) -> None:
        payloads = (
            {"action": "watch", "enabled": "false"},
            {"action": "threshold", "value": 101},
            {"action": "unmute_all"},
        )
        for payload in payloads:
            request = Request(
                self.url + "api/control",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as raised:
                urlopen(request, timeout=2)
            self.assertEqual(raised.exception.code, 400)

        request = Request(
            self.url + "api/control",
            data=b'{"action":"watch","enabled":false}',
            headers={
                "Content-Type": "application/json",
                "Origin": "http://example.invalid",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as raised:
            urlopen(request, timeout=2)
        self.assertEqual(raised.exception.code, 403)
        self.assertEqual(self.control_received, [])

        request = Request(
            self.url + "api/control",
            data=b'{"action":"watch","enabled":false}',
            headers={
                "Content-Type": "application/json",
                "Origin": "http://127.0.0.1:1234",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as raised:
            urlopen(request, timeout=2)
        self.assertEqual(raised.exception.code, 403)


class OverlayTests(unittest.TestCase):
    def test_7_no_frozen_bpm_while_offline(self) -> None:
        catch = obs_overlay.OVERLAY_HTML.split("}catch(error){", 1)[1].split("}", 1)[0]
        self.assertIn("byId('bpm').hidden=true", catch)


class OverlayStyleTests(unittest.TestCase):
    def test_style_is_cleaned(self) -> None:
        st = config.clean_overlay_style({"size": "huge", "accent": "red", "background": 250, "show_bar": False, "x": 1})
        self.assertEqual((st["size"], st["accent"], st["background"], st["show_bar"]), ("full", "#82d1e0", 100, False))
        self.assertNotIn("x", st)
        self.assertEqual(config.clean_overlay_style({"accent": "#A78BFA"})["accent"], "#a78bfa")

    def test_api_merges_changes_and_the_overlay_gets_them(self) -> None:
        import web_ui
        from test_app import web_app

        with patch.object(web_ui.GDQuietWebApp, "_start_tray_icon"), web_app() as (app, api):
            api.set_overlay_style({"size": "compact"})
            st = api.set_overlay_style({"show_controls": False, "accent": "#4fb06d"})
            self.assertEqual((st["overlay_style"]["size"], st["overlay_style"]["show_controls"]), ("compact", False))
            self.assertEqual(app._get_obs_overlay_status()["style"]["accent"], "#4fb06d")

    def test_preview_url_serves_the_page(self) -> None:
        import json
        import urllib.request

        import obs_overlay

        server = obs_overlay.OverlayServer(get_status=lambda: {"style": {}}, on_control=lambda _p: True, port=0)
        server.start()
        try:
            with urllib.request.urlopen(server.url + "?preview=1", timeout=5) as resp:
                self.assertIn(b"<title>GD Quiet OBS Overlay</title>", resp.read())
            with urllib.request.urlopen(server.url + "api/status", timeout=5) as resp:
                self.assertEqual(json.loads(resp.read()), {"style": {}})
        finally:
            server.stop()


class PreviewTests(unittest.TestCase):
    """The preview on the OBS tab: the overlay and nothing else. (Up to 8.7.3 it was in the corner of a 3D monitor.)"""

    UI = APP_DIR / "ui"
    js = (UI / "app-obs.js").read_text(encoding="utf-8")
    css = (UI / "styles.css").read_text(encoding="utf-8")

    def test_nothing_is_around_it(self) -> None:
        page = (self.UI / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("ov-monitor", page + self.css + self.js)
        self.assertRegex(page, r'<div class="panel pad">\s*<div class="ov-stage" id="ov-stage">\s*<iframe id="ov-frame"')
        self.assertEqual(re.findall(r"[^\n]*\.ov-stage\{([^}]*)\}", self.css), ["position:relative"])   # (no box, no backdrop)

    def test_the_overlay_puts_itself_in_the_middle_there_and_only_there(self) -> None:
        html = obs_overlay.OVERLAY_HTML
        self.assertIn(".preview body{min-height:100vh;display:grid;align-content:center}", html)
        self.assertIn("const preview=new URLSearchParams(location.search).get('preview');", html)
        self.assertIn("if(preview)document.documentElement.classList.add('preview',", html)               # (OBS's own page, without ?preview, is as it was)
        self.assertNotIn("<html class", html)

    def test_a_see_through_one_can_be_read_in_the_light_theme(self) -> None:
        """Its text is white: with the background turned down it was white on the light theme's white page."""
        html = obs_overlay.OVERLAY_HTML
        self.assertIn('const light = document.documentElement.dataset.theme === "light";', self.js)
        self.assertIn('`${obs.url}?preview=${light ? "light" : "1"}`', self.js)
        self.assertIn("preview==='light'?'on-light':'on-dark'", html)
        behind = [int(c, 16) / 255 for c in some(re.search(r"\.preview\.on-light \.panel\{background-color:#(..)(..)(..)\}", html)).groups()]
        self.assertIn("--surface:#" + "".join(f"{round(c * 255):02x}" for c in behind) + ";", self.css)   # (the dark theme's panel)
        faint = [int(c, 16) / 255 for c in some(re.search(r"--faint:#(..)(..)(..);", html)).groups()]
        on, off = (sum(w * (c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4) for w, c in zip((.2126, .7152, .0722), x)) for x in (faint, behind))
        self.assertGreater((on + .05) / (off + .05), 4.5)                   # (its palest text on it: what small text needs)

    @unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
    def test_its_size(self) -> None:
        """As wide as the overlay or the panel, whichever is less; in the middle; and as tall for both sizes, so
        the settings under it stay where they are."""
        code = self.js[self.js.index("const OV_SIZES"):self.js.index("function renderOverlay")] + """
          const stage = { clientWidth: 0, style: {} }, frame = { hidden: false, style: {} };
          let up = true, asked = 0;
          const $ = (id) => (id === "ov-stage" ? stage : id === "view-obs" ? { classList: { contains: () => up } } : frame);
          let latestState = null; const out = [];
          for (const [room, size, hidden] of [[373, "full"], [373, "compact"], [654, "full"], [654, "compact"], [300, "full"], [300, "compact"], [373, "full", true], [0, "full"]]) {
            stage.clientWidth = room; frame.hidden = Boolean(hidden); latestState = { overlay_style: { size } }; ovScale();
            const [, x, y, scale] = frame.style.transform.match(/translate\\((.+)px, (.+)px\\) scale\\((.+)\\)/).map(Number);
            out.push({ tall: stage.style.height, x, y, scale, w: parseFloat(frame.style.width), h: parseFloat(frame.style.height) });
          }
          up = false; Object.defineProperty(stage, "clientWidth", { get() { asked += 1; return 654; } }); ovScale();
          out.push(asked);
          console.log(JSON.stringify(out));"""
        run = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        full, compact, wide, wide_compact, small, small_compact, off, closed, asked = json.loads(run.stdout)
        self.assertEqual(asked, 0)      # (on another tab it isn't measured: that had the whole page laid out on every refresh)
        for a, b in ((full, compact), (wide, wide_compact), (small, small_compact)):
            self.assertEqual(a["tall"], b["tall"])
        self.assertEqual((wide["scale"], compact["scale"], wide_compact["scale"]), (1, 1, 1))              # never bigger than it is
        for room, one in ((373, full), (373, compact), (654, wide), (654, wide_compact), (300, small), (300, small_compact)):
            left, wide_now = one["x"] + 12 * one["scale"], (one["w"] - 24) * one["scale"]                 # (its page keeps 12px around it)
            self.assertGreaterEqual(left, -0.5)
            self.assertAlmostEqual(left, room - left - wide_now, delta=1)                                 # as much room left and right
            self.assertGreaterEqual(one["h"] * one["scale"], float(one["tall"][:-2]))                     # all of it is seen
        self.assertEqual((off["tall"], closed["tall"]), ("", ""))                                         # off, it's as tall as what it says

    def test_the_sizes_are_the_overlays_own(self) -> None:
        full, compact = map(int, some(re.search(r"OV_SIZES = \{ full: \[(\d+), \d+\], compact: \[(\d+), \d+\] \}", self.js)).groups())
        self.assertIn(f"max-width:{full}px;padding:12px 16px", obs_overlay.OVERLAY_HTML)
        self.assertIn(f".panel.compact{{max-width:{compact}px;", obs_overlay.OVERLAY_HTML)
        self.assertIn("body{margin:0;padding:12px;", obs_overlay.OVERLAY_HTML)
        self.assertIn("const OV_EDGE = 12;", self.js)


if __name__ == "__main__":
    unittest.main()
