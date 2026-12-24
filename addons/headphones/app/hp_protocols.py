"""Headphones (the Headphones add-on): the messages each kind of headphones understands
for noise control over Bluetooth (RFCOMM), and how to read their answers.

Only facts about the headphones' own protocols are used, as worked out and published by
open-source projects that control them from a PC or phone (SonyHeadphonesClient,
Gadgetbridge, GalaxyBudsClient, OpenSCQ30). No code from them. Nothing here touches
Bluetooth: hp_link.py sends the bytes, hp_manager.py runs the conversation.

Each protocol is a small object: `hello()` gives the first messages after connecting,
`set_mode()` the messages for a noise mode, `feed(data)` reads what came back and returns
events (the mode, battery...) plus any bytes to send in reply (acknowledgements, the next
queued message). Modes: "anc" (noise cancelling), "ambient" (ambient sound / transparency),
"wind" (wind noise reduction, some Sony), "off".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

MODES = ("anc", "ambient", "wind", "off")


@dataclass
class Result:
    """What feeding some bytes produced: events for the app, bytes to send back."""
    events: list[dict[str, Any]] = field(default_factory=list)
    send: list[bytes] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Sony (WH-1000XM3 / XM4: protocol 1; WH-1000XM5, WF-1000XM4 / XM5, LinkBuds: protocol 2)
# ---------------------------------------------------------------------------

SONY_UUID_V1 = "96cc203e-5068-46ad-b32d-e316f5e069ba"
SONY_UUID_V2 = "956c7b26-d49a-4ba8-b03f-b17d393cb6e2"
_S_START, _S_END, _S_ESC = 0x3E, 0x3C, 0x3D
_S_ACK, _S_CMD1, _S_CMD2 = 0x01, 0x0C, 0x0E


def sony_frame(kind: int, seq: int, payload: bytes) -> bytes:
    """<start> escaped(<kind><seq><4-byte big-endian length><payload><sum>) <end>."""
    body = bytes([kind & 0xFF, seq & 0xFF]) + len(payload).to_bytes(4, "big") + bytes(payload)
    body += bytes([sum(body) & 0xFF])
    out = bytearray([_S_START])
    for b in body:
        if b in (_S_START, _S_END, _S_ESC):
            out += bytes([_S_ESC, b & 0xEF])
        else:
            out.append(b)
    out.append(_S_END)
    return bytes(out)


def sony_unframe(frame: bytes) -> tuple[int, int, bytes] | None:
    """(kind, seq, payload) of one whole frame, or None if it's damaged."""
    if len(frame) < 2 or frame[0] != _S_START or frame[-1] != _S_END:
        return None
    body = bytearray()
    esc = False
    for b in frame[1:-1]:
        if esc:
            body.append(b | 0x10)
            esc = False
        elif b == _S_ESC:
            esc = True
        else:
            body.append(b)
    if esc or len(body) < 7:
        return None
    if sum(body[:-1]) & 0xFF != body[-1]:
        return None
    size = int.from_bytes(body[2:6], "big")
    if size != len(body) - 7:
        return None
    return body[0], body[1], bytes(body[6:-1])


