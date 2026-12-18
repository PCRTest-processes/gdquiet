"""Headphones (beta): the connection's state (hp_manager) over a pretend Bluetooth link, the
demo pairs, and GD Quiet switching noise cancelling on while it mutes and back after."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402
import hp_protocols as H  # noqa: E402
import rules as R  # noqa: E402
from hp_manager import HeadphonesManager  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "app" / "ui"


class FakeLink:
    """Stands in for hp_link.RfcommLink: keeps what was sent; the test plays the headphones."""
    made: list["FakeLink"] = []

    def __init__(self, device_id, uuids, on_data, on_closed, on_open=None) -> None:
        self.device_id, self.uuids = device_id, uuids
        self.on_data, self.on_closed, self.on_open = on_data, on_closed, on_open
        self.sent: list[bytes] = []
        self.closed = False
        FakeLink.made.append(self)

    def start(self) -> None:
        pass

    def send(self, data: bytes) -> bool:
        self.sent.append(bytes(data))
        return True

    def close(self) -> None:
        self.closed = True


class ManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        FakeLink.made.clear()
        self.clock = [0.0]
        self.hp = HeadphonesManager(link_factory=FakeLink, list_devices=lambda: [
            {"id": "a", "name": "WH-1000XM4", "connected": True, "uuids": [H.SONY_UUID_V1]},
            {"id": "b", "name": "Beats Studio Pro", "connected": True, "uuids": []},
        ], clock=lambda: self.clock[0])

    def test_lists_paired_devices_supported_first(self) -> None:
        rows = self.hp.devices()
        self.assertEqual([r["name"] for r in rows], ["WH-1000XM4", "Beats Studio Pro"])
        self.assertEqual([r["supported"] for r in rows], [True, False])
        self.assertEqual(rows[0]["model"], "sony-classic")

    def test_a_sony_conversation(self) -> None:
        self.assertTrue(self.hp.connect("a", "WH-1000XM4", [H.SONY_UUID_V1]))
        link = FakeLink.made[-1]
        self.assertEqual(link.uuids, [H.SONY_UUID_V2, H.SONY_UUID_V1])
        self.assertEqual(self.hp.status, "connecting")
        link.on_open(H.SONY_UUID_V1)
        self.assertEqual(self.hp.status, "connected")
        self.assertEqual(link.sent, [H.sony_frame(0x0C, 0, b"\x00\x00")])
        # The headphones ACK and answer: protocol 1, then their mode (ambient, level 8).
        link.on_data(H.sony_frame(0x01, 1, b""))
        link.on_data(H.sony_frame(0x0C, 0, bytes.fromhex("01004010")))
        link.on_data(H.sony_frame(0x0C, 1, bytes.fromhex("6702010000010008")))
        snap = self.hp.snapshot()
        self.assertEqual((snap["mode"], snap["level"], snap["model"]), ("ambient", 8, "sony-classic"))
        # Switching to noise cancelling sends their mode message (after the queue clears).
        link.sent.clear()
        while self.hp._protocol.waiting:   # ACK whatever it's waiting on
            link.on_data(H.sony_frame(0x01, 1 - self.hp._protocol.seq, b""))
        link.sent.clear()
        self.assertTrue(self.hp.set_mode("anc"))
        self.assertTrue(any(H.sony_unframe(f)[2][:1] == b"\x68" for f in link.sent))
        self.assertEqual(self.hp.mode, "anc")

    def test_reconnects_when_the_connection_drops(self) -> None:
        self.hp.connect("a", "WH-1000XM4", [H.SONY_UUID_V1])
        FakeLink.made[-1].on_open(H.SONY_UUID_V1)
        FakeLink.made[-1].on_closed("out of range")
        self.assertEqual(self.hp.status, "error")
        self.assertIn("out of range", self.hp.message)
        self.hp.tick()
        self.assertEqual(len(FakeLink.made), 1)          # not straight away
        self.clock[0] += 30
        self.hp.tick()
        self.assertEqual(len(FakeLink.made), 2)
        self.assertEqual(self.hp.status, "connecting")

    def test_unknown_headphones_are_refused(self) -> None:
        self.assertFalse(self.hp.connect("b", "Beats Studio Pro", []))
        self.assertEqual(self.hp.status, "error")
        self.assertEqual(FakeLink.made, [])

    def test_demo_pairs(self) -> None:
        self.hp.demo("buds-round")
        snap = self.hp.snapshot()
        self.assertEqual((snap["status"], snap["model"], snap["mode"]), ("demo", "buds-round", "anc"))
        self.assertIn("case", snap["battery"])
        self.assertTrue(self.hp.set_mode("ambient"))
        self.assertEqual(self.hp.mode, "ambient")
        self.assertFalse(self.hp.set_mode("loud"))
        self.hp.demo("")
        self.assertEqual(self.hp.status, "off")


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        _web_ui, self.app, self.done = make_app(dict(config.DEFAULT_CONFIG))
        self.app.headphones_demo("sony-classic")
        self.app.headphones_set_mode("ambient")

    def tearDown(self) -> None:
        self.done()

    def test_noise_cancelling_while_muted_and_back_after(self) -> None:
        self.app._apply_mute_state(True)
        self.assertEqual(self.app.headphones.mode, "anc")
        self.app._apply_mute_state(True)               # (still muted: nothing new)
        self.app._apply_mute_state(False)
        self.assertEqual(self.app.headphones.mode, "ambient")   # back to what it was

    def test_the_settings_decide(self) -> None:
        self.app.set_setting("hp_on_mute", "off")
        self.app.set_setting("hp_after", "anc")
        self.app._apply_mute_state(True)
        self.assertEqual(self.app.headphones.mode, "off")
        self.app._apply_mute_state(False)
        self.assertEqual(self.app.headphones.mode, "anc")
        self.app.set_setting("hp_on_mute", "none")
        self.app._apply_mute_state(True)
        self.assertEqual(self.app.headphones.mode, "anc")
        self.app.set_setting("hp_on_mute", "loud")     # not a choice: ignored
        self.assertEqual(self.app.cfg["hp_on_mute"], "none")

    def test_the_noise_button_on_the_model_steps_through_the_modes(self) -> None:
        seen = [self.app.headphones_action("nc")["mode"] for _ in range(3)]
        self.assertEqual(seen, ["off", "anc", "ambient"])
        self.app.headphones_action("touch")             # music only: nothing changes
        self.assertEqual(self.app.headphones.mode, "ambient")

    def test_a_rule_can_switch_them(self) -> None:
        rule = R.clean_rule({"name": "focus", "when": {"event": "attempt_starts"}, "do": [{"do": "headphones", "mode": "anc"}]})
        self.assertEqual(rule["do"][0], {"do": "headphones", "mode": "anc"})
        self.assertIn("headphones anc", R.rule_code(rule))
        self.assertEqual(R.clean_action({"do": "headphones", "mode": "nonsense"})["mode"], "anc")
        self.assertIn("Done", self.app._rule_action({"do": "headphones", "mode": "anc"}, {}))
        self.assertEqual(self.app.headphones.mode, "anc")

    def test_colors_are_kept_per_model(self) -> None:
        self.app.set_headphones_color("sony-classic", "silver")
        self.app.set_headphones_color("sony-classic", "<script>")   # ignored
        self.assertEqual(self.app.get_headphones()["colors"], {"sony-classic": "silver"})


class PageTests(unittest.TestCase):
    def test_the_tab_and_its_3d(self) -> None:
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertIn('<span>Headphones <span class="beta-tag">Beta</span></span>', html)
        self.assertIn('<section class="view" id="view-headphones">', html)
        js = (UI / "app-hp3d.js").read_text(encoding="utf-8")
        self.assertIn('s.src = "vendor/three.min.js"', js)            # loaded only when the tab opens
        self.assertTrue((UI / "vendor" / "three.min.js").is_file())
        self.assertIn("MIT", (UI / "vendor" / "three.LICENSE.txt").read_text(encoding="utf-8"))
        self.assertIn("else HP3D.stop();", (UI / "app-render.js").read_text(encoding="utf-8"))
        for model in ("sony-classic", "sony-sleek", "soundcore", "buds-round", "buds-disc"):
            self.assertIn(f'"{model}"', js)

    def test_bluetooth_parts_are_in_the_build(self) -> None:
        req = (UI.parent / "requirements.txt").read_text(encoding="utf-8")
        for pkg in ("winrt-Windows.Devices.Bluetooth.Rfcomm", "winrt-Windows.Networking.Sockets", "winrt-Windows.Networking=="):
            self.assertIn(pkg, req)


if __name__ == "__main__":
    unittest.main()
