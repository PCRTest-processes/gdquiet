"""Headphones (beta): one pair of headphones' connection and noise mode, for the Headphones tab
and for GD Quiet switching modes when it mutes. Runs the conversation (hp_protocols.py)
over a Bluetooth connection (hp_link.py), or pretends to (demo mode: virtual headphones,
so the tab can be tried without any).

Thread-safe; nothing here blocks the caller for long (connecting happens on its own thread).
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

import hp_protocols as P
from diagnostics import log

DEMO_MODELS = ("sony-classic", "sony-sleek", "soundcore", "buds-round", "buds-disc")
DEMO_LABELS = {
    "sony-classic": "Demo: Sony WH-1000XM4", "sony-sleek": "Demo: Sony WH-1000XM5", "soundcore": "Demo: Soundcore Life Q30",
    "buds-round": "Demo: Galaxy Buds2 Pro", "buds-disc": "Demo: Sony WF-1000XM5",
}
RECONNECT_S = 20.0
ANSWER_WAIT_S = 2.5


class HeadphonesManager:
    def __init__(self, link_factory: Any = None, list_devices: Callable[[], list[dict[str, Any]]] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = threading.RLock()
        self._link_factory = link_factory
        self._list = list_devices
        self._clock = clock
        self._link: Any = None
        self._protocol: Any = None
        self._kind: P.Kind | None = None
        self._device: dict[str, Any] = {}
        self._want_device = ""            # stay connected to this one (reconnects when it drops)
        self._retry_at = 0.0
        self.status = "off"               # off | connecting | connected | error | demo
        self.message = ""
        self.mode = ""                    # anc | ambient | wind | off ("" until known)
        self.level = 10
        self.voice = False
        self.battery: dict[str, Any] = {}
        self.demo_model = ""
        self._asked_at = 0.0
        self._pending_mode = ""           # sent, not confirmed yet
        self._listeners: list[Callable[[], None]] = []

    # ---- what the page shows ----

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            kind = self._kind
            return {
                "status": self.status,
                "message": self.message,
                "device": dict(self._device),
                "model": (kind.model if kind else self.demo_model) or "",
                "family": kind.family if kind else "",
                "label": kind.label if kind else "",
                "modes": list(kind.modes) if kind else ["anc", "ambient", "off"],
                "has_level": bool(kind and kind.level) or self.demo_model in ("sony-classic", "sony-sleek", "buds-disc"),
                "wind": bool(getattr(self._protocol, "wind", False)) or getattr(self._protocol, "format2", None) == 0x17,
                "mode": self.mode,
                "pending": self._pending_mode,
                "level": self.level,
                "voice": self.voice,
                "battery": dict(self.battery),
                "demo": self.status == "demo",
                "demo_model": self.demo_model,
                "tested_by": kind.tested_by if kind else "",
            }

    def devices(self) -> list[dict[str, Any]]:
        """Paired Bluetooth devices, with which kind GD Quiet takes each for (or none)."""
        rows = []
        for d in (self._list() if self._list else []):
            kind = P.identify(d.get("name", ""), d.get("uuids") or [])
            rows.append({"id": d.get("id", ""), "name": d.get("name", ""), "connected": bool(d.get("connected")),
                         "supported": kind is not None, "model": kind.model if kind else "", "label": kind.label if kind else ""})
        rows.sort(key=lambda r: (not r["supported"], not r["connected"], r["name"].casefold()))
        return rows

    def on_change(self, fn: Callable[[], None]) -> None:
        self._listeners.append(fn)

    def _changed(self) -> None:
        for fn in list(self._listeners):
            try:
                fn()
            except Exception:
                pass

    # ---- connecting ----

    def connect(self, device_id: str, name: str = "", uuids: list[str] | None = None) -> bool:
        kind = P.identify(name, uuids or [])
        if kind is None:
            with self._lock:
                self.status, self.message = "error", "GD Quiet doesn't know how to control these headphones."
            return False
        with self._lock:
            self._close_link()
            self.demo_model = ""
            self._want_device = device_id
            self._kind = kind
            self._device = {"id": device_id, "name": name}
            self._protocol = P.protocol_for(kind)
            self.status, self.message = "connecting", f"Connecting to {name}..."
            self.mode, self.battery, self._pending_mode = "", {}, ""
            self._open(device_id, kind)
        self._changed()
        return True

    def _open(self, device_id: str, kind: P.Kind) -> None:
        factory = self._link_factory
        if factory is None:
            from hp_link import RfcommLink as factory   # (Windows' Bluetooth API: only when used)
        link = factory(device_id, P.service_uuids(kind), self._on_data, self._on_closed, self._on_open)
        self._link = link
        link.start()

    def _on_open(self, service: str) -> None:
        with self._lock:
            if self._protocol is None:
                return
            self.status, self.message = "connected", f"Connected to {self._device.get('name') or 'your headphones'}."
            self._asked_at = self._clock()
            out = self._protocol.hello()
        log().info("Headphones: connected (%s, service %s)", self._kind.family if self._kind else "?", service)
        self._write(out)
        self._changed()

    def _on_data(self, data: bytes) -> None:
        with self._lock:
            if self._protocol is None:
                return
            res = self._protocol.feed(data)
            for ev in res.events:
                self._event(ev)
        self._write(res.send)
        if res.events:
            self._changed()

    def _event(self, ev: dict[str, Any]) -> None:
        t = ev.get("type")
        if t == "mode":
            self.mode = ev.get("mode", self.mode)
            if "level" in ev:
                self.level = int(ev["level"])
            if "voice" in ev:
                self.voice = bool(ev["voice"])
            if self._pending_mode == self.mode:
                self._pending_mode = ""
        elif t == "battery":
            self.battery = {k: v for k, v in ev.items() if k != "type" and v is not None}
        elif t == "error":
            self.message = str(ev.get("text") or "")

    def _on_closed(self, reason: str) -> None:
        with self._lock:
            if self.status == "demo":
                return
            self._link = None
            self.status = "error"
            self.message = f"Lost the connection to {self._device.get('name') or 'the headphones'}: {reason}"
            self._retry_at = self._clock() + RECONNECT_S
        log().info("Headphones: disconnected (%s)", reason)
        self._changed()

    def _write(self, frames: list[bytes]) -> None:
        link = self._link
        for f in frames or []:
            if link is not None:
                link.send(f)

    def _close_link(self) -> None:
        if self._link is not None:
            try:
                self._link.close()
            except Exception:
                pass
        self._link = None

    def disconnect(self) -> None:
        with self._lock:
            self._want_device = ""
            self._close_link()
            self._protocol = None
            self._kind = None
            self._device = {}
            self.status, self.message, self.mode, self.battery, self.demo_model = "off", "", "", {}, ""
        self._changed()

    def tick(self) -> None:
        """Called every few seconds: reconnect a pair that dropped (they came back on), and
        carry on after a message they never answered."""
        self._write(self._overdue())
        with self._lock:
            if self.status == "error" and self._want_device and self._kind and self._clock() >= self._retry_at:
                self._retry_at = self._clock() + RECONNECT_S
                self._protocol = P.protocol_for(self._kind)
                self.status, self.message = "connecting", f"Connecting to {self._device.get('name') or 'your headphones'} again..."
                self._open(self._want_device, self._kind)

    def _overdue(self) -> list[bytes]:
        """A message without an answer for ANSWER_WAIT_S: it's sent once more, then given up
        (one lost answer held up every change after it, while the page showed them as done)."""
        with self._lock:
            check = getattr(self._protocol, "overdue", None)
            if self.status != "connected" or not callable(check):
                return []
            return list(check(self._clock(), ANSWER_WAIT_S))

    # ---- noise mode ----

    def set_mode(self, mode: str, level: int | None = None, voice: bool | None = None) -> bool:
        if mode not in P.MODES:
            return False
        frames: list[bytes] = []
        with self._lock:
            if self.status == "demo":
                self.mode = mode
                if level is not None:
                    self.level = max(0, min(20, int(level)))
                if voice is not None:
                    self.voice = bool(voice)
                demo = True
            elif self.status == "connected" and self._protocol is not None:
                if self._kind and mode not in self._kind.modes and mode != "wind":
                    return False
                if level is not None:
                    self.level = max(0, min(20, int(level)))
                frames = self._protocol.set_mode(mode, level, voice)
                self._pending_mode = mode
                # (Most headphones confirm a change; the ones that don't are taken at their word.)
                self.mode = mode
                demo = False
            else:
                return False
        if not demo:
            self._write(self._overdue() + frames)
        self._changed()
        return True

    # ---- demo: virtual headphones ----

    def demo(self, model: str) -> None:
        with self._lock:
            self._close_link()
            self._want_device = ""
            self._protocol = None
            self._kind = None
            if model not in DEMO_MODELS:
                self.status, self.message, self.demo_model, self.mode = "off", "", "", ""
            else:
                self.demo_model = model
                self._device = {"id": "", "name": DEMO_LABELS[model]}
                self.status = "demo"
                self.message = "Virtual headphones: everything works except that nothing is sent anywhere."
                self.mode = self.mode or "anc"
                self.battery = {"level": 80} if not model.startswith("buds") else {"left": 90, "right": 85, "case": 60, "level": 85}
        self._changed()
