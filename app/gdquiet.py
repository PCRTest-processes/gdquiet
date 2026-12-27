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
from pathlib import Path

HANDOFF_ENV = "GDQUIET_HANDOFF"
CHECKS = ("--self-check", "--check-imports")


def installed_launcher() -> Path | None:
    """The launcher, from where it noted itself. (As updater.launcher_path does: nothing of GD
    Quiet's can be imported yet, an update pack may replace it.)"""
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    try:
        path = Path((Path(local) / "GDQuiet" / "launcher.txt").read_text(encoding="utf-8").strip())
        return path if path.is_file() and path.resolve() != Path(sys.executable).resolve() else None
    except (OSError, ValueError):
        return None


def hand_off_to_launcher() -> bool:
    """Opened directly instead of through the launcher: start the launcher instead.

    Pinning GD Quiet to the taskbar while it's open makes Windows pin the app
    itself (%LOCALAPPDATA%\\GDQuiet\\app\\GDQuietApp.exe; since 8.8.1 a new pin opens
    the launcher, see taskbar.py), and that pin skips the launcher, so it never
    updated on open. The launcher checks for updates, then opens GD Quiet as
    usual. True if it was handed off (this copy exits).

    Every launcher sets GDQUIET_LAUNCHER when it opens the app, and
    GDQUIET_HANDOFF is passed on too, so this can never go round in a loop.
    """
    if not getattr(sys, "frozen", False) or "GDQUIET_LAUNCHER" in os.environ or os.environ.get(HANDOFF_ENV) \
            or any(arg in CHECKS for arg in sys.argv):
        return False
    launcher = installed_launcher()
    if launcher is None:
        return False
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
    env[HANDOFF_ENV] = "1"
    try:   # (this copy was opened by the player, so Windows lets it pass on coming to the front)
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    except Exception:
        pass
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


# Before anything else: its loading window is then up that much sooner, and this start isn't one
# that "didn't finish" (beta_overlay.py puts an update aside after two of those). It's also before
# the single-instance lock: the launcher looks at it, and the copy it opens has to be able to take it.
if __name__ == "__main__" and hand_off_to_launcher():
    sys.exit(0)

# First, before any other part of GD Quiet is imported: a beta pack (beta updates on)
# replaces some of them (see beta_overlay.py).
import beta_overlay  # noqa: E402

beta_overlay.activate()

import opening  # noqa: E402
import single_instance  # noqa: E402
from screen_reader import WinRtPercentOcr  # noqa: E402
from window_audio import list_mute_targets  # noqa: E402

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


def _check_imports() -> None:
    """The window library, its .NET bridge and the app itself load (no window is opened).

    Testing a pack (GDQUIET_PATCH_DIR or GDQUIET_BETA_DIR set, by the release build) or
    add-ons (GDQUIET_ADDONS_DIR: each in a folder named its id): the pack has to be in use, every module in it (and the libraries it brings) has to load on
    this installed app, and GD Quiet has to say the pack's version. What was found is
    written to GDQUIET_CHECK_OUT, so the build can tell this check from an older app's
    (which ignores packs and would pass anyway)."""
    import importlib
    import json

    import clr  # noqa: F401
    import webview.platforms.winforms  # noqa: F401
    import web_ui  # noqa: F401
    testing_patch = bool(os.environ.get(beta_overlay.PATCH_DIR_ENV))
    testing_beta = bool(os.environ.get(beta_overlay.PACK_DIR_ENV))
    layers = []
    if testing_patch:
        layers.append(("update pack", beta_overlay.state["patch"]))
    if testing_beta:
        layers.append(("beta pack", beta_overlay.state))
    for what, layer in layers:
        if not layer.get("active"):
            raise RuntimeError(layer.get("reason") or f"the {what} wasn't used")
        for name in (layer.get("modules") or []) + (layer.get("site_modules") or []):
            importlib.import_module(name)   # (libraries too: the pack may only use them later)
    import updater

    found: dict[str, str] = {}
    if os.environ.get(beta_overlay.ADDONS_ENV):
        # Add-ons (each its own): every one in that folder must be in use and load on this
        # app's hooks. The app's own version stays.
        import addons

        for entry in beta_overlay.state.get("addons") or []:
            if not entry.get("active"):
                raise RuntimeError(f"add-on {entry['id']}: {entry.get('reason') or 'not used'}")
        got = addons.prepare()
        if addons.problem:
            raise RuntimeError(addons.problem)
        for entry in got:
            if not callable(getattr(entry["module"], "make", None)):
                raise RuntimeError(f"add-on {entry['id']} has nothing to start")
            found[entry["id"]] = str(entry["version"])
        if not found:
            raise RuntimeError("no add-on was loaded")
    if layers:
        want = layers[-1][1].get("version")
        if updater.APP_VERSION != want:
            raise RuntimeError(f"running {updater.APP_VERSION}, not the pack's {want}")
    out = os.environ.get("GDQUIET_CHECK_OUT")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump({"ok": True, "version": updater.APP_VERSION,
                       "patch": beta_overlay.state["patch"].get("version") if beta_overlay.state["patch"].get("active") else "",
                       "beta": beta_overlay.state.get("version") if beta_overlay.state.get("active") else "",
                       "addons": found}, fh)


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

    if not single_instance.claim():
        single_instance.show_running_copy()
        return
    opening.ask_for_window()   # (only when an older launcher, with no loading window, opened it)

    from taskbar import APP_ID
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass
    # Notifications say "GD Quiet" (with its icon), not the ID above.
    from app_notify import register_app_name
    register_app_name(APP_ID)

    _apply_pending_backup()

    from web_ui import run_web_app

    run_web_app()


if __name__ == "__main__":
    main()
