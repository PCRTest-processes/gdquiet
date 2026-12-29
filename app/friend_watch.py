"""GD Quiet Watcher's only online part: friends' messages and /remind's reminders while GD Quiet is
closed. Loaded only while "Messages while GD Quiet is closed" is on (Settings > GD Quiet Watcher, off
until it's turned on; the Watcher's terms say what it does).

It asks GD Quiet's server for them with a key that can only read those, and says which ones were
shown. While it may, it keeps a line open to it (live_line.py), which says when there's something to ask for. Nothing about what's played is ever sent, and it never has the Discord sign-in.

They're shown in GD Quiet's small message window (popup.py), only while no level is being played: with
Geometry Dash closed, or in its menus. Windows itself (WinHTTP) does the asking, so the Watcher still
has none of Python's parts that go online.
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import threading
import time
from ctypes import wintypes
from typing import Any, Callable

import live_line
import popup

HOST = "gdquiet-api.plugtopower.com"   # (online_api.API_BASE's)
PLAYING_S, ELSE_S = 60.0, 300.0        # without a line, asked this often while Geometry Dash is open, and while it isn't
LINE_S = 1800.0                        # with one: it says when to ask, this is only to be sure
READ_S = 2.5                           # taken away sooner than this (a level was opened): shown again later
MAX_ANSWER = 64 * 1024


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def open_key(stored: str) -> str:
    """The key as GD Quiet saved it (encrypted for this Windows account); "" if it can't be read."""
    try:
        raw = base64.b64decode(stored)
        kept = ctypes.create_string_buffer(raw, len(raw))
        given, out = _Blob(len(raw), ctypes.cast(kept, ctypes.POINTER(ctypes.c_char))), _Blob()
        if not ctypes.WinDLL("crypt32").CryptUnprotectData(   # (its own copy: ctypes.windll's is shared, with whatever types others gave it)
                ctypes.byref(given), None, None, None, None, 1, ctypes.byref(out)):
            return ""
        try:
            return ctypes.string_at(out.data, out.size).decode("utf-8")
        finally:
            ctypes.WinDLL("kernel32").LocalFree(ctypes.cast(out.data, ctypes.c_void_p))
    except (ValueError, OSError):
        return ""


def ask(method: str, path: str, key: str, body: Any = None, version: str = "") -> tuple[int, Any]:
    """(the server's status, its answer) over HTTPS. OSError when it can't be reached."""
    if os.environ.get("GDQUIET_NO_ONLINE_API"):
        raise OSError("off (the tests)")
    h = ctypes.WinDLL("winhttp", use_last_error=True)
    handle, dword, text = ctypes.c_void_p, wintypes.DWORD, wintypes.LPCWSTR
    for name, takes, gives in (
        ("WinHttpOpen", (text, dword, text, text, dword), handle), ("WinHttpConnect", (handle, text, wintypes.WORD, dword), handle),
        ("WinHttpOpenRequest", (handle, text, text, text, text, handle, dword), handle), ("WinHttpSetTimeouts", (handle, *[ctypes.c_int] * 4), wintypes.BOOL),
        ("WinHttpSendRequest", (handle, text, dword, handle, dword, dword, handle), wintypes.BOOL), ("WinHttpReceiveResponse", (handle, handle), wintypes.BOOL),
        ("WinHttpQueryHeaders", (handle, dword, text, handle, handle, handle), wintypes.BOOL), ("WinHttpReadData", (handle, handle, dword, handle), wintypes.BOOL),
        ("WinHttpCloseHandle", (handle,), wintypes.BOOL)):
        getattr(h, name).argtypes, getattr(h, name).restype = takes, gives
    opened: list[Any] = []

    def did(result: Any) -> Any:
        if not result:
            raise OSError(ctypes.get_last_error(), "couldn't reach GD Quiet's server")
        return result

    def keep(result: Any) -> Any:
        opened.append(did(result))
        return result

    data = json.dumps(body).encode("utf-8") if body is not None else b""
    try:
        session = keep(h.WinHttpOpen(f"GDQuietWatcher/{version or '0'}", 4, None, None, 0))   # (4: Windows' own proxy settings)
        h.WinHttpSetTimeouts(session, 8000, 8000, 8000, 12000)
        request = keep(h.WinHttpOpenRequest(keep(h.WinHttpConnect(session, HOST, 443, 0)), method, path, None, None, None, 0x00800000))   # (HTTPS)
        headers = f"Authorization: Bearer {key}\r\n" + ("Content-Type: application/json\r\n" if data else "")
        did(h.WinHttpSendRequest(request, headers, 0xFFFFFFFF, data or None, len(data), len(data), None))
        did(h.WinHttpReceiveResponse(request, None))
        status, size = dword(0), dword(4)
        did(h.WinHttpQueryHeaders(request, 19 | 0x20000000, None, ctypes.byref(status), ctypes.byref(size), None))
        answer, chunk, got = b"", ctypes.create_string_buffer(8192), dword(0)
        while len(answer) < MAX_ANSWER:
            did(h.WinHttpReadData(request, chunk, len(chunk), ctypes.byref(got)))
            if not got.value:
                break
            answer += chunk.raw[:got.value]
    finally:
        for one in reversed(opened):
            h.WinHttpCloseHandle(one)
    try:
        return status.value, json.loads(answer.decode("utf-8"))
    except ValueError:
        return status.value, None


