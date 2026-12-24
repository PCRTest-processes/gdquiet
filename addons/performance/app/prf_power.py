"""The Performance mode add-on: Windows' High performance power plan (or another one you pick)
while Geometry Dash is open, and the plan you had before once it closes.

Only the active power plan changes, the same switch as in Windows' Control Panel, and nothing
in Geometry Dash. The plan to go back to is written to a file before anything changes, so it's
put back at the next start even if GD Quiet or the PC crashed. A plan you pick yourself in the
meantime is left alone."""

from __future__ import annotations

import ctypes
import threading
import uuid
from ctypes import wintypes
from typing import Any

from addon_kit import cfg, data_file, load_json, save_json
from diagnostics import log

HIGH = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
BALANCED = "381b4222-f694-41f0-9685-ff5bb260df2e"
ACCESS_SCHEME = 16


def clean_guid(value: Any) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return ""


class Plans:
    """Windows' power plans (powrprof.dll). Nothing here needs admin rights."""

    def __init__(self) -> None:
        self.dll = ctypes.WinDLL("powrprof")
        self.dll.PowerGetActiveScheme.argtypes = [wintypes.HKEY, ctypes.POINTER(ctypes.c_void_p)]
        self.dll.PowerSetActiveScheme.argtypes = [wintypes.HKEY, ctypes.c_char_p]
        self.dll.PowerEnumerate.argtypes = [wintypes.HKEY, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                            ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
        self.dll.PowerReadFriendlyName.argtypes = [wintypes.HKEY, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p,
                                                   ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
        for name in ("PowerGetActiveScheme", "PowerSetActiveScheme", "PowerEnumerate", "PowerReadFriendlyName"):
            getattr(self.dll, name).restype = wintypes.DWORD
        self._free = ctypes.WinDLL("kernel32").LocalFree
        self._free.argtypes, self._free.restype = [ctypes.c_void_p], ctypes.c_void_p

    def active(self) -> str:
        found = ctypes.c_void_p()
        if self.dll.PowerGetActiveScheme(None, ctypes.byref(found)) != 0 or not found.value:
            return ""
        try:
            return str(uuid.UUID(bytes_le=ctypes.string_at(found.value, 16)))
        finally:
            self._free(found)

    def set(self, guid: str) -> bool:
        return self.dll.PowerSetActiveScheme(None, uuid.UUID(guid).bytes_le) == 0

    def _name(self, raw: bytes) -> str:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_string_buffer(1024)
        if self.dll.PowerReadFriendlyName(None, raw, None, None, buf, ctypes.byref(size)) != 0:
            return ""
        return buf.raw[:size.value].decode("utf-16-le", "replace").rstrip("\0")

    def list(self) -> list[dict[str, str]]:
        out = []
        for index in range(64):
            buf, size = ctypes.create_string_buffer(16), wintypes.DWORD(16)
            if self.dll.PowerEnumerate(None, None, None, ACCESS_SCHEME, index, buf, ctypes.byref(size)) != 0:
                break
            guid = str(uuid.UUID(bytes_le=buf.raw))
            out.append({"id": guid, "name": self._name(buf.raw) or guid})
        return out


class _PowerStatus(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]


def on_battery() -> bool:
    """Running on battery right now (not known, like on most desktops, counts as plugged in)."""
    status = _PowerStatus()
    return bool(ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))) and status.ACLineStatus == 0


class Performance:
    PAGE_METHODS = ("state",)

    def __init__(self, app: Any, plans: Any = None) -> None:
        self.app = app
        self.plans = plans or Plans()
        self.path = data_file(app, "performance")
        self.message = ""
        self._left_alone = False     # you changed the plan yourself while playing: not again until the game closes
        self._closed = False
        self._lock = threading.Lock()

    def _changed(self) -> dict[str, str] | None:
        """{"before", "set"} while GD Quiet's plan is in use (kept in the file), else None."""
        raw = load_json(self.path, {})
        before, now = clean_guid(raw.get("before")), clean_guid(raw.get("set"))
        return {"before": before, "set": now} if before and now else None

    def _game_open(self) -> bool | None:
        """None: Windows couldn't say just now."""
        import memory_reader

        target = str(cfg(self.app, "target_process")["target_process"] or "geometrydash.exe").lower()
        try:
            return memory_reader.find_game_pid(target, strict=True) is not None
        except Exception:
            return None

    def _start(self, target: str) -> None:
        before = self.plans.active()
        if not before or before == target:
            return
        if target not in {p["id"] for p in self.plans.list()}:
            self.message = "That power plan isn't on this PC. Pick another one."
            return
        # The way back first: without it, a crash would leave the plan changed for good.
        save_json(self.path, {"before": before, "set": target})
        if self._changed() != {"before": before, "set": target}:
            self.message = "Couldn't save which power plan to go back to, so it wasn't changed."
            return
        if self.plans.set(target):
            self.message = ""
            log().info("Performance mode: power plan %s (was %s)", target, before)
        else:
            self.path.unlink(missing_ok=True)
            self.message = "Windows didn't let GD Quiet change the power plan."

    def _restore(self) -> None:
        kept = self._changed()
        if kept is None:
            return
        if self.plans.active() == kept["set"] and not (self.plans.set(kept["before"]) or self.plans.set(BALANCED)):
            self.message = "Couldn't put your power plan back. GD Quiet keeps trying."
            return   # (the file stays: tried again)
        self.path.unlink(missing_ok=True)
        self.message = ""
        log().info("Performance mode: over (the plan before was %s)", kept["before"])

    def tick(self) -> None:
        with self._lock:
            if self._closed:
                return
            c = cfg(self.app, "prf_on", "prf_plan", "prf_plugged")
            kept = self._changed()
            if not c["prf_on"] and kept is None:
                return
            playing = self._game_open()
            if playing is None:
                return
            if not playing:
                self._left_alone = False
            target = clean_guid(c["prf_plan"]) or HIGH
            want = bool(c["prf_on"]) and playing and not (c["prf_plugged"] and on_battery())
            if kept is not None and (not want or kept["set"] != target):
                self._restore()
            elif kept is not None:
                if self.plans.active() not in ("", kept["set"]):
                    self._left_alone = True
                    self.path.unlink(missing_ok=True)
            elif want and not self._left_alone:
                self._start(target)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._restore()

    def state(self) -> dict[str, Any]:
        plans = self.plans.list()
        active = self.plans.active()
        return {"plans": plans, "active": next((p["name"] for p in plans if p["id"] == active), ""),
                "chosen": clean_guid(cfg(self.app, "prf_plan")["prf_plan"]) or HIGH,
                "on_now": self._changed() is not None, "left_alone": self._left_alone, "message": self.message}


DEFAULTS: dict[str, Any] = {"prf_on": False, "prf_plan": HIGH, "prf_plugged": True}
PROFILE_KEYS = ("prf_on",)
THIS_PC_KEYS = ("prf_plan",)


def make(app: Any) -> Performance:
    return Performance(app)
