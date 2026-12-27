"""Start GD Quiet with Windows (the "Start with Windows" option).

Adds GD Quiet to the current user's Run key, the same list Task Manager's
Startup tab shows, with --autostart so it opens minimized. Nothing needs admin
rights, and the uninstaller removes the entry. GD Quiet Watcher (app_background.py)
has an entry of its own there, only while it's turned on.
"""

from __future__ import annotations

import os
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Where Windows keeps whether each startup entry is switched on (Task Manager > Startup apps).
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
VALUE_NAME = "GD Quiet"
BACKGROUND_NAME = "GD Quiet Watcher"
AUTOSTART_FLAG = "--autostart"
# The tests point this at a key that doesn't exist (tests/_isolation.py), so they never add,
# change or remove the real entry: a test app starting with the setting off removed it.
TEST_KEY_ENV = "GDQUIET_TEST_RUN_KEY"


def _key(real: str) -> str:
    test = os.environ.get(TEST_KEY_ENV)
    if not test:
        return real
    return test + ("\\Approved" if real == APPROVED_KEY else "\\Run")


def command_for(exe: Path, name: str = VALUE_NAME) -> str:
    return f'"{exe}" {AUTOSTART_FLAG}' if name == VALUE_NAME else f'"{exe}"'


def current_command(name: str = VALUE_NAME) -> str | None:
    """The command Windows runs at sign-in for GD Quiet, or None if it isn't set."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _key(RUN_KEY)) as key:
            value, _kind = winreg.QueryValueEx(key, name)
            return str(value)
    except OSError:
        return None


def set_autostart(enabled: bool, exe: Path | None, name: str = VALUE_NAME) -> bool:
    """Add or remove the entry. Returns False if Windows refused."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _key(RUN_KEY), 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if exe is None:
                    return False
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command_for(exe, name))
            else:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def disabled_in_windows(name: str = VALUE_NAME) -> bool:
    """True when GD Quiet's entry is switched off in Windows' own list (Task Manager >
    Startup apps, or Settings > Apps > Startup): Windows then skips it at sign-in. That's
    the player's choice in Windows, so GD Quiet only says so; it never switches it back."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _key(APPROVED_KEY)) as key:
            value, _kind = winreg.QueryValueEx(key, name)
    except OSError:
        return False
    return isinstance(value, (bytes, bytearray)) and len(value) > 0 and bool(value[0] & 1)
