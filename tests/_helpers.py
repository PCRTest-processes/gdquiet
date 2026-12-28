"""Small helpers shared by the tests: a whole GD Quiet to test (make_app), fake audio
devices, and type-checker helpers."""

from __future__ import annotations

from typing import Any, TypeVar, cast
from unittest.mock import patch

import _isolation  # noqa: F401  (before anything from the app: temp APPDATA, no game access)

import config

T = TypeVar("T")

# The settings tests start from: one overall % on every level, as settings saved
# before 7.6.0 have it (the tests were written for that). Tests of each level's
# own % turn it off.
BASE_CONFIG = {**config.DEFAULT_CONFIG, "level_overall_mute": True}


def make_app(cfg: dict | None = None):
    """A whole GD Quiet (web_ui.GDQuietWebApp) with no screen, audio list, settings file
    or sign-in: (web_ui, app, done). Call done() when finished with it."""
    import web_ui

    stack = [
        patch.object(web_ui, "load_config", return_value=cfg or dict(BASE_CONFIG)),
        patch.object(web_ui, "save_config"),
        patch.object(web_ui, "list_mute_targets", return_value=[]),
        patch.object(web_ui, "list_open_window_processes", return_value=[]),
        patch.object(web_ui, "ScreenPercentWatcher"),
        patch.object(web_ui.DiscordAuth, "load"),
    ]
    for p in stack:
        p.start()
    app = web_ui.GDQuietWebApp()

    def done() -> None:
        app._cleanup_sync()
        for p in stack:
            p.stop()

    return web_ui, app, done


def stop_worker(app) -> None:
    """Stop the app's audio worker, so a test can set the game's state without it acting on it."""
    with app._apply_cond:
        app._apply_stop = True
        app._apply_cond.notify_all()
    app._apply_thread.join(2.0)


def own_sign_in_port(test: Any) -> None:
    """Discord sign-ins in this test get their reply on a free port. On the real one
    (auth.CALLBACK_PORT) two test files at once got each other's replies, and so could a
    GD Quiet signing in on the same PC."""
    import socket

    import auth

    with socket.socket() as free:
        free.bind((auth.CALLBACK_HOST, 0))
        port = free.getsockname()[1]
    for name, value in (("CALLBACK_PORT", port), ("CALLBACK_URL", f"http://{auth.CALLBACK_HOST}:{port}{auth.CALLBACK_PATH}")):
        p = patch.object(auth, name, value)
        p.start()
        test.addCleanup(p.stop)


class Device:
    """A fake output device's volume control (mute only)."""

    def __init__(self, muted: int = 0) -> None:
        self.muted = muted
        self.EndpointVolume = self

    def GetMute(self) -> int:
        return self.muted

    def SetMute(self, value: int, _ctx: object) -> None:
        self.muted = value


class Policy:
    """A fake of Windows' per-app output setting (window_audio._AudioPolicyConfig)."""

    available = True

    def __init__(self) -> None:
        self.outputs: dict[int, str] = {}

    def set_app_output(self, pid: int, device_id: str | None) -> bool:
        self.outputs[pid] = f"#{device_id}#" if device_id else ""
        return True

    def get_app_output(self, pid: int) -> str | None:
        return self.outputs.get(pid)


def some(value: T | None) -> T:
    """`value`, failing the test if it's None (and telling type checkers it isn't)."""
    assert value is not None, "expected a value, got None"
    return value


def fake(value: object) -> Any:
    """A test double standing in for a real object (a fake, stub or mock)."""
    return cast(Any, value)


def on_hidden_desktop(work: Any, seconds: float = 30.0) -> Any:
    """Run `work()` on a Windows desktop nobody sees, and return what it does: its windows are
    real, but never show up on (or take the keyboard from) the PC the tests run on. Skips the
    test where there can't be one. (One for each run: two at once would find each other's windows.)"""
    import ctypes
    import os
    import threading
    import unittest

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.CreateDesktopW.restype = ctypes.c_void_p
    user32.CreateDesktopW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
    user32.SetThreadDesktop.argtypes = [ctypes.c_void_p]
    user32.CloseDesktop.argtypes = [ctypes.c_void_p]
    got: list[Any] = []
    failed: list[BaseException] = []

    def there() -> None:
        desktop = user32.CreateDesktopW(f"gdquiet-unit-tests-{os.getpid()}", None, None, 0, 0x10000000, None)   # GENERIC_ALL
        if not desktop or not user32.SetThreadDesktop(desktop):
            failed.append(unittest.SkipTest("no desktop of its own here"))
            return
        try:
            got.append(work())
        except BaseException as exc:
            failed.append(exc)

    thread = threading.Thread(target=there, daemon=True)
    thread.start()
    thread.join(seconds)
    if failed:
        raise failed[0]
    if not got:
        raise AssertionError("it didn't finish in time")
    return got[0]
