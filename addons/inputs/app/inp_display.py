"""The Input display add-on: a small overlay for OBS that shows your jumps as you press them
(a click, Space, Up or W, the keys Geometry Dash jumps with), with a press count and presses
per second, for streams and record videos.

It only looks at whether those keys are down (Windows' GetAsyncKeyState), a few hundred times a
second while it's on: it never presses anything or changes what Geometry Dash gets. The
overlay is a page served on this PC only (127.0.0.1), added to OBS as a Browser source."""

from __future__ import annotations

import ctypes
import json
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
from typing import Any

from addon_kit import cfg
from diagnostics import log

KEYS = {"click": 0x01, "space": 0x20, "up": 0x26, "w": 0x57}
POLL_S = 0.004
CPS_WINDOW_S = 1.0
HOST = "127.0.0.1"
DEFAULT_PORT = 8780   # (not the OBS overlay's 8765, nor the phone remote's 8766 to 8770)
FRONT_CHECK_S = 0.5


class ExclusiveServer(ThreadingHTTPServer):
    """A port another program already listens on is refused: the standard server sets
    SO_REUSEADDR, which on Windows lets two programs share a port (as remote.py does)."""

    allow_reuse_address = False

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):   # (Windows)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

OVERLAY = """<!doctype html><html><head><meta charset="utf-8"><title>GD Quiet inputs</title>
<style>
html,body{margin:0;background:transparent;font:700 15px "Segoe UI",Arial,sans-serif;color:#fff;overflow:hidden}
.box{display:inline-flex;align-items:center;gap:10px;padding:8px 12px;border-radius:8px;background:rgba(14,15,18,.72)}
.key{width:64px;height:40px;border-radius:6px;border:2px solid rgba(255,255,255,.35);display:grid;place-items:center;letter-spacing:.06em;transition:background .03s}
.key.on{background:#41c6dc;border-color:#41c6dc;color:#0c1114}
.num{display:flex;flex-direction:column;line-height:1.15;font-variant-numeric:tabular-nums}
.num small{font-weight:600;font-size:11px;opacity:.7}
</style></head><body><div class="box"><div class="key" id="k">JUMP</div>
<div class="num"><span id="n">0</span><small>presses</small></div><div class="num"><span id="c">0</span><small>per second</small></div></div>
<script>
async function tick(){try{const r=await fetch("/state",{cache:"no-store"});const d=await r.json();
document.getElementById("k").classList.toggle("on",d.down);document.getElementById("n").textContent=d.presses;
document.getElementById("c").textContent=d.cps;}catch(e){}setTimeout(tick,16);}tick();
</script></body></html>"""


class Inputs:
    PAGE_METHODS = ("state", "inputs_reset")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.down = False
        self.presses = 0
        self._times: deque[float] = deque()
        self._lock = threading.Lock()
        self._poll: threading.Thread | None = None
        self._server: ThreadingHTTPServer | None = None
        self._port = 0
        self._stop = threading.Event()
        self.error = ""

    # ---- reading the keys ----

    def _read(self) -> bool:
        get = ctypes.windll.user32.GetAsyncKeyState
        return any(get(vk) & 0x8000 for vk in KEYS.values())

    def _poll_loop(self) -> None:
        front, checked = False, 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now - checked >= FRONT_CHECK_S:   # (only Geometry Dash's jumps: not typing in chat or clicking in OBS)
                checked = now
                try:
                    front = bool(self.app._game_in_front())
                except Exception:
                    front = False
            try:
                now_down = front and self._read()
            except Exception:
                now_down = False
            self.press(now_down, now)
            time.sleep(POLL_S)

    def press(self, now_down: bool, now: float) -> None:
        """One reading: a press counts when the keys go from up to down."""
        with self._lock:
            if now_down and not self.down:
                self.presses += 1
                self._times.append(now)
            self.down = now_down
            while self._times and now - self._times[0] > CPS_WINDOW_S:
                self._times.popleft()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {"down": self.down, "presses": self.presses, "cps": len(self._times)}

    def inputs_reset(self) -> dict[str, Any]:
        with self._lock:
            self.presses = 0
            self._times.clear()
        return self.state()

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        if event == "level_starts":
            self.inputs_reset()

    # ---- the overlay page ----

    def _start(self, port: int) -> None:
        inputs = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:   # noqa: N802
                if self.path.startswith("/state"):
                    body, kind = json.dumps(inputs.snapshot()).encode(), "application/json"
                elif self.path in ("/", "/index.html"):
                    body, kind = OVERLAY.encode(), "text/html; charset=utf-8"
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_a: Any) -> None:
                pass

        try:
            self._server = ExclusiveServer((HOST, port), Handler)
        except OSError as exc:
            self.error = f"Port {port} is in use: pick another one."
            log().info("Input display: %s", exc)
            return
        self._port = port
        self.error = ""
        self._stop.clear()
        threading.Thread(target=self._server.serve_forever, daemon=True, name="GDQuiet-InputsWeb").start()
        self._poll = threading.Thread(target=self._poll_loop, daemon=True, name="GDQuiet-Inputs")
        self._poll.start()

    def _halt(self) -> None:
        self._stop.set()
        if self._server is not None:
            server, self._server = self._server, None
            threading.Thread(target=lambda: (server.shutdown(), server.server_close()), daemon=True).start()
        self._port = 0

    def sync(self) -> None:
        c = cfg(self.app, "inp_on", "inp_port")
        port = int(max(1024, min(65535, int(c["inp_port"] or DEFAULT_PORT))))
        if c["inp_on"] and self._server is None:
            self._start(port)
        elif self._server is not None and (not c["inp_on"] or port != self._port):
            self._halt()

    def tick(self) -> None:
        self.sync()

    def state(self) -> dict[str, Any]:
        self.sync()
        running = self._server is not None
        return {**self.snapshot(), "running": running, "url": f"http://{HOST}:{self._port}/" if running else "", "error": self.error}

    def close(self) -> None:
        self._halt()


DEFAULTS: dict[str, Any] = {"inp_on": False, "inp_port": DEFAULT_PORT}
PROFILE_KEYS = ("inp_on",)


def make(app: Any) -> Inputs:
    return Inputs(app)
