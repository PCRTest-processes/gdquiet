"""Imported first by every test file: keeps the tests away from the real app and game.

- APPDATA points at a temporary folder, so config.json, session.bin (the Discord
  sign-in), performance.json and the log are never the player's real ones.
- No log file is written.
- GDQUIET_NO_GAME_ACCESS stops background readers (the Processing tab's FPS
  monitor, the difficulty faces) from opening a Geometry Dash that's running.
- GDQUIET_NO_DOWNLOADS: a language picked in a test is never downloaded from GitHub
  (languages.py; tests hand it a fake download instead).
- GDQUIET_REMOTE_HOST: the phone remote (remote.py) listens on this PC only, so Windows
  Firewall never asks about Python during the tests.
- GDQUIET_NO_ONLINE_API keeps update checks off GD Quiet's Cloudflare helper
  (tests that mock GitHub see only GitHub; online_api tests turn it back on).
- GDQUIET_TEST_RUN_KEY: Start with Windows looks in a registry key that doesn't exist,
  so no test adds, changes or removes the real startup entry.
- GDQUIET_TEST_NAMES: what GD Quiet's copies and its launcher find each other by (single_instance.py)
  has this run's own names. A test closing its app was heard by another run's launcher test, and a
  real launcher opened meanwhile would have waited for it.
- The temporary folder is this run's own too, and goes again at the end: two runs at once
  met on the same files there, and what the tests leave would pile up on the PC. What an
  earlier run couldn't remove (a file still open as it ended) goes at the start of the next.
"""

import atexit
import os
import shutil
import stat
import tempfile
import time
from typing import Any

PREFIX = "gdquiet-tests-"
OVER_S = 6 * 3600.0   # a test folder this old: the run that made it ended long ago


def _clean_up(folder: str) -> None:
    def unlock(remove: Any, path: str, _exc: BaseException) -> None:
        try:
            os.chmod(path, stat.S_IWRITE)   # (read-only: a git repo's files)
            remove(path)
        except OSError:
            pass   # still open: it stays

    shutil.rmtree(folder, onexc=unlock)


def _clean_up_old(temp: str) -> None:
    try:
        old = [e.path for e in os.scandir(temp) if e.name.startswith(PREFIX) and e.is_dir(follow_symlinks=False)
               and time.time() - e.stat().st_mtime > OVER_S]
    except OSError:
        return   # (another run is removing them)
    for folder in old:
        _clean_up(folder)


if not os.environ.get("GDQUIET_TEST_APPDATA"):
    _clean_up_old(tempfile.gettempdir())
    _folder = os.environ["GDQUIET_TEST_APPDATA"] = tempfile.mkdtemp(prefix=PREFIX)
    atexit.register(_clean_up, _folder)
    tempfile.tempdir = os.environ["TEMP"] = os.environ["TMP"] = os.path.join(_folder, "Temp")
    os.mkdir(tempfile.tempdir)
os.environ["APPDATA"] = os.environ["GDQUIET_TEST_APPDATA"]
# The launcher keeps its files (the app, "helper-down.txt") in LOCALAPPDATA.
os.environ["LOCALAPPDATA"] = os.path.join(os.environ["GDQUIET_TEST_APPDATA"], "Local")
os.environ["GDQUIET_NO_LOG_FILE"] = "1"
os.environ["GDQUIET_NO_GAME_ACCESS"] = "1"
os.environ["GDQUIET_NO_ONLINE_API"] = "1"
os.environ["GDQUIET_NO_DOWNLOADS"] = "1"   # (languages.py)
os.environ["GDQUIET_REMOTE_HOST"] = "127.0.0.1"   # the phone remote on this PC only: no Windows Firewall question
os.environ["GDQUIET_ASSUME_OBS_RUNNING"] = "1"   # clip tests use a fake OBS (see obs_clips.obs_running)
os.environ["GDQUIET_NO_DND"] = "1"   # never Windows' real Do not disturb (dnd.QuietHours)
os.environ["GDQUIET_NO_SOUNDS"] = "1"   # no chimes from the tests (window_audio.play_chime)
os.environ["GDQUIET_NO_POPUPS"] = "1"   # no message windows over what you're doing (app_popup.py)
# Start with Windows: a key that doesn't exist, never the real startup entry (autostart.py). A test
# app starting "installed" with the setting off used to remove the real one on this PC.
os.environ["GDQUIET_TEST_RUN_KEY"] = r"Software\GDQuiet-tests-none"
os.environ.setdefault("GDQUIET_TEST_NAMES", f"-tests-{os.getpid()}")
