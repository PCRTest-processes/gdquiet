"""GD Quiet entry point (bundled as GDQuiet.exe).

The app itself lives in web_ui.py (pywebview + app/ui). `--self-check` is used
to confirm OCR and audio enumeration work in the packaged exe; `--check-imports`
is used by the release build to confirm its libraries load (both open no window).
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys

# First, before any other part of GD Quiet is imported: a beta pack (beta updates on)
# replaces some of them (see beta_overlay.py).
import beta_overlay

beta_overlay.activate()

import single_instance  # noqa: E402
from screen_reader import WinRtPercentOcr  # noqa: E402
from window_audio import list_mute_targets  # noqa: E402

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


HANDOFF_ENV = "GDQUIET_HANDOFF"


def hand_off_to_launcher() -> bool:
    """Opened directly instead of through the launcher: start the launcher instead.

    Pinning GD Quiet to the taskbar while it's open makes Windows pin the app
    itself (%LOCALAPPDATA%\\GDQuiet\\app\\GDQuietApp.exe), and that pin skips the
    launcher, so it never updated on open. The launcher checks for updates,
    then opens GD Quiet as usual. True if it was handed off (this copy exits).

    Every launcher sets GDQUIET_LAUNCHER when it opens the app, and
    GDQUIET_HANDOFF is passed on too, so this can never go round in a loop.
    """
    from updater import is_packaged_executable, launcher_path

    if not is_packaged_executable() or "GDQUIET_LAUNCHER" in os.environ or os.environ.get(HANDOFF_ENV):
        return False
    launcher = launcher_path()
    if launcher is None:
        return False
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
    env[HANDOFF_ENV] = "1"
    try:
        subprocess.Popen(
            [str(launcher), *sys.argv[1:]],
            cwd=str(launcher.parent),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    except OSError:
        return False   # open normally rather than not at all
    return True


def _check_imports() -> None:
    """The window library, its .NET bridge and the app itself load (no window is opened).

    Testing a beta pack (GDQUIET_BETA_DIR set, by the release build): the pack has to be
    in use, and every module in it has to load on this stable app."""
    import importlib

    import clr  # noqa: F401
    import webview.platforms.winforms  # noqa: F401
    import web_ui  # noqa: F401
    if os.environ.get(beta_overlay.PACK_DIR_ENV):
        if not beta_overlay.state.get("active"):
            raise RuntimeError(beta_overlay.state.get("reason") or "the beta pack wasn't used")
        for name in (beta_overlay.state.get("modules") or []) + (beta_overlay.state.get("site_modules") or []):
            importlib.import_module(name)   # (libraries too: the beta may only use them later)
        import updater

        if updater.APP_VERSION != beta_overlay.state.get("version"):
            raise RuntimeError(f"running {updater.APP_VERSION}, not the pack's {beta_overlay.state.get('version')}")


def _apply_pending_backup() -> None:
    """A backup imported in Settings is applied here, before any setting or stat is loaded."""
    try:
        import backup
        from config import app_data_dir
        from diagnostics import log

        backup.apply_pending_restore(app_data_dir(), log=lambda m: log().info(m))
    except Exception:
        pass   # GD Quiet still starts, with the data it had


def main() -> None:
    if "--self-check" in sys.argv:
        ocr = WinRtPercentOcr()
        try:
            assert ocr.available(), "Windows.Media.Ocr engine unavailable"
        finally:
            ocr.close()
        _ = list_mute_targets(include_background_audio=False)
        _check_imports()
        return
    if "--check-imports" in sys.argv:   # the release build: its PC has no OCR language or sound
        try:
            _check_imports()
        except BaseException:
            os._exit(1)   # an exit code, not the windowed exe's error box (nobody would close it)
        return

    # Before taking the single-instance lock: the launcher checks it, and the
    # copy it opens has to be able to take it.
    if hand_off_to_launcher():
        return

    if not single_instance.claim():
        single_instance.show_running_copy()
        return

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("gdquiet.desktop.app")
    except Exception:
        pass
    # Notifications say "GD Quiet" (with its icon), not the ID above.
    from app_notify import register_app_name
    register_app_name("gdquiet.desktop.app")

    _apply_pending_backup()

    from web_ui import run_web_app

    run_web_app()


if __name__ == "__main__":
    main()
