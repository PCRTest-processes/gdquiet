"""Only one GD Quiet at a time.

Two copies (for example one started with Windows and one opened from the Start
menu) would both mute and unmute apps, overwrite each other's settings, and the
second one's crash recovery would unmute apps the first one had muted. So a
second launch shows the copy that's already running and exits.
"""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from typing import Any

# (GDQUIET_TEST_NAMES: a whole copy run by a test, next to a real GD Quiet.)
MUTEX_NAME = "Local\\GDQuiet.SingleInstance" + os.environ.get("GDQUIET_TEST_NAMES", "")
# There from the moment GD Quiet starts closing until it has: opened again meanwhile, the launcher
# waits for that with its loading window up, instead of taking this copy for one that's open.
CLOSING_EVENT = "Local\\GDQuiet.Closing" + os.environ.get("GDQUIET_TEST_NAMES", "")
WINDOW_TITLE = "GD Quiet"
ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0x0
WAIT_ABANDONED = 0x80
# An update relaunches GD Quiet right after the old copy exits; give it a moment.
WAIT_FOR_CLOSING_MS = 3000
# Opened twice in a row (a double-click on its pin), the second copy waits this long at most for
# the first to finish loading.
WAIT_FOR_LOADING_S = 60.0

_held: Any = None  # the mutex handle, kept open for the life of the process
_closing: Any = None   # (and this one, once it's closing)


def say_closing() -> None:
    """GD Quiet is closing from now on (launcher.app_is_closing). Never raises."""
    global _closing
    if _closing is not None:
        return
    try:
        k32 = ctypes.WinDLL("kernel32")
        k32.CreateEventW.restype = wintypes.HANDLE
        k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        _closing = k32.CreateEventW(None, True, True, CLOSING_EVENT) or None
    except Exception:
        pass


def claim(kernel32: Any = None) -> bool:
    """True if this is the only GD Quiet (or we can't tell); False if another runs."""
    global _held
    k32 = kernel32 or ctypes.windll.kernel32
    try:
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    except Exception:
        pass
    handle = k32.CreateMutexW(None, True, MUTEX_NAME)
    if not handle:
        return True  # couldn't create it: don't block starting up
    if k32.GetLastError() != ERROR_ALREADY_EXISTS:
        _held = handle
        return True
    if k32.WaitForSingleObject(handle, WAIT_FOR_CLOSING_MS) in (WAIT_OBJECT_0, WAIT_ABANDONED):
        _held = handle  # the other copy was closing
        return True
    try:
        k32.CloseHandle(handle)
    except Exception:
        pass
    return False


def is_running() -> bool:
    """Is there a GD Quiet (its mutex)?"""
    try:
        k32 = ctypes.WinDLL("kernel32")
        k32.OpenMutexW.restype = ctypes.c_void_p
        handle = k32.OpenMutexW(0x00100000, False, MUTEX_NAME)   # SYNCHRONIZE
        if handle:
            k32.CloseHandle(ctypes.c_void_p(handle))
        return bool(handle)
    except Exception:
        return False


def show_running_copy(user32: Any = None) -> None:
    """Bring the running GD Quiet's window in front of the others (also from the tray)."""
    u32 = user32 or ctypes.windll.user32
    # Titled "GD Quiet (starting)" until its page has loaded (web_ui.attach_window): shown before
    # that, you'd see it load. So one that's still opening is waited for.
    end = time.monotonic() + WAIT_FOR_LOADING_S
    while not u32.FindWindowW(None, WINDOW_TITLE) and time.monotonic() < end and is_running():
        time.sleep(0.05)
    hwnd = u32.FindWindowW(None, WINDOW_TITLE) or u32.FindWindowW(None, WINDOW_TITLE + " (starting)")
    if hwnd:
        u32.ShowWindow(hwnd, 5)   # SW_SHOW (it may be hidden in the tray)
        if u32.IsIconic(hwnd):
            u32.ShowWindow(hwnd, 9)   # SW_RESTORE (only if it's minimized: a maximized window would shrink)
        # Windows often won't let this copy choose the active window, and only flashes GD Quiet's
        # taskbar button. So put it above the others first, and let go of it again (unless "Always
        # on top" is on), without moving or resizing it.
        always_on_top = u32.GetWindowLongW(hwnd, -20) & 0x8   # GWL_EXSTYLE, WS_EX_TOPMOST
        for after in (-1,) if always_on_top else (-1, -2):    # HWND_TOPMOST, HWND_NOTOPMOST
            u32.SetWindowPos(hwnd, ctypes.c_void_p(after), 0, 0, 0, 0, 0x13)
        u32.SetForegroundWindow(hwnd)
        return
    u32.MessageBoxW(
        None, "GD Quiet is already running. Look for its icon in the system tray.", WINDOW_TITLE, 0x40
    )