class FriendMessages:
    """Asks and shows, on a thread of its own. The Watcher says how things are with follow()."""

    def __init__(self, version: str = "", asked: Callable[..., tuple[int, Any]] = ask, note: Callable[[str], None] = lambda text: None,
                 line: Any = None) -> None:
        self.version, self.asked, self.note = version, asked, note
        self.stored = self.key = self.refused = ""   # (refused: the key the server doesn't know any more)
        self.playing = self.free = False
        self.game: Callable[[], int | None] = lambda: None   # Geometry Dash's process, to show them on its screen
        self.settings: Callable[[], dict[str, Any]] = dict   # GD Quiet's (where the player wants them)
        self.asked_at = -1e9
        self.failed = False           # (the last time it asked)
        self.line = line or live_line.Line(self._new, f"GDQuietWatcher/{version or '0'}")
        self.waiting: list[dict[str, Any]] = []
        self.up: dict[str, Any] | None = None
        self.had: list[str] = []      # shown already, and the ones the server doesn't know of yet
        self.untold: list[str] = []
        self.shown_at = 0.0
        self.window: Any = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def follow(self, stored: str, playing: bool, free: bool) -> None:
        """`stored`: the key as it's saved ("" for off, or not now). `playing`: Geometry Dash is open.
        `free`: no level is being played for sure."""
        if playing and not self.playing:
            self.asked_at = -1e9   # (it was just opened: reminders are for now)
        self.playing, self.free = playing, free
        if stored != self.stored:
            self.stored, self.key = stored, open_key(stored) if stored else ""
        if self.key and self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="GDQuiet-FriendMessages")
            self._thread.start()

    def _new(self) -> None:
        self.asked_at = -1e9   # (step() asks, a moment later)

    def close(self) -> None:
        self._stop.set()
        self.line.close()
        if self._thread is not None:
            self._thread.join(3.0)

    def _run(self) -> None:
        self.window = popup.PopupWindow()
        try:
            while not self._stop.wait(0.05 if self.up else 0.5):
                try:
                    self.step(time.monotonic())
                except Exception as exc:
                    self.note(f"messages: {exc.__class__.__name__}: {exc}")
                    self.asked_at = time.monotonic()
        finally:
            self.window.close()

    def step(self, now: float) -> None:
        key = self.key if self.key != self.refused else ""
        self.line.follow(key, lambda: key, now)
        if self.up is not None:
            self.window.pump()
            if self.key and self.free and self.window.rect is not None:
                return
            read = self.window.rect is None or now - self.shown_at >= READ_S
            self.window.close()
            one, self.up = self.up, None
            if not read:
                self.waiting.insert(0, one)
            else:
                self.had = [*self.had, str(one["id"])][-200:]
                self.untold.append(str(one["id"]))
                self._tell()
            return
        if not self.key or self.key == self.refused:
            self.waiting = []
            return
        if not self.playing:   # (a reminder is for in the game: the server still has it for next time)
            self.waiting = [i for i in self.waiting if i.get("kind") != "remind"]
        if self.waiting:
            if self.free:
                one = self.waiting.pop(0)
                text = " ".join((f"{one.get('name')}: " if one.get("kind") == "message" else "").split() + str(one.get("text") or "").split())[:popup.MAX_TEXT]
                spot = popup.find_spot(text, lambda: popup.window_of(self.game()) if self.playing else None, True, popup.where(self.settings()))
                if spot is not None and self.window.open(text, spot):
                    self.up, self.shown_at = one, now
                    if popup.with_sound(self.settings(), True):
                        popup.chime()
            return
        if now - self.asked_at >= (LINE_S if self.line.open and not self.failed else PLAYING_S if self.playing else ELSE_S):
            self.asked_at, self.failed = now, True
            self._tell()
            try:
                status, data = self.asked("GET", f"/v1/inbox?playing={int(self.playing)}", self.key, None, self.version)
            except OSError:
                return   # (no internet: at the next one)
            self.failed = status != 200
            if status == 401:
                self.refused = self.key
            elif status == 200 and isinstance(data, dict):
                self.waiting = [i for i in data.get("items") or [] if isinstance(i, dict) and i.get("id") and i.get("text") and str(i["id"]) not in self.had]

    def _tell(self) -> None:
        """Say which ones were shown. (Not heard: again before the next time it asks.)"""
        if not self.untold or not self.key:
            return
        try:
            status, _ = self.asked("POST", "/v1/inbox/done", self.key, {"ids": self.untold[-50:]}, self.version)
        except OSError:
            return
        if status == 200:
            self.untold = []
