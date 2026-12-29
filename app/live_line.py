"""An open line to GD Quiet's server, so a friend's message is there in about a second instead of the
next time it's asked for (the server's side: cloudflare/src/line.js).

It's one WebSocket that waits. All that ever comes down it is "new": whoever opened it then asks for the
messages the way it always did. All that goes up it is a "ping" now and then, to notice a line that
died without a word (the PC slept, the Wi-Fi changed). Without a line everything still works, only later.

GD Quiet (app_friends.py) and GD Quiet Watcher (friend_watch.py) both use this. Windows itself (WinHTTP)
does it, through ctypes: the Watcher has none of Python's parts that go online, and nothing of GD Quiet's
own is imported here.

follow() is called every second or so by whoever uses it: it never waits for anything."""

from __future__ import annotations

import ctypes
import os
import random
import threading
import time
from ctypes import wintypes
from typing import Any, Callable

HOST = "gdquiet-api.plugtopower.com"   # (online_api.API_BASE's)
PATH = "/v1/inbox/live"
PING_S = 240.0         # a "ping" this often...
PONG_S = 20.0          # ...answered within this, or the line is dead
SLEPT_S = 90.0         # follow() wasn't called for this long: the PC slept, so the line can't be trusted
AGAIN_S, AGAIN_MOST_S = 5.0, 600.0   # after a line that couldn't be opened, and at most after many
REFUSED_S = 900.0      # after the server said no (signed out there, or it has no lines right now)

_UPGRADE, _KEEPALIVE = 114, 116        # WINHTTP_OPTION_UPGRADE_TO_WEB_SOCKET, _WEB_SOCKET_KEEPALIVE_INTERVAL
_TEXT, _CLOSE = 2, 4                   # WINHTTP_WEB_SOCKET_UTF8_MESSAGE_BUFFER_TYPE, _CLOSE_


def _winhttp() -> Any:
    h = ctypes.WinDLL("winhttp", use_last_error=True)   # (its own copy: ctypes.windll's is shared, with whatever types others gave it)
    handle, dword, text = ctypes.c_void_p, wintypes.DWORD, wintypes.LPCWSTR
    for name, takes, gives in (
        ("WinHttpOpen", (text, dword, text, text, dword), handle), ("WinHttpConnect", (handle, text, wintypes.WORD, dword), handle),
        ("WinHttpOpenRequest", (handle, text, text, text, text, handle, dword), handle), ("WinHttpSetTimeouts", (handle, *[ctypes.c_int] * 4), wintypes.BOOL),
        ("WinHttpSetOption", (handle, dword, handle, dword), wintypes.BOOL),
        ("WinHttpSendRequest", (handle, text, dword, handle, dword, dword, handle), wintypes.BOOL), ("WinHttpReceiveResponse", (handle, handle), wintypes.BOOL),
        ("WinHttpQueryHeaders", (handle, dword, text, handle, handle, handle), wintypes.BOOL), ("WinHttpCloseHandle", (handle,), wintypes.BOOL),
        ("WinHttpWebSocketCompleteUpgrade", (handle, handle), handle), ("WinHttpWebSocketSend", (handle, dword, handle, dword), dword),
        ("WinHttpWebSocketReceive", (handle, handle, dword, handle, handle), dword), ("WinHttpWebSocketShutdown", (handle, wintypes.WORD, handle, dword), dword)):
        getattr(h, name).argtypes, getattr(h, name).restype = takes, gives
    return h


class Refused(OSError):
    """The server answered, and it was a no."""


