"""Headphones (its own add-on, addons/headphones): the connection's state (hp_manager) over a
pretend Bluetooth link, the demo pairs, and GD Quiet switching noise cancelling on while it
mutes and back after, with the add-on plugged into GD Quiet's hooks (app/addons.py)."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADDON = ROOT / "addons" / "headphones"
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ADDON / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import addons  # noqa: E402
import hp_protocols as H  # noqa: E402
import rules as R  # noqa: E402
from hp_manager import HeadphonesManager  # noqa: E402

UI = ADDON / "ui"


def with_addon() -> tuple:
    """A GD Quiet with the Headphones add-on in use (as from source: GDQUIET_ADDON_DIR)."""
    os.environ[addons.DEV_DIR_ENV] = str(ADDON)
    addons.reset()
    web_ui, app, done = make_app()

    def finish() -> None:
        done()
        os.environ.pop(addons.DEV_DIR_ENV, None)
        addons.reset()

    return web_ui, app, finish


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
        self.web_ui, self.app, self.done = with_addon()
        self.hp = self.app._addon_parts["headphones"]
        self.hp.headphones_demo("sony-classic")
        self.hp.headphones_set_mode("ambient")

    def tearDown(self) -> None:
        self.done()

    def test_noise_cancelling_while_muted_and_back_after(self) -> None:
        self.app._apply_mute_state(True)
        self.assertEqual(self.hp.headphones.mode, "anc")
        self.app._apply_mute_state(True)               # (still muted: nothing new)
        self.app._apply_mute_state(False)
        self.assertEqual(self.hp.headphones.mode, "ambient")   # back to what it was

    def test_the_settings_decide(self) -> None:
        self.app.set_setting("hp_on_mute", "off")
        self.app.set_setting("hp_after", "anc")
        self.app._apply_mute_state(True)
        self.assertEqual(self.hp.headphones.mode, "off")
        self.app._apply_mute_state(False)
        self.assertEqual(self.hp.headphones.mode, "anc")
        self.app.set_setting("hp_on_mute", "none")
        self.app._apply_mute_state(True)
        self.assertEqual(self.hp.headphones.mode, "anc")
        self.app.set_setting("hp_on_mute", "loud")     # not a choice: ignored
        self.assertEqual(self.app.cfg["hp_on_mute"], "none")

    def test_the_noise_button_on_the_model_steps_through_the_modes(self) -> None:
        seen = [self.hp.headphones_action("nc")["mode"] for _ in range(3)]
        self.assertEqual(seen, ["off", "anc", "ambient"])
        self.hp.headphones_action("touch")             # music only: nothing changes
        self.assertEqual(self.hp.headphones.mode, "ambient")

    def test_a_rule_can_switch_them(self) -> None:
        rule = R.clean_rule({"name": "focus", "when": {"event": "attempt_starts"}, "do": [{"do": "headphones", "mode": "anc"}]})
        self.assertEqual(rule["do"][0], {"do": "headphones", "mode": "anc"})
        self.assertIn("headphones anc", R.rule_code(rule))
        self.assertEqual(R.clean_action({"do": "headphones", "mode": "nonsense"})["mode"], "anc")
        self.assertIn("Done", self.app._rule_action({"do": "headphones", "mode": "anc"}, {}))
        self.assertEqual(self.hp.headphones.mode, "anc")

    def test_the_page_reaches_only_its_own_methods(self) -> None:
        api = self.web_ui.WebApi(self.app)
        self.assertEqual(api.addon_call("headphones", "headphones_demo", ["buds-round"])["model"], "buds-round")
        self.assertIn("error", api.addon_call("headphones", "_set", []))          # not in PAGE_METHODS
        self.assertIn("error", api.addon_call("nope", "get_headphones", []))
        parts = api.get_addons()["addons"]
        self.assertEqual([p["id"] for p in parts], ["headphones"])
        self.assertEqual((parts[0]["tab"]["page"], parts[0]["tab"]["label"]), ("headphones", "Headphones"))
        self.assertTrue(parts[0]["tab"]["icon"].startswith("<svg"))
        self.assertIn('id="view-headphones"', parts[0]["view"])
        self.assertEqual(parts[0]["js"], ["addons/headphones/app-hp3d.js", "addons/headphones/app-headphones.js"])
        self.assertIn("hp_on_mute", __import__("setup_profiles").PROFILE_KEYS)
        self.app.set_setting("hp_device_id", "sneaky")                     # only the add-on itself sets it
        self.assertEqual(self.app.cfg["hp_device_id"], "")

    def test_its_rules_and_profile_settings_wait_while_it_isnt_here(self) -> None:
        import setup_profiles as SP

        saved = [{"name": "focus", "when": {"event": "attempt_starts"}, "do": [{"do": "headphones", "mode": "ambient"}, {"do": "sound", "sound": "best"}]}]
        profiles = [{"id": "ab12", "name": "Streaming", "settings": {"hp_on_mute": "off", "audio_mode": "duck"}}]
        addons.reset()                                            # (the add-on isn't installed)
        parts, self.app._addon_parts = self.app._addon_parts, {}
        self.assertNotIn("headphones", R.ACTIONS)
        rules = R.clean_rules(saved)
        self.assertEqual(rules[0]["do"][0], {"do": "headphones", "mode": "ambient"})      # kept as it was
        self.assertIn("needs an add-on", self.app._rule_action(rules[0]["do"][0], {}))
        kept = SP.clean_profiles(profiles)[0]["settings"]
        self.assertEqual(kept["hp_on_mute"], "off")                                      # kept...
        self.assertNotIn("hp_on_mute", SP.differences({}, kept))                         # ...but never applied
        os.environ[addons.DEV_DIR_ENV] = str(ADDON)
        addons.prepare()                                          # back again: it works as before
        self.app._addon_parts = parts
        self.assertEqual(R.clean_rules(saved)[0]["do"][0], {"do": "headphones", "mode": "ambient"})
        self.assertIn("hp_on_mute", SP.differences({}, SP.clean_profiles(profiles)[0]["settings"]))

    def test_colors_are_kept_per_model(self) -> None:
        self.hp.set_headphones_color("sony-classic", "silver")
        self.hp.set_headphones_color("sony-classic", "<script>")   # ignored
        self.assertEqual(self.hp.get_headphones()["colors"], {"sony-classic": "silver"})


class PageTests(unittest.TestCase):
    def test_the_tab_and_its_3d(self) -> None:
        self.assertIn('<section class="view" id="view-headphones" data-addon="headphones">', (UI / "view.html").read_text(encoding="utf-8"))
        self.assertNotIn('"beta"', (UI / "app-headphones.js").read_text(encoding="utf-8"))   # (its id is headphones now)
        js = (UI / "app-hp3d.js").read_text(encoding="utf-8")
        self.assertIn('s.src = "addons/headphones/vendor/three.min.js"', js)   # loaded only when the tab opens
        self.assertTrue((UI / "vendor" / "three.min.js").is_file())
        self.assertIn("MIT", (UI / "vendor" / "three.LICENSE.txt").read_text(encoding="utf-8"))
        self.assertIn("else HP3D.stop();", (UI / "app-headphones.js").read_text(encoding="utf-8"))
        self.assertNotIn("api()." + "get_headphones", (UI / "app-headphones.js").read_text(encoding="utf-8"))   # (through addonCall)
        for model in ("sony-classic", "sony-sleek", "soundcore", "buds-round", "buds-disc"):
            self.assertIn(f'"{model}"', js)

    def test_review_fixes_in_the_3d(self) -> None:
        js = (UI / "app-hp3d.js").read_text(encoding="utf-8")
        # the right Galaxy bud is mirrored inside the group the opening animation scales
        self.assertIn("const outer = new T.Group();", js)
        self.assertEqual(js.count("return outer;"), 2)
        # a pressed control goes back to its own (possibly squashed) shape
        self.assertIn("obj.userData.baseScale = obj.scale.clone()", js)
        self.assertNotIn("p.scale.setScalar(1)", js)
        # the plates on the right cups' faces are part of the touch panel
        for part in ('touchPart(side, shellOn(pO', 'touchPart(side, shellOn({ ...pO', 'touchPart(side, shellOn({ a: O.a * Pn.a'):
            self.assertIn(part, js)
        # the cups hang straight from the band (they used to be turned open)
        self.assertNotIn("turn:", js)

    def test_stable_has_no_headphones_in_it(self) -> None:
        app_ui = ROOT / "app" / "ui"
        for name in ("index.html", "styles.css", "app-render.js", "app-start.js"):
            text = (app_ui / name).read_text(encoding="utf-8")
            for mark in ('data-page="headphones"', "view-headphones", ".hp-", "hpLoop", "headphonesBind", "app-hp3d"):
                self.assertNotIn(mark, text, f"{name}: {mark}")
        self.assertFalse((ROOT / "app" / "hp_protocols.py").exists())

    def test_bluetooth_parts_are_in_the_build(self) -> None:
        req = (ROOT / "app" / "requirements.txt").read_text(encoding="utf-8")
        for pkg in ("winrt-Windows.Devices.Bluetooth.Rfcomm", "winrt-Windows.Networking.Sockets", "winrt-Windows.Networking=="):
            self.assertIn(pkg, req)


if __name__ == "__main__":
    unittest.main()
