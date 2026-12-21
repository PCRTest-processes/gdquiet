"""Headphones (beta): the noise-control messages for Sony, Galaxy Buds and Soundcore, checked
against the examples the open-source projects publish (their tests and notes)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "addons" / "headphones" / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import hp_protocols as H  # noqa: E402


def hx(text: str) -> bytes:
    return bytes.fromhex(text.replace(" ", ""))


class SonyTests(unittest.TestCase):
    def test_framing_escaping_and_checksum(self) -> None:
        self.assertEqual(H.sony_frame(0x0C, 0, b"\x00\x00"), hx("3E 0C 00 00 00 00 02 00 00 0E 3C"))   # init
        self.assertEqual(H.sony_frame(0x01, 1, b""), hx("3E 01 01 00 00 00 00 02 3C"))                 # an ACK
        # (SonyHeadphonesClient's ambient level 10 frame: same framing)
        self.assertEqual(H.sony_frame(0x0C, 0, hx("68 02 11 01 00 01 00 0A")),
                         hx("3E 0C 00 00 00 00 08 68 02 11 01 00 01 00 0A 9B 3C"))
        # bytes that look like markers are escaped (3D + byte AND EF), and read back
        framed = H.sony_frame(0x0C, 0, bytes([0x3E, 0x3C, 0x3D]))
        self.assertNotIn(0x3E, framed[1:-1])
        self.assertIn(hx("3D 2E 3D 2C 3D 2D"), framed)
        self.assertEqual(H.sony_unframe(framed), (0x0C, 0, bytes([0x3E, 0x3C, 0x3D])))
        self.assertIsNone(H.sony_unframe(framed[:-2] + b"\x00\x3C"))   # damaged checksum

    def test_protocol_1_modes(self) -> None:
        p = H.SonyProtocol(1)
        p.wind = False
        self.assertEqual(p.encode_mode("anc"), hx("68 02 11 00 01 01 00 00"))
        p.level = 14
        self.assertEqual(p.encode_mode("ambient"), hx("68 02 11 00 00 01 00 0E"))
        self.assertEqual(p.encode_mode("off"), hx("68 02 00 00 00 01 00 0E"))
        p.wind, p.voice = True, True
        self.assertEqual(p.encode_mode("anc"), hx("68 02 11 02 02 01 01 00"))
        self.assertEqual(p.encode_mode("wind"), hx("68 02 11 02 01 01 01 00"))

    def test_protocol_2_modes(self) -> None:
        p = H.SonyProtocol(2)
        p.format2, p.level = 0x15, 12
        self.assertEqual(p.encode_mode("anc"), hx("68 15 01 01 00 00 0C"))
        self.assertEqual(p.encode_mode("ambient"), hx("68 15 01 01 01 00 0C"))
        self.assertEqual(p.encode_mode("off"), hx("68 15 01 00 00 00 0C"))
        p.format2 = 0x17
        self.assertEqual(p.encode_mode("anc"), hx("68 17 01 01 00 02 00 0C"))
        self.assertEqual(p.encode_mode("wind"), hx("68 17 01 01 00 03 00 0C"))

    def test_a_conversation(self) -> None:
        p = H.SonyProtocol()
        first = p.hello()
        self.assertEqual(first, [hx("3E 0C 00 00 00 00 02 00 00 0E 3C")])
        # A second message waits for the first one's ACK.
        self.assertEqual(p.set_mode("anc"), [])
        # The headphones ACK (number 1), then answer the init with 4 bytes: protocol 1.
        res = p.feed(H.sony_frame(0x01, 1, b""))
        self.assertEqual(p.seq, 1)
        self.assertEqual(len(res.send), 1)                         # the queued mode, numbered 1
        self.assertEqual(H.sony_unframe(res.send[0])[1], 1)
        res = p.feed(H.sony_frame(0x0C, 0, hx("01 00 40 10")))
        self.assertEqual(p.version, 1)
        self.assertEqual(res.events, [{"type": "hello", "version": 1}])
        self.assertEqual(res.send[0], H.sony_frame(0x01, 1, b""))   # we ACK it with 1 - its number
        # Their mode, sent in two halves: noise cancelling, no wind setting.
        frame = H.sony_frame(0x0C, 1, hx("67 02 01 00 01 01 00 00"))
        self.assertEqual(p.feed(frame[:5]).events, [])
        events = p.feed(frame[5:]).events
        self.assertEqual(events, [{"type": "mode", "mode": "anc", "level": 0, "voice": False, "wind": False}])
        events = p.feed(H.sony_frame(0x0C, 0, hx("13 00 46 01"))).events      # battery notice
        self.assertEqual(events, [{"type": "battery", "level": 70, "charging": True}])

    def test_protocol_2_is_read_from_the_init_answer(self) -> None:
        p = H.SonyProtocol()
        p.hello()
        p.feed(H.sony_frame(0x01, 1, b""))
        res = p.feed(H.sony_frame(0x0C, 0, hx("01 00 03 00 00 00 00 00")))     # WH-1000XM5's answer
        self.assertEqual(p.version, 2)
        events = p.feed(H.sony_frame(0x0C, 1, hx("67 17 01 01 01 02 01 0F"))).events
        self.assertEqual(events[0]["mode"], "ambient")
        self.assertEqual((events[0]["level"], events[0]["voice"]), (15, True))
        self.assertTrue(res.send)                                               # it asks for the state


class BudsTests(unittest.TestCase):
    def test_crc_and_frame(self) -> None:
        self.assertEqual(H.crc16_xmodem(b"123456789"), 0x31C3)
        frame = H.buds_frame(0x78, b"\x01")
        self.assertEqual(frame[:5], hx("FD 04 00 78 01"))
        self.assertEqual(frame[-1], 0xDD)
        self.assertEqual(int.from_bytes(frame[5:7], "little"), H.crc16_xmodem(hx("78 01")))

    def test_modes(self) -> None:
        p = H.BudsProtocol()
        self.assertEqual([f[4] for f in (p.set_mode("off")[0], p.set_mode("anc")[0], p.set_mode("ambient")[0])], [0, 1, 2])
        live = H.BudsProtocol(live=True)
        anc, amb = live.set_mode("anc")
        self.assertEqual((anc[3], anc[4], amb[3], amb[4]), (0x98, 1, 0x80, 0))

    def test_status_and_updates(self) -> None:
        p = H.BudsProtocol()
        body = bytearray(30)
        body[2], body[3], body[7], body[12] = 80, 74, 55, 1
        events = p.feed(H.buds_frame(0x61, bytes(body))[:6]).events + p.feed(H.buds_frame(0x61, bytes(body))[6:]).events
        self.assertEqual(events[0]["left"], 80)
        self.assertEqual(events[0]["level"], 74)
        self.assertEqual(events[1], {"type": "mode", "mode": "anc"})
        self.assertEqual(p.feed(H.buds_frame(0x77, b"\x02")).events, [{"type": "mode", "mode": "ambient"}])
        bad = bytearray(H.buds_frame(0x77, b"\x02"))
        bad[-2] ^= 0xFF
        self.assertEqual(p.feed(bytes(bad)).events, [])


class SoundcoreTests(unittest.TestCase):
    def test_packets_from_openscq30s_tests(self) -> None:
        self.assertEqual(H.soundcore_frame(H.SC_STATE), hx("08 ee 00 00 00 01 01 0a 00 02"))
        p = H.SoundcoreProtocol()
        p.nc_mode, p.transparency = 1, 1   # outdoor, vocal mode
        self.assertEqual(p.set_mode("anc")[0], hx("08 ee 00 00 00 06 81 0e 00 00 01 01 00 8d"))
        p.nc_mode = 0
        self.assertEqual(p.set_mode("off")[0], hx("08 ee 00 00 00 06 81 0e 00 02 00 01 00 8e"))

    def test_reading_a_mode_change(self) -> None:
        p = H.SoundcoreProtocol()
        events = p.feed(hx("09 ff 00 00 01 06 01 0e 00 00 01 01 00 20")).events
        self.assertEqual(events, [{"type": "mode", "mode": "anc"}])
        self.assertEqual((p.nc_mode, p.transparency), (1, 1))

    def test_vendor_service_uuid(self) -> None:
        self.assertTrue(H.soundcore_uuid_matches("0cf12d31-fac3-4553-bd80-d6832e7abcde"))
        self.assertFalse(H.soundcore_uuid_matches("00001101-0000-1000-8000-00805f9b34fb"))


class IdentifyTests(unittest.TestCase):
    def test_by_name_and_services(self) -> None:
        self.assertIs(H.identify("WH-1000XM4"), H.SONY_CLASSIC)
        self.assertIs(H.identify("WH-1000XM5"), H.SONY_SLEEK)
        self.assertIs(H.identify("WF-1000XM5"), H.SONY_BUDS)
        self.assertIs(H.identify("Galaxy Buds2 Pro (A1B2)"), H.BUDS)
        self.assertIs(H.identify("Galaxy Buds Live (1234)"), H.BUDS_LIVE)
        self.assertIs(H.identify("Soundcore Life Q30"), H.SOUNDCORE)
        self.assertIs(H.identify("Headphones", [H.SONY_UUID_V1]), H.SONY_CLASSIC)
        self.assertIsNone(H.identify("Beats Studio Pro"))          # Apple's protocol: Windows blocks it
        self.assertIsNone(H.identify("AirPods Pro"))


if __name__ == "__main__":
    unittest.main()