class SonyProtocol:
    """Sony's headphone protocol. Which version (1 or 2) the headphones speak is read from
    their answer to the first message, so the model doesn't have to be known."""

    family = "sony"

    def __init__(self, version: int | None = None) -> None:
        self.version = version          # 1 or 2 once known
        self.seq = 0                    # the next message's number (the headphones' ACK says which)
        self.queue: list[bytes] = []    # payloads waiting for the previous one's ACK
        self.waiting = False
        self.sent: tuple[bytes, float | None, int] = (b"", None, 0)   # the message waiting for its ACK: when, tries
        self.buffer = bytearray()
        self.wind: bool | None = None   # protocol 1: does it have wind noise reduction
        self.format2: int | None = None   # protocol 2: 0x15 or 0x17 (from its answer)
        self.level = 10
        self.voice = False

    # -- sending, one at a time --

    def _send(self, payload: bytes, kind: int = _S_CMD1) -> list[bytes]:
        self.queue.append(bytes([kind]) + payload)
        return self._next()

    def _next(self) -> list[bytes]:
        if self.waiting or not self.queue:
            return []
        item = self.queue.pop(0)
        self.waiting = True
        self.sent = (item, None, 0)
        return [sony_frame(item[0], self.seq, item[1:])]

    def overdue(self, now: float, wait_s: float) -> list[bytes]:
        """Called now and then: frames to send because the last message's ACK never came. It's
        sent once more; after that the next message goes, and the state is asked for again."""
        item, at, tries = self.sent
        if not self.waiting or not item:
            return []
        if at is None:   # (the first look since it was sent)
            self.sent = (item, now, tries)
            return []
        if now - at < wait_s:
            return []
        if tries < 1:
            self.sent = (item, now, tries + 1)
            return [sony_frame(item[0], self.seq, item[1:])]
        self.waiting = False
        self.seq = 1 - (self.seq & 1)
        if not self.queue and self.version is not None:
            return self.ask_state()
        return self._next()

    def hello(self) -> list[bytes]:
        return self._send(b"\x00\x00")   # "init": its answer says which protocol version

    def ask_state(self) -> list[bytes]:
        out = []
        if self.version == 2:
            out += self._send(bytes([0x66, self.format2 or 0x17]))
            out += self._send(b"\x22\x00")         # battery
        else:
            out += self._send(b"\x66\x02")
            out += self._send(b"\x10\x00")
        return out

    def set_mode(self, mode: str, level: int | None = None, voice: bool | None = None) -> list[bytes]:
        if level is not None:
            self.level = max(0, min(20, int(level)))
        if voice is not None:
            self.voice = bool(voice)
        # (Modes still waiting for their turn are out of date: only the newest goes.)
        self.queue = [q for q in self.queue if q[1:2] != b"\x68"]
        return self._send(self.encode_mode(mode))

    def encode_mode(self, mode: str) -> bytes:
        lvl, f = self.level, 1 if self.voice else 0
        if self.version == 2:
            fmt = self.format2 or 0x15
            wide = fmt == 0x17
            on = 0 if mode == "off" else 1
            amb = 1 if mode == "ambient" else 0
            if wide:
                return bytes([0x68, 0x17, 0x01, on, amb, 0x03 if mode == "wind" else 0x02, f, lvl])
            return bytes([0x68, 0x15, 0x01, on, amb, f, lvl])
        # protocol 1
        on = 0x00 if mode == "off" else 0x11
        if self.wind:
            sel = {"anc": 0x02, "wind": 0x01}.get(mode, 0x00)
            return bytes([0x68, 0x02, on, 0x02, sel, 0x01, f, 0 if mode in ("anc", "wind") else lvl])
        sel = 0x01 if mode == "anc" else 0x00
        return bytes([0x68, 0x02, on, 0x00, sel, 0x01, f, 0 if mode == "anc" else lvl])

    # -- reading --

    def feed(self, data: bytes) -> Result:
        res = Result()
        self.buffer += data
        while True:
            start = self.buffer.find(bytes([_S_START]))
            if start < 0:
                self.buffer.clear()
                break
            end = self.buffer.find(bytes([_S_END]), start + 1)
            if end < 0:
                del self.buffer[:start]
                break
            frame = bytes(self.buffer[start:end + 1])
            del self.buffer[:end + 1]
            msg = sony_unframe(frame)
            if msg is None:
                continue
            kind, seq, payload = msg
            if kind == _S_ACK:
                if seq != self.seq:
                    self.seq = seq
                self.waiting = False
                res.send += self._next()
                continue
            if kind in (_S_CMD1, _S_CMD2):
                res.send.append(sony_frame(_S_ACK, 1 - (seq & 1), b""))   # ACK it
                res.events += self._read(payload)
                # a version just learned: ask what it's set to
                if res.events and res.events[-1].get("type") == "hello":
                    res.send += self.ask_state()
        return res

    def _read(self, p: bytes) -> list[dict[str, Any]]:
        if not p:
            return []
        code = p[0]
        if code == 0x01 and self.version is None:      # init reply: 4 bytes = protocol 1, 8 = protocol 2
            self.version = 1 if len(p) == 4 else 2 if len(p) == 8 else None
            if self.version is None:
                return [{"type": "error", "text": "Unknown Sony protocol"}]
            return [{"type": "hello", "version": self.version}]
        if code in (0x67, 0x69):
            return self._read_mode(p)
        if self.version == 2 and code in (0x23, 0x25) or self.version != 2 and code in (0x11, 0x13):
            if len(p) >= 3:
                return [{"type": "battery", "level": max(0, min(100, p[2])), "charging": len(p) > 3 and p[3] == 1}]
        return []

    def _read_mode(self, p: bytes) -> list[dict[str, Any]]:
        if self.version == 2:
            if not 6 <= len(p) <= 8 or p[1] not in (0x15, 0x17, 0x22):
                return []
            self.format2 = p[1] if p[1] in (0x15, 0x17) else self.format2
            if p[3] == 0:
                mode = "off"
            elif p[1] == 0x22:
                mode = "ambient"
            elif p[1] == 0x17 and len(p) > 7:
                mode = "wind" if p[5] in (0x03, 0x05) else ("ambient" if p[4] == 1 else "anc")
            else:
                mode = "ambient" if p[4] == 1 else "anc"
            level = p[-1] if p[-1] <= 20 else self.level
            self.level, self.voice = level, p[-2] == 1
            return [{"type": "mode", "mode": mode, "level": level, "voice": self.voice, "wind": self.format2 == 0x17}]
        if len(p) != 8:
            return []
        self.wind = p[3] == 0x02
        if p[2] == 0x00:
            mode = "off"
        elif self.wind:
            mode = {0x00: "ambient", 0x01: "wind", 0x02: "anc"}.get(p[4], "ambient")
        else:
            mode = "anc" if p[4] == 0x01 else "ambient"
        level = p[7] if p[7] <= 20 else self.level
        self.level, self.voice = level, p[6] == 1
        return [{"type": "mode", "mode": mode, "level": level, "voice": self.voice, "wind": bool(self.wind)}]