class WebSocket:
    """One WebSocket. receive() waits, on a thread of its own; send() and hang_up() come from another."""

    def __init__(self, key: str, agent: str, host: str = HOST, port: int = 443, secure: bool = True) -> None:
        if os.environ.get("GDQUIET_NO_ONLINE_API"):
            raise OSError("off (the tests)")
        self.h, self.opened, self.socket = _winhttp(), [], None
        self._lock = threading.Lock()
        try:
            session = self._keep(self.h.WinHttpOpen(agent, 4, None, None, 0))   # (4: Windows' own proxy settings)
            self.h.WinHttpSetTimeouts(session, 8000, 8000, 8000, 15000)
            every = wintypes.DWORD(30000)   # (Windows' own small sign of life, so nothing between here and there closes it)
            self.h.WinHttpSetOption(session, _KEEPALIVE, ctypes.byref(every), 4)
            request = self._keep(self.h.WinHttpOpenRequest(self._keep(self.h.WinHttpConnect(session, host, port, 0)), "GET", PATH, None, None, None, 0x00800000 if secure else 0))
            self._did(self.h.WinHttpSetOption(request, _UPGRADE, None, 0))
            self._did(self.h.WinHttpSendRequest(request, f"Authorization: Bearer {key}\r\n", 0xFFFFFFFF, None, 0, 0, None))
            self._did(self.h.WinHttpReceiveResponse(request, None))
            status, size = wintypes.DWORD(0), wintypes.DWORD(4)
            self._did(self.h.WinHttpQueryHeaders(request, 19 | 0x20000000, None, ctypes.byref(status), ctypes.byref(size), None))
            if status.value != 101:
                raise Refused(status.value, "no line")
            self.socket = self._keep(self.h.WinHttpWebSocketCompleteUpgrade(request, None))
            self.h.WinHttpSetTimeouts(self.socket, 0, 0, 8000, 0)   # (it may wait for hours)
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _did(result: Any) -> Any:
        if not result:
            raise OSError(ctypes.get_last_error(), "couldn't reach GD Quiet's server")
        return result

    def _keep(self, result: Any) -> Any:
        self.opened.append(self._did(result))
        return result

    def receive(self) -> str | None:
        """The next thing that comes (None: the line is closed)."""
        room, got, kind, said = ctypes.create_string_buffer(256), wintypes.DWORD(0), ctypes.c_int(0), b""
        while len(said) < 4096:
            if self.h.WinHttpWebSocketReceive(self.socket, room, len(room), ctypes.byref(got), ctypes.byref(kind)) or kind.value == _CLOSE:
                return None
            said += room.raw[:got.value]
            if kind.value in (0, _TEXT):   # (1 and 3: only a part of it)
                return said.decode("utf-8", "replace")
        return None

    def send(self, text: str) -> bool:
        with self._lock:
            return self.socket is not None and not self.h.WinHttpWebSocketSend(self.socket, _TEXT, text.encode("utf-8"), len(text.encode("utf-8")))

    def hang_up(self) -> None:
        """Say goodbye: receive() then ends by itself, and its thread close()s this."""
        with self._lock:
            if self.socket is not None:
                self.h.WinHttpWebSocketShutdown(self.socket, 1000, None, 0)

    def close(self) -> None:
        with self._lock:
            self.socket = None
            while self.opened:
                self.h.WinHttpCloseHandle(self.opened.pop())


class _Call:
    """One line, from opening it to its end."""

    def __init__(self) -> None:
        self.ws: Any = None
        self.over = self.dropped = self.refused = False
        self.since = 0.0                    # when it opened (0: it hasn't yet)
        self.pinged = self.heard = 0.0


class Line:
    """`new`: called (on another thread) when there's something to ask for, and as the line opens."""

    def __init__(self, new: Callable[[], None], agent: str = "GDQuiet", opener: Callable[[str, str], Any] = WebSocket) -> None:
        self.new, self.agent, self.opener = new, agent, opener
        self._call: _Call | None = None
        self._who = ""
        self._again_at = self._followed_at = float("-inf")
        self._failed = 0

    @property
    def open(self) -> bool:
        call = self._call
        return call is not None and bool(call.since) and not call.over

    def follow(self, who: str, key: Callable[[], str | None], now: float | None = None) -> None:
        """`who` it's for ("": nobody, so no line), and what gives their key once one is opened."""
        now = time.monotonic() if now is None else now
        slept, self._followed_at = now - self._followed_at > SLEPT_S, now
        if who != self._who:
            self._drop()
            self._who, self._failed, self._again_at = who, 0, float("-inf")
        call = self._call
        if call is None:
            if who and now >= self._again_at:
                call = self._call = _Call()
                threading.Thread(target=self._run, args=(call, key), daemon=True, name="GDQuiet-Line").start()
        elif call.over:
            self._call = None
            if call.since and now - call.since > 60.0:   # (it was fine: the server was updated, say. Not everyone's at once)
                self._failed, wait = 0, 1.0 + random.random() * 9.0
            else:
                wait = REFUSED_S if call.refused else min(AGAIN_MOST_S, AGAIN_S * 2 ** min(self._failed, 10))
                wait *= 0.8 + 0.4 * random.random()
                self._failed += 1
            self._again_at = now + wait
        elif call.since:
            if slept or call.pinged > call.heard and now - call.pinged > PONG_S:
                self._drop()
                self._again_at = now + 1.0
            elif now - max(call.since, call.pinged) >= PING_S:
                call.pinged = now
                threading.Thread(target=call.ws.send, args=("ping",), daemon=True, name="GDQuiet-Line-ping").start()   # (a dead line can keep it waiting)

    def close(self) -> None:
        self._who = ""
        self._drop()

    def _drop(self) -> None:
        call, self._call = self._call, None
        if call is not None:
            call.dropped = True
            if call.ws is not None:
                threading.Thread(target=call.ws.hang_up, daemon=True, name="GDQuiet-Line-end").start()

    def _run(self, call: _Call, key: Callable[[], str | None]) -> None:
        try:
            token = key()
            if not token:
                return
            call.ws = self.opener(token, self.agent)
            if call.dropped:
                return
            call.since = call.heard = time.monotonic()
            self._failed = 0
            self.new()   # (what came while there was no line)
            while (said := call.ws.receive()) is not None and not call.dropped:
                call.heard = time.monotonic()
                if said == "new":
                    self.new()
        except Refused:
            call.refused = True
        except OSError:
            pass
        finally:
            call.over = True
            if call.ws is not None:
                call.ws.close()
