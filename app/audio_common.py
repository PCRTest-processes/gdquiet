"""What GD Quiet's audio code shares: Windows' window and COM basics, the apps never
listed for muting, friendly app names, and a faster audio session lookup."""

from __future__ import annotations

import comtypes
import ctypes
from contextlib import contextmanager
from ctypes import wintypes
from typing import Any
from pycaw.pycaw import AudioUtilities


EXCLUDED_PROCESSES = {
    "geometrydash.exe",
    "gdquiet.exe",
    "shellexperiencehost.exe",
    "searchhost.exe",
    "startmenuexperiencehost.exe",
    "textinputhost.exe",
    "lockapp.exe",
    "systemsettings.exe",
}
FRIENDLY_APP_NAMES = {
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Mozilla Firefox",
    "opera.exe": "Opera",
    "brave.exe": "Brave Browser",
    "discord.exe": "Discord",
    "discordptb.exe": "Discord PTB",
    "discordcanary.exe": "Discord Canary",
    "spotify.exe": "Spotify",
    "vlc.exe": "VLC Media Player",
    "obs64.exe": "OBS Studio",
    "steamwebhelper.exe": "Steam",
    "taskmgr.exe": "Task Manager",
    "code.exe": "VS Code",
    "applemusic.exe": "Apple Music",
}
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
DWMWA_CLOAKED = 14
user32 = ctypes.windll.user32
try:
    dwmapi = ctypes.windll.dwmapi
except OSError:
    dwmapi = None
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)


def _fast_session_manager() -> Any:
    """The default output's IAudioSessionManager2, straight from the device.

    pycaw's AudioUtilities.GetAudioSessionManager first wraps the speakers in an
    AudioDevice, which reads every property the device has: about 25 ms each
    time. Every GetAllSessions() paid that (the mixer meters 9 times a second,
    the re-mute every 0.4 s), so it's done directly here instead.
    """
    from pycaw.pycaw import IAudioSessionManager2, IMMDeviceEnumerator
    from pycaw.constants import CLSID_MMDeviceEnumerator

    enumerator = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)
    device = enumerator.GetDefaultAudioEndpoint(0, 1)  # pyright: ignore[reportAttributeAccessIssue]  (eRender, eMultimedia, as pycaw)
    if device is None:
        return None
    return device.Activate(IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(IAudioSessionManager2)


# GetAllSessions() (used all through GD Quiet) gets its session manager this way now.
AudioUtilities.GetAudioSessionManager = staticmethod(_fast_session_manager)


@contextmanager
def com_scope():
    initialized = False
    try:
        comtypes.CoInitialize()
        initialized = True
    except OSError:
        pass
    try:
        yield
    finally:
        if initialized:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass
