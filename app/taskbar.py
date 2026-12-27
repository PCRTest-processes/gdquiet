"""GD Quiet's name on the Windows taskbar.

Windows names a taskbar button, and a pin made from it, after the program's file ("GDQuietApp") unless
the window says it itself. So GD Quiet's window does: its name, its icon, and what a pin of it opens: the
launcher, so a pinned GD Quiet updates first too. (Windows' documented way: the window's properties
System.AppUserModel.*, with the ID last, since that's when the taskbar reads the others.)

A pin keeps the name it was made with: one from before 8.8.1 has to be unpinned and pinned again."""

from __future__ import annotations

import ctypes
from pathlib import Path
from typing import Any

from diagnostics import log

APP_ID = "gdquiet.desktop.app"   # Windows' ID for GD Quiet (gdquiet.py gives the whole program the same one)
NAME = "GD Quiet"
COMMAND, ICON, SHOWN_NAME, ID = 2, 3, 4, 5   # which System.AppUserModel property each one is
_KIND = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"
_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"   # IPropertyStore
_NOTHING, _TEXT = 0, 31                             # VT_EMPTY, VT_LPWSTR


class Properties:
    """A window's own properties, the ones above."""

    def __init__(self, hwnd: int) -> None:
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

        class Key(ctypes.Structure):
            _fields_ = [("kind", GUID), ("which", ctypes.c_ulong)]

        class Value(ctypes.Structure):   # (a PROPVARIANT: only ever nothing or a text here)
            _fields_ = [("type", ctypes.c_ushort), ("unused", ctypes.c_ushort * 3), ("text", ctypes.c_wchar_p), ("more", ctypes.c_void_p)]

        class Store(IUnknown):
            _iid_ = GUID(_STORE)
            _methods_ = [
                COMMETHOD([], HRESULT, "GetCount", (["in"], ctypes.c_void_p, "count")),
                COMMETHOD([], HRESULT, "GetAt", (["in"], ctypes.c_ulong, "n"), (["in"], ctypes.c_void_p, "key")),
                COMMETHOD([], HRESULT, "GetValue", (["in"], ctypes.POINTER(Key), "key"), (["in"], ctypes.POINTER(Value), "value")),
                COMMETHOD([], HRESULT, "SetValue", (["in"], ctypes.POINTER(Key), "key"), (["in"], ctypes.POINTER(Value), "value")),
                COMMETHOD([], HRESULT, "Commit"),
            ]

        self._key = lambda which: ctypes.byref(Key(GUID(_KIND), which))
        self._value = Value
        self._store: Any = ctypes.POINTER(Store)()
        get = ctypes.windll.shell32.SHGetPropertyStoreForWindow
        get.argtypes, get.restype = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p], ctypes.HRESULT
        get(hwnd, ctypes.byref(GUID(_STORE)), ctypes.byref(self._store))

    def set(self, which: int, text: str | None) -> None:
        value = self._value(_NOTHING) if text is None else self._value(_TEXT, text=text)
        self._store.SetValue(self._key(which), ctypes.byref(value))

    def get(self, which: int) -> str | None:
        value = self._value()
        self._store.GetValue(self._key(which), ctypes.byref(value))
        text = value.text if value.type == _TEXT else None
        ctypes.windll.ole32.PropVariantClear(ctypes.byref(value))
        return text


def name_window(hwnd: int, program: Path | None) -> bool:
    """Call this window "GD Quiet" on the taskbar, with a pin of it opening `program` (none: when GD Quiet
    runs from its source, the window keeps Windows' own idea of it). Before the window is shown."""
    if not hwnd or program is None:
        return False
    try:
        window = Properties(hwnd)
        window.set(COMMAND, f'"{program}"')
        window.set(SHOWN_NAME, NAME)
        window.set(ICON, f"{program},0")
        window.set(ID, APP_ID)
        return True
    except Exception as exc:   # (only a name: GD Quiet opens either way)
        log().info("Couldn't give the taskbar GD Quiet's name: %s", exc)
        return False


def forget_window(hwnd: int) -> None:
    """The window is closing: Windows wants the properties taken off first."""
    if not hwnd:
        return
    try:
        window = Properties(hwnd)
        for which in (ID, COMMAND, SHOWN_NAME, ICON):
            window.set(which, None)
    except Exception as exc:
        log().debug("Couldn't take the taskbar's name off the window: %s", exc)