# ---------------------------------------------------------------------------
# Samsung Galaxy Buds (Buds Pro, Buds2, Buds2 Pro, Buds FE; Buds Live)
# ---------------------------------------------------------------------------

BUDS_UUID_NEW = "2e73a4ad-332d-41fc-90e2-16bef06523f2"
BUDS_UUID_SPP = "00001101-0000-1000-8000-00805f9b34fb"
_B_SOM, _B_EOM = 0xFD, 0xDD
BUDS_NOISE_CONTROLS = 0x78          # [0 off, 1 noise cancelling, 2 ambient]
BUDS_NOISE_CONTROLS_UPDATE = 0x77   # the buds tell you it changed (touch and hold)
BUDS_SET_AMBIENT = 0x80             # Buds Live: [0 / 1]
BUDS_SET_ANC = 0x98                 # Buds Live: [0 / 1]
BUDS_EXTENDED_STATUS = 0x61


def crc16_xmodem(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def buds_frame(msg_id: int, payload: bytes = b"") -> bytes:
    """<FD> <length lo> <length hi: 0 for a request> <id> <payload> <CRC lo> <CRC hi> <DD>."""
    body = bytes([msg_id]) + bytes(payload)
    size = len(body) + 2
    crc = crc16_xmodem(body)
    return bytes([_B_SOM, size & 0xFF, (size >> 8) & 0x03]) + body + crc.to_bytes(2, "little") + bytes([_B_EOM])


class BudsProtocol:
    family = "buds"

    def __init__(self, live: bool = False) -> None:
        self.live = live
        self.buffer = bytearray()

    def hello(self) -> list[bytes]:
        return []   # the buds send their status on their own when you connect

    def ask_state(self) -> list[bytes]:
        return []

    def set_mode(self, mode: str, level: int | None = None, voice: bool | None = None) -> list[bytes]:
        if self.live:
            return [buds_frame(BUDS_SET_ANC, bytes([1 if mode == "anc" else 0])),
                    buds_frame(BUDS_SET_AMBIENT, bytes([1 if mode == "ambient" else 0]))]
        return [buds_frame(BUDS_NOISE_CONTROLS, bytes([{"anc": 1, "ambient": 2}.get(mode, 0)]))]

    def feed(self, data: bytes) -> Result:
        res = Result()
        self.buffer += data
        while True:
            start = self.buffer.find(bytes([_B_SOM]))
            if start < 0:
                self.buffer.clear()
                break
            del self.buffer[:start]
            if len(self.buffer) < 3:
                break
            size = (self.buffer[1] | (self.buffer[2] << 8)) & 0x3FF
            total = 3 + size + 1
            if size < 3 or size > 1000:
                del self.buffer[:1]
                continue
            if len(self.buffer) < total:
                break
            frame = bytes(self.buffer[:total])
            del self.buffer[:total]
            if frame[-1] != _B_EOM:
                continue
            body, crc = frame[3:3 + size - 2], int.from_bytes(frame[3 + size - 2:3 + size], "little")
            if crc16_xmodem(body) != crc:
                continue
            res.events += self._read(body[0], body[1:])
        return res

    def _read(self, msg_id: int, p: bytes) -> list[dict[str, Any]]:
        names = {0: "off", 1: "anc", 2: "ambient", 3: "adaptive"}
        if msg_id == BUDS_NOISE_CONTROLS_UPDATE and p:
            return [{"type": "mode", "mode": names.get(p[0], "off")}]
        if msg_id == BUDS_EXTENDED_STATUS and len(p) > 7:
            out: list[dict[str, Any]] = [{"type": "battery", "left": p[2], "right": p[3], "case": p[7],
                                          "level": min(v for v in (p[2], p[3]) if 0 <= v <= 100) if p[2] <= 100 or p[3] <= 100 else None}]
            if not self.live and len(p) > 12:
                out.append({"type": "mode", "mode": names.get(p[12], "off")})
            elif self.live and len(p) > 12:
                out.append({"type": "mode", "mode": "anc" if p[12] == 1 else "off"})
            return out
        return []


# ---------------------------------------------------------------------------
# Anker Soundcore (Life Q30, Life Q35)
# ---------------------------------------------------------------------------

SOUNDCORE_UUID_VENDOR = "0cf12d31-fac3-4553-bd80-d6832e700000"   # the last 5 hex digits vary
SOUNDCORE_UUID_SPP = "00001101-0000-1000-8000-00805f9b34fb"
_SC_OUT = bytes([0x08, 0xEE, 0x00, 0x00, 0x00])
_SC_IN = bytes([0x09, 0xFF, 0x00, 0x00, 0x01])
SC_SET_MODES = bytes([0x06, 0x81])
SC_MODE_ALERT = bytes([0x06, 0x01])
SC_STATE = bytes([0x01, 0x01])
_SC_AMBIENT = {"anc": 0, "ambient": 1, "off": 2}


def soundcore_frame(command: bytes, body: bytes = b"") -> bytes:
    """<08 EE 00 00 00> <command> <length of the whole packet, little-endian> <body> <sum>."""
    size = len(_SC_OUT) + 2 + 2 + len(body) + 1
    packet = _SC_OUT + bytes(command) + size.to_bytes(2, "little") + bytes(body)
    return packet + bytes([sum(packet) & 0xFF])


def soundcore_uuid_matches(uuid: str) -> bool:
    return str(uuid).lower()[:31] == SOUNDCORE_UUID_VENDOR[:31]


class SoundcoreProtocol:
    family = "soundcore"

    def __init__(self, state_layout: str = "a3028") -> None:
        self.layout = state_layout        # where the state packet keeps its modes (Life Q30)
        self.nc_mode = 1                  # outdoor (kept as the headphones last said)
        self.transparency = 0             # fully transparent
        self.buffer = bytearray()

    def hello(self) -> list[bytes]:
        return self.ask_state()

    def ask_state(self) -> list[bytes]:
        return [soundcore_frame(SC_STATE)]

    def set_mode(self, mode: str, level: int | None = None, voice: bool | None = None) -> list[bytes]:
        return [soundcore_frame(SC_SET_MODES, bytes([_SC_AMBIENT.get(mode, 2), self.nc_mode, self.transparency, 0]))]

    def feed(self, data: bytes) -> Result:
        res = Result()
        self.buffer += data
        while True:
            start = self.buffer.find(_SC_IN)
            if start < 0:
                del self.buffer[:max(0, len(self.buffer) - 4)]
                break
            del self.buffer[:start]
            if len(self.buffer) < 10:
                break
            size = int.from_bytes(self.buffer[7:9], "little")
            if size < 10 or size > 2000:
                del self.buffer[:1]
                continue
            if len(self.buffer) < size:
                break
            packet = bytes(self.buffer[:size])
            del self.buffer[:size]
            if sum(packet[:-1]) & 0xFF != packet[-1]:
                continue
            res.events += self._read(packet[5:7], packet[9:-1])
        return res

    def _modes(self, b: bytes) -> list[dict[str, Any]]:
        if len(b) < 4:
            return []
        self.nc_mode, self.transparency = b[1], b[2]
        return [{"type": "mode", "mode": {0: "anc", 1: "ambient", 2: "off"}.get(b[0], "off")}]

    def _read(self, command: bytes, body: bytes) -> list[dict[str, Any]]:
        if command == SC_MODE_ALERT:
            return self._modes(body)
        if command == SC_STATE and self.layout == "a3028" and len(body) >= 39:
            out = [{"type": "battery", "level": round(min(5, body[0]) * 20), "charging": body[1] == 1}]
            return out + self._modes(body[35:39])
        return []


# ---------------------------------------------------------------------------
# Which headphones are which
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Kind:
    """A kind of headphones GD Quiet knows: its protocol, its 3D look, what it can do."""
    family: str
    model: str               # the 3D model on the Headphones tab
    label: str
    modes: tuple[str, ...]
    level: bool = False      # has an ambient sound level (Sony)
    tested_by: str = ""      # the open-source project whose findings this follows


SONY_CLASSIC = Kind("sony", "sony-classic", "Sony over-ear", ("anc", "ambient", "off"), True, "SonyHeadphonesClient, Gadgetbridge")
SONY_SLEEK = Kind("sony", "sony-sleek", "Sony over-ear", ("anc", "ambient", "off"), True, "Gadgetbridge")
SONY_BUDS = Kind("sony", "buds-disc", "Sony earbuds", ("anc", "ambient", "off"), True, "Gadgetbridge")
BUDS = Kind("buds", "buds-round", "Galaxy Buds", ("anc", "ambient", "off"), False, "Gadgetbridge, GalaxyBudsClient")
BUDS_LIVE = Kind("buds", "buds-round", "Galaxy Buds Live", ("anc", "ambient", "off"), False, "Gadgetbridge, GalaxyBudsClient")
SOUNDCORE = Kind("soundcore", "soundcore", "Soundcore", ("anc", "ambient", "off"), False, "OpenSCQ30")


# Soundcore's headphones and earbuds: Life, Liberty, Space, AeroFit, Sport, Sleep, and the short
# names (Q20i, P40i, A25i, K20i, C30i, R50i, V20i). Not its speakers (Motion, Boom, Flare, "Soundcore 2").
_SOUNDCORE_HEADPHONES = re.compile(r"\bsoundcore\b.*\b(life|liberty|space|aerofit|aeroclip|sport|sleep|[qpakcrv]\d{2}i?)\b")


def identify(name: str, uuids: list[str] | tuple[str, ...] = ()) -> Kind | None:
    """Which kind a paired device is, from its Bluetooth name and the services it offers."""
    n = " ".join(str(name or "").split())
    low = n.lower()
    u = [str(x).lower() for x in uuids]
    if re.search(r"\bwh-1000xm[56]\b", low):
        return SONY_SLEEK
    if re.search(r"\bwh-1000xm[34]\b|\bwh-ch720n\b|\bwh-xb910n\b|\bwh-h910n\b", low):
        return SONY_CLASSIC
    if re.search(r"\bwf-1000xm[345]\b|\blinkbuds\b|\bwf-c700n\b|\bwf-sp800n\b", low):
        return SONY_BUDS
    if SONY_UUID_V2 in u or SONY_UUID_V1 in u:
        return SONY_CLASSIC
    if "galaxy buds live" in low or re.search(r"\bbuds live\b", low):
        return BUDS_LIVE
    if re.search(r"galaxy buds ?(2 ?pro|2|pro|fe)\b", low) or re.search(r"\bbuds ?(2 ?pro|2|pro|fe)\b", low):
        return BUDS
    if re.search(r"\b(life )?q3[05]\b", low) or _SOUNDCORE_HEADPHONES.search(low):
        return SOUNDCORE
    # (Soundcore speakers have the brand in their name too, and can offer the same service.)
    if "soundcore" not in low and any(soundcore_uuid_matches(x) for x in u):
        return SOUNDCORE
    return None


def protocol_for(kind: Kind) -> Any:
    if kind.family == "sony":
        return SonyProtocol()
    if kind.family == "buds":
        return BudsProtocol(live=kind is BUDS_LIVE)
    return SoundcoreProtocol()


def service_uuids(kind: Kind) -> list[str]:
    """The services to try, best first."""
    if kind.family == "sony":
        return [SONY_UUID_V2, SONY_UUID_V1]
    if kind.family == "buds":
        return [BUDS_UUID_NEW, BUDS_UUID_SPP]
    return [SOUNDCORE_UUID_VENDOR, SOUNDCORE_UUID_SPP]
