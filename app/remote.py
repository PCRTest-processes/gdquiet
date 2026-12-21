"""Phone remote (Settings > Phone remote, off until turned on): a page for your phone, on
the same Wi-Fi, to pause watching, mute, unmute, change the mute %, save a clip or switch
setup profile, and see the % live.

Unlike the OBS overlay (this PC only), this server is reachable from your home network,
so it's careful about who it answers:
- only addresses of a home network (private ranges: 192.168.x, 10.x, 172.16-31.x) and
  this PC; anything else is refused;
- every page and request needs the random key in the link (compared in constant time),
  and an address that keeps getting it wrong is shut out for a while;
- requests are small and only GET or POST; nothing is read from or sent to Geometry Dash.

app_remote.py starts and stops it and does what the page asks."""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _ExclusiveServer(ThreadingHTTPServer):
    """A port another program already listens on is refused (so the next one is tried).
    The standard server sets SO_REUSEADDR, which on Windows lets two programs share a port:
    the phone's requests could then reach the other one."""

    allow_reuse_address = False

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):   # (Windows)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()
from typing import Any, Callable

DEFAULT_PORT = 8766
MAX_BODY = 2048
BAD_KEY_LIMIT = 20          # wrong keys from one address in BAD_KEY_WINDOW_S...
BAD_KEY_WINDOW_S = 600.0    # ...and it's refused for the rest of that window


# Home networks (and this PC). Listed on purpose: Python's is_private also counts reserved
# ranges (documentation, benchmarking) that aren't anyone's home network.
HOME_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
    "::1/128", "fc00::/7", "fe80::/10",
))


