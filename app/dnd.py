"""Windows' Do not disturb, while GD Quiet mutes (Settings > Windows notifications >
"Do not disturb while muted"): every app's notifications wait in the notification
center until you're unmuted.

Windows has no public way to do this. It uses the same two undocumented pieces Windows'
own switch uses: the QuietHoursSettings object (to switch it) and the
WNF_SHEL_QUIETHOURS_ACTIVE_PROFILE_CHANGED state (to read it). If a Windows update
removes either, `available()` is False and nothing is changed.

Only Do not disturb that GD Quiet turned on is turned off again: if you had it on
already, or changed it yourself while muted, it's left as you set it. A marker file
says GD Quiet turned it on, so a crash can't leave it on: the next start turns it off.

All COM calls run on this module's own thread (`DndSwitch`), never the % watcher's."""

from __future__ import annotations

import ctypes
import json
import os
import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable

from diagnostics import log

PROFILE_OFF = "Microsoft.QuietHoursProfile.Unrestricted"
PROFILE_ON = "Microsoft.QuietHoursProfile.PriorityOnly"   # what Windows 11's own switch sets
_CLSID = "{f53321fa-34f8-4b7f-b9a3-361877cb94cf}"
_IID = "{6bff4732-81ec-4ffb-ae67-b6c1bc29631f}"
_WNF_QUIET_HOURS = 0x0D83063EA3BF1C75


def wnf_profile() -> int | None:
    """Windows' current quiet hours state: 0 off, 1 priority only, 2 alarms only (None:
    couldn't be read)."""
    try:
        ntdll = ctypes.WinDLL("ntdll")
        name = ctypes.c_uint64(_WNF_QUIET_HOURS)
        stamp = ctypes.c_ulong(0)
        value = ctypes.c_uint32(0)
        size = ctypes.c_ulong(4)
        status = ntdll.NtQueryWnfStateData(ctypes.byref(name), None, None, ctypes.byref(stamp),
                                           ctypes.byref(value), ctypes.byref(size))
        if status & 0x80000000 or size.value != 4:
            return None
        return int(value.value)
    except Exception:
        return None


class QuietHours:
    """The QuietHoursSettings object. Create and use it on one thread (COM)."""

    def __init__(self) -> None:
        if os.environ.get("GDQUIET_NO_DND"):
            raise RuntimeError("switched off (GDQUIET_NO_DND)")
        import comtypes
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

        class IQuietHoursSettings(IUnknown):
            _iid_ = GUID(_IID)
            # Only the first two methods are used, and they come first.
            _methods_ = [
                COMMETHOD([], HRESULT, "get_UserSelectedProfile", (["out"], ctypes.POINTER(ctypes.c_void_p), "id")),
                COMMETHOD([], HRESULT, "put_UserSelectedProfile", (["in"], ctypes.c_wchar_p, "id")),
            ]

        comtypes.CoInitialize()
        self._settings = comtypes.CoCreateInstance(GUID(_CLSID), IQuietHoursSettings, comtypes.CLSCTX_ALL)

    def get(self) -> str:
        ptr = self._settings.get_UserSelectedProfile()
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            ctypes.windll.ole32.CoTaskMemFree(ctypes.c_void_p(ptr))

    def set(self, profile: str) -> None:
        self._settings.put_UserSelectedProfile(profile)


class DndSwitch:
    """Turns Do not disturb on while muted and off after, on its own thread.

    `want(True/False)` is cheap and never waits (called from the mute path). `marker` is
    where it notes that GD Quiet turned it on."""

    def __init__(self, marker: Path, make: Callable[[], Any] = QuietHours) -> None:
        self._marker = marker
        self._make = make
        self._q: queue.Queue[bool | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._ours = False            # GD Quiet turned it on (and hasn't turned it off yet)
        self.available: bool | None = None   # None: not tried yet
        self.last_error = ""

    # ---- called from anywhere ----

    def want(self, on: bool) -> None:
        self._start()
        self._q.put(bool(on))

    def recover(self) -> None:
        """At start: turn off a Do not disturb a GD Quiet that crashed left on."""
        if self._marker.is_file():
            self._start()
            self._q.put(False)

    def stop(self, wait_s: float = 2.0) -> None:
        """Closing: turn off what GD Quiet turned on, then end the thread."""
        thread = self._thread
        if thread is None:
            return
        self._q.put(False)
        self._q.put(None)
        thread.join(wait_s)

    @property
    def is_ours(self) -> bool:
        with self._lock:
            return self._ours

    # ---- its thread ----

    def _start(self) -> None:
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="dnd", daemon=True)
                self._thread.start()

    def _run(self) -> None:
        qh = None
        try:
            qh = self._make()
            self.available = True
        except Exception as exc:
            self.available = False
            self.last_error = str(exc)
            log().info("Do not disturb can't be switched on this Windows: %s", exc)
        while True:
            item = self._q.get()
            if item is None:
                return
            # Only the latest wish counts (a quick mute and unmute is one change).
            while True:
                try:
                    nxt = self._q.get_nowait()
                except queue.Empty:
                    break
                if nxt is None:
                    self._apply(qh, item)
                    return
                item = nxt
            self._apply(qh, item)

    def _apply(self, qh: Any, on: bool) -> None:
        if qh is None:
            return
        try:
            now = qh.get()
            if on:
                if now and now != PROFILE_OFF:
                    return   # already on (yours, or ours from before): leave it
                qh.set(PROFILE_ON)
                with self._lock:
                    self._ours = True
                self._write_marker()
            else:
                ours = self.is_ours or self._marker.is_file()
                if ours and now == PROFILE_ON:
                    qh.set(PROFILE_OFF)
                # (Changed by you while muted: it stays as you set it.)
                with self._lock:
                    self._ours = False
                self._clear_marker()
        except Exception as exc:
            self.last_error = str(exc)
            log().warning("Couldn't switch Do not disturb: %s", exc)

    def _write_marker(self) -> None:
        try:
            self._marker.write_text(json.dumps({"on_at": time.time()}), encoding="utf-8")
        except OSError:
            pass

    def _clear_marker(self) -> None:
        try:
            self._marker.unlink(missing_ok=True)
        except OSError:
            pass
