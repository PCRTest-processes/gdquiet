"""GD Quiet's window and tray icon: minimize, maximize, close to the tray,
opening links and folders, and copying text."""

from __future__ import annotations

import ctypes
import os
import threading
import time
import webbrowser
from typing import Any

from PIL import Image
from common import _resource_path
from config import app_data_dir
from ctypes import wintypes
from pathlib import Path
from app_helpers import AppPart


class WindowMixin(AppPart):
    def window_minimize(self) -> None:
        if self.window is not None:
            try:
                self.window.minimize()
            except Exception:
                pass

    def _on_window_maximized(self, *_args: Any) -> None:
        self._maximized = True

    def _on_window_restored(self, *_args: Any) -> None:
        self._maximized = False

    def window_toggle_maximize(self) -> None:
        if self.window is None:
            return
        try:
            if self._maximized:
                self.window.restore()
                self._maximized = False
            else:
                self.window.maximize()
                self._maximized = True
        except Exception:
            pass

    def window_close(self) -> None:
        with self.cfg_lock:
            close_to_tray = bool(self.cfg.get("close_to_tray", False))
        if close_to_tray and self.tray_icon is not None and self.window is not None:
            try:
                self.window.hide()
            except Exception:
                pass
            return
        self._force_exit = True
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass

    def _apply_window_preferences(self) -> None:
        if self.window is None:
            return
        with self.cfg_lock:
            on_top = bool(self.cfg.get("always_on_top", False))
        try:
            self.window.on_top = on_top
        except Exception:
            pass

    def _start_tray_icon(self) -> None:
        try:
            import pystray
        except Exception:
            return
        logo_path = _resource_path("logo.png")
        try:
            if logo_path.is_file():
                with Image.open(logo_path) as im:
                    tray_img = im.convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
            else:
                tray_img = Image.new("RGBA", (64, 64), (90, 82, 201, 255))
        except Exception:
            tray_img = Image.new("RGBA", (64, 64), (90, 82, 201, 255))

        menu = pystray.Menu(
            pystray.MenuItem("Show GD Quiet", lambda _i, _item: self._show_window(), default=True),
            pystray.MenuItem(
                lambda _item: "Pause Watching" if self.cfg.get("watch_enabled", True) else "Resume Watching",
                lambda _i, _item: self.toggle_watching(),
            ),
            pystray.MenuItem("Unmute & Undeafen All", lambda _i, _item: self.force_restore_all()),
            pystray.MenuItem("Exit", lambda _i, _item: self._exit_from_tray()),
        )
        try:
            icon = pystray.Icon("gdquiet", tray_img, "GD Quiet", menu)
            self.tray_icon = icon
            threading.Thread(target=icon.run, daemon=True).start()
        except Exception:
            self.tray_icon = None

    def _show_window(self) -> None:
        if self.window is None:
            return
        self._window_hidden_cache = None   # the page speeds back up straight away
        try:
            self.window.show()
            # restore() also un-maximizes: a window you had maximized came back small.
            if self._maximized:
                self.window.maximize()
            else:
                self.window.restore()
        except Exception:
            pass

    def _exit_from_tray(self) -> None:
        self._force_exit = True
        self._shutdown_and_save()
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass

    def _window_hidden(self) -> bool:
        """True while GD Quiet's window is minimized or hidden in the tray, so the page
        stops refreshing itself many times a second for nobody to see."""
        now = time.monotonic()
        cached = getattr(self, "_window_hidden_cache", None)
        if cached is not None and now - cached[0] < self.WINDOW_CHECK_S:
            return cached[1]
        hidden = False
        try:
            user32 = ctypes.windll.user32
            own_pid = os.getpid()
            shown = []

            @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def callback(hwnd: int, _lparam: int) -> bool:
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == own_pid and user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd)                         and user32.GetWindowTextLengthW(hwnd) > 0:
                    shown.append(hwnd)
                    return False
                return True

            user32.EnumWindows(callback, 0)
            hidden = not shown and self.window is not None
        except Exception:
            hidden = False
        self._window_hidden_cache = (now, hidden)
        return hidden

    def open_url(self, url: str) -> bool:
        url = str(url or "")
        if not url.startswith(self.OPEN_URL_PREFIXES):
            return False
        try:
            webbrowser.open(url)
            return True
        except Exception:
            return False

    def open_config_folder(self) -> None:
        folder = str(app_data_dir())
        try:
            os.startfile(folder)  # type: ignore[attr-defined]
        except Exception:
            webbrowser.open(Path(folder).as_uri())