def lan_allowed(address: str) -> bool:
    """A home-network address (or this PC): the only ones the remote answers."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip.version == net.version and ip in net for net in HOME_NETWORKS)


def lan_addresses() -> list[str]:
    """This PC's addresses on its home network (for the link to open on the phone)."""
    found: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("192.168.0.1", 9))   # (UDP connect sends nothing: it only picks the route)
            found.append(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass
    try:
        for addr in socket.gethostbyname_ex(socket.gethostname())[2]:
            if addr not in found:
                found.append(addr)
    except OSError:
        pass
    return [a for a in found if lan_allowed(a) and not ipaddress.ip_address(a).is_loopback]


MANIFEST = {
    "name": "GD Quiet remote",
    "short_name": "GD Quiet",
    "start_url": "./",
    "scope": "./",
    "display": "standalone",
    "background_color": "#1a1b1e",
    "theme_color": "#141518",
    "icons": [{"src": "logo.png", "sizes": "256x256", "type": "image/png", "purpose": "any"}],
}


class RemoteServer:
    def __init__(self, get_key: Callable[[], str], get_state: Callable[[], dict[str, Any]],
                 do: Callable[[str, str], tuple[bool, str]], page: str, logo: bytes = b"",
                 get_strings: Callable[[], dict[str, Any]] | None = None) -> None:
        self._get_key = get_key
        self._get_state = get_state
        self._do = do
        self._page = page.encode("utf-8")
        self._logo = logo   # (the page's header and the phone's icon for it)
        # The page's text in GD Quiet's language: {"lang", "strings"} (English: no strings).
        self._get_strings = get_strings or (lambda: {"lang": "en", "strings": {}})
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._bad: dict[str, list[float]] = {}
        self._bad_lock = threading.Lock()
        self.port = 0

    @property
    def running(self) -> bool:
        return self._server is not None

    def _shut_out(self, address: str) -> bool:
        now = time.monotonic()
        with self._bad_lock:
            recent = [t for t in self._bad.get(address, []) if now - t < BAD_KEY_WINDOW_S]
            self._bad[address] = recent
            return len(recent) >= BAD_KEY_LIMIT

    def _note_bad(self, address: str) -> None:
        with self._bad_lock:
            self._bad.setdefault(address, []).append(time.monotonic())

    def start(self, port: int = DEFAULT_PORT, tries: int = 5) -> int:
        """Start on `port` (or the next free one). Returns the port; raises OSError."""
        if self._server is not None:
            return self.port
        owner = self
        last: OSError | None = None

        class Handler(BaseHTTPRequestHandler):
            server_version = "GDQuiet"
            sys_version = ""

            def log_message(self, *_a: Any) -> None:   # (no request log)
                pass

            def _send(self, status: int, body: bytes, ctype: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                 "connect-src 'self'; img-src 'self'; manifest-src 'self'")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, status: int, data: dict[str, Any]) -> None:
                self._send(status, json.dumps(data).encode("utf-8"), "application/json")

            def _route(self) -> str | None:
                """What's asked for after /r/<key>/, or None (already answered).

                Only a wrong key under /r/ counts against an address: phones ask for
                /favicon.ico and /apple-touch-icon*.png by themselves on every load, and
                those shut the real phone out. The right key always gets through."""
                address = self.client_address[0]
                if not lan_allowed(address):
                    self._send(403, b"GD Quiet's phone remote only answers your home network.", "text/plain")
                    return None
                parts = self.path.split("?", 1)[0].split("/")
                if len(parts) < 3 or parts[1] != "r":
                    self._send(404, b"Not found. Open the link shown in GD Quiet (Settings > Phone remote).", "text/plain")
                    return None
                key = owner._get_key()
                if key and hmac.compare_digest(parts[2].encode(), key.encode()):
                    return "/".join(parts[3:])
                if owner._shut_out(address):
                    self._send(429, b"Too many wrong links: wait a few minutes.", "text/plain")
                    return None
                owner._note_bad(address)
                self._send(404, b"Not found. Open the link shown in GD Quiet (Settings > Phone remote).", "text/plain")
                return None

            def do_GET(self) -> None:
                what = self._route()
                if what is None:
                    return
                if what == "" and not self.path.split("?", 1)[0].endswith("/"):
                    # (The page's links are relative to /r/<key>/: without the slash they'd miss.)
                    self.send_response(301)
                    self.send_header("Location", self.path.split("?", 1)[0] + "/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif what == "":
                    self._send(200, owner._page, "text/html; charset=utf-8")
                elif what == "state":
                    self._json(200, owner._get_state())
                elif what == "strings":
                    self._json(200, owner._get_strings())
                elif what == "logo.png" and owner._logo:
                    self._send(200, owner._logo, "image/png")
                elif what == "manifest.webmanifest":
                    # "Add to Home Screen": opens like an app, with GD Quiet's name and icon.
                    self._send(200, json.dumps(MANIFEST).encode("utf-8"), "application/manifest+json")
                else:
                    self._send(404, b"Not found.", "text/plain")

            def do_POST(self) -> None:
                what = self._route()
                if what is None:
                    return
                if what != "do":
                    self._send(404, b"Not found.", "text/plain")
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                if not 0 < length <= MAX_BODY:
                    self._json(400, {"ok": False, "message": "Bad request"})
                    return
                try:
                    data = json.loads(self.rfile.read(length).decode("utf-8"))
                except ValueError:
                    data = None
                if not isinstance(data, dict) or not isinstance(data.get("do"), str):
                    self._json(400, {"ok": False, "message": "Bad request"})
                    return
                ok, message = owner._do(data["do"][:40], str(data.get("arg") or "")[:80])
                self._json(200, {"ok": ok, "message": message})

        # Every network this PC is on (the phone is another device). The tests listen on this
        # PC only (GDQUIET_REMOTE_HOST): all networks makes Windows Firewall ask about Python.
        host = os.environ.get("GDQUIET_REMOTE_HOST") or "0.0.0.0"
        for p in range(port, port + max(1, tries)):
            try:
                server = _ExclusiveServer((host, p), Handler)
            except OSError as exc:
                last = exc
                continue
            server.daemon_threads = True
            self._server, self.port = server, p
            self._thread = threading.Thread(target=server.serve_forever, daemon=True, name="GDQuiet-Remote")
            self._thread.start()
            return p
        raise last or OSError("no free port")

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()
        self.port = 0
