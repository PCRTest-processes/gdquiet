"""Tells the launcher's loading window how far GD Quiet has got opening.

The launcher (launcher.py) shows one small window from the moment GD Quiet is opened until
GD Quiet's own window is up. It makes a small piece of shared memory, names it in
GDQUIET_OPENING, and GD Quiet writes into it what it's doing: `report("tabs", 3, 12, "Goals")`.
With no launcher waiting for it (started with Windows, or from the source) nothing happens.

A launcher from before 8.8.0 shows no loading (and it's still that one that installs the update
to a version that can): the newer launcher that came with this version is then asked for just
its loading window (`ask_for_window`), so the new window is there from the first start.

`preload_changed` keeps the bar going at an even pace when Settings > Preloading is changed.
"""

from __future__ import annotations

import ctypes
import json
import mmap
import os
import struct
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

# (launcher.py has the same: it imports nothing from the app.)
ENV = "GDQUIET_OPENING"
LAUNCHER_VERSION_ENV = "GDQUIET_LAUNCHER_VERSION"   # set by launchers that show the loading themselves
SIZE = 2048
MAGIC = b"GDQ1"
HEAD = struct.Struct("<4sII")   # the marker, a number (odd while it's being written), the length
FIRST_LAUNCHER_WITH_A_WINDOW = 11
WINDOW_WAIT_S = 15.0            # how long the new loading window gets to show up
OLD_WINDOW_S = 1.0

# How long each step took the last times on this PC (seconds): the launcher writes it as GD Quiet
# is open (launcher.save_opening_times) and gives each step that much of the bar.
TIMES_FILE = "opening_times.json"
CHOICE_TIMES_FILE = "opening_times_preload.json"   # the tabs' and add-ons' ones for each choice of Settings > Preloading
USUAL_WINDOW_S = 2.0                               # (launcher.OPENING_STEPS)

_lock = threading.Lock()
_mem: mmap.mmap | None = None
_number = 0


def _open(name: str) -> None:
    global _mem
    try:
        _mem = mmap.mmap(-1, SIZE, tagname=name) if name else None
    except (OSError, ValueError):
        _mem = None


_open(os.environ.get(ENV, ""))


def report(step: str, done: int = 0, total: int = 0, label: str = "", behind: bool = False) -> None:
    """What GD Quiet is doing: one of launcher.OPENING_STEPS, how many of how many are done,
    and what it's on now. `behind`: its window opens behind the others on purpose, so the
    launcher leaves it there. Any thread, any time; never raises."""
    global _number
    with _lock:
        if _mem is None:
            return
        try:
            news = {"step": step, "done": int(done), "total": int(total), "label": str(label)[:120]}
            raw = json.dumps({**news, "behind": True} if behind else news).encode("utf-8")
            _mem[0:HEAD.size] = HEAD.pack(MAGIC, _number + 1, 0)   # (odd: don't read it now)
            _mem[HEAD.size:HEAD.size + len(raw)] = raw
            _number += 2
            _mem[0:HEAD.size] = HEAD.pack(MAGIC, _number, len(raw))
        except Exception:
            pass


# ---- How fast the bar goes ----

def _times(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _tabs_and_addons(times: Any) -> dict[str, float]:
    found = {}
    for step in ("tabs", "addons"):
        value = times.get(step) if isinstance(times, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 600:
            found[step] = float(value)
    return found


def guess(choice: str, window_s: float, addons: int) -> dict[str, float]:
    """How long the tabs and the add-ons take with a choice that hasn't been used here yet, going by
    how long this PC takes to get GD Quiet's window up. (Measured; the launcher learns the real times.)"""
    if choice == "full":
        return {"tabs": 1.2 + 0.7 * window_s, "addons": 0.15 + (0.03 + 0.02 * window_s) * addons}
    return {"tabs": 0.1 if choice == "off" else 0.12 * window_s, "addons": 0.45 * window_s if choice == "all" else 0.1}


def preload_changed(before: str, now: str, addons: int = 0, folder: Path | None = None) -> None:
    """Settings > Preloading went from one choice to another, so the tabs and the add-ons will take
    another time: the times the new one took before go in the launcher's file (a guess, the first time),
    and the bar fits the next opening too. Done here and not by the launcher itself, which only changes
    with a new Setup. `folder`: where the launcher keeps that file. Never raises."""
    if folder is None:
        if not getattr(sys, "frozen", False):
            return   # (from the source: no launcher reads it)
        folder = Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")) / "GDQuiet"
    if now == before:
        return
    times, each = _times(folder / TIMES_FILE), _times(folder / CHOICE_TIMES_FILE)
    if took := _tabs_and_addons(times):
        each[before] = took
    window = times.get("window")
    if not isinstance(window, (int, float)) or isinstance(window, bool) or not 0 < window <= 60:
        window = USUAL_WINDOW_S
    new = {**guess(now, window, addons), **_tabs_and_addons(each.get(now))}
    for name, data in ((CHOICE_TIMES_FILE, each), (TIMES_FILE, {**times, **{step: round(s, 2) for step, s in new.items()}})):
        part = folder / (name + ".part")
        try:
            part.write_text(json.dumps(data), encoding="utf-8")
            os.replace(part, folder / name)
        except OSError:
            pass   # (the bar is a little uneven the next time)


def opens_quietly() -> bool:
    """Started with Windows: no window pops up while it opens. (With "Start minimized" on it does,
    when you open GD Quiet yourself: it's how you see that it's opening.)"""
    return "--autostart" in sys.argv


def ask_for_window() -> bool:
    """Opened by a launcher that can't show the loading: have the one this version brought show
    its loading window. True if it was asked. Never raises."""
    if _mem is not None or not getattr(sys, "frozen", False) or os.environ.get(LAUNCHER_VERSION_ENV) or opens_quietly():
        return False
    folder = Path(sys.executable).resolve().parent / "launcher"
    exe = folder / "GDQuiet.exe"
    try:
        if int((folder / "version.txt").read_text(encoding="utf-8").strip()) < FIRST_LAUNCHER_WITH_A_WINDOW or not exe.is_file():
            return False
        name = f"Local\\GDQuiet.Opening.{os.getpid()}"
        _open(name)
        if _mem is None:
            return False
        env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
        subprocess.Popen([str(exe), "--opening", name, str(os.getpid())], cwd=str(folder), env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    except (OSError, ValueError):
        return False
    threading.Thread(target=_swap_windows, daemon=True, name="GDQuiet-LoadingWindow").start()
    return True


def _swap_windows() -> None:
    """Once the new loading window is on screen, the old launcher's goes: never two of them."""
    end = time.monotonic() + WINDOW_WAIT_S
    while time.monotonic() < end:
        mem = _mem
        if mem is None:
            return
        if mem[SIZE - 1]:
            _close_old_window()
            return
        time.sleep(0.05)


def _close_old_window(seconds: float = OLD_WINDOW_S) -> None:
    """The older launcher keeps its window up until this GD Quiet has one called "GD Quiet":
    it's shown one for a second, a single dot far off the screen."""
    try:
        user32 = ctypes.WinDLL("user32")
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                           ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        # Not on the taskbar, never active by itself; a visible popup.
        hwnd = user32.CreateWindowExW(0x08000080, "STATIC", "GD Quiet", 0x90000000, -32000, -32000, 1, 1, None, None, None, None)
        if not hwnd:
            return
        message, end = wintypes.MSG(), time.monotonic() + seconds
        while time.monotonic() < end:
            while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                user32.DispatchMessageW(ctypes.byref(message))
            time.sleep(0.02)
        user32.DestroyWindow(hwnd)
    except Exception:
        pass
