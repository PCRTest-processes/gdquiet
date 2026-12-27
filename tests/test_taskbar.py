"""GD Quiet's name on the taskbar (app/taskbar.py): "GD Quiet", not the program's file name, for its
button and for a pin of it, which opens the launcher (so a pinned GD Quiet updates too)."""

from __future__ import annotations

import ctypes
import sys
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401
from _helpers import make_app  # noqa: E402

import app_notify  # noqa: E402
import taskbar  # noqa: E402
import web_ui  # noqa: E402

ALL = (taskbar.COMMAND, taskbar.ICON, taskbar.SHOWN_NAME, taskbar.ID)


class TaskbarNameTests(unittest.TestCase):
    def setUp(self) -> None:
        self.user32 = ctypes.WinDLL("user32")
        self.user32.CreateWindowExW.restype = wintypes.HWND
        self.user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4,
                                                wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        self.user32.DestroyWindow.argtypes = [wintypes.HWND]
        self.hwnd = self.user32.CreateWindowExW(0, "Static", "GD Quiet test", 0, 0, 0, 10, 10, None, None, None, None)   # (never shown)
        self.addCleanup(self.user32.DestroyWindow, self.hwnd)

    def test_the_window_carries_its_name_and_what_a_pin_opens(self) -> None:
        launcher = Path(r"C:\Users\Some One\AppData\Local\Programs\GD Quiet\GDQuiet.exe")
        self.assertTrue(taskbar.name_window(self.hwnd, launcher))
        window = taskbar.Properties(self.hwnd)
        self.assertEqual([window.get(which) for which in ALL], [f'"{launcher}"', f"{launcher},0", "GD Quiet", taskbar.APP_ID])
        taskbar.forget_window(self.hwnd)   # (Windows wants them off before the window goes)
        self.assertEqual([taskbar.Properties(self.hwnd).get(which) for which in ALL], [None] * 4)

    def test_never_in_the_way_of_opening(self) -> None:
        self.assertFalse(taskbar.name_window(self.hwnd, None))   # from the source: there's nothing to pin
        self.assertFalse(taskbar.name_window(0, Path("C:/x.exe")))
        self.assertFalse(taskbar.name_window(0x7FFFFFF0, Path("C:/x.exe")))   # a window that isn't there
        taskbar.forget_window(0)
        taskbar.forget_window(0x7FFFFFF0)
        with patch.object(taskbar, "Properties", side_effect=OSError("no")):
            self.assertFalse(taskbar.name_window(self.hwnd, Path("C:/x.exe")))
            taskbar.forget_window(self.hwnd)

    def test_one_id_for_all_of_gd_quiet(self) -> None:
        # (The window's ID isn't the program's: its button would go apart from its pin.)
        self.assertEqual(taskbar.APP_ID, app_notify.APP_USER_MODEL_ID)
        source = (Path(__file__).resolve().parent.parent / "app" / "gdquiet.py").read_text(encoding="utf-8")
        self.assertIn("SetCurrentProcessExplicitAppUserModelID(APP_ID)", source)

    def test_named_before_its_shown_and_let_go_as_it_closes(self) -> None:
        _w, app, done = make_app()
        self.addCleanup(done)
        order: list[str] = []
        app.window = MagicMock()
        app.window.show.side_effect = lambda: order.append("shown")
        app._ui_ready, app._show_on_ready, app._minimize_on_ready = False, True, False
        launcher = Path("C:/GD Quiet/GDQuiet.exe")
        with patch.object(web_ui, "is_packaged_executable", return_value=True), patch.object(web_ui, "startup_executable_path", return_value=launcher), \
                patch.object(app, "_own_window", return_value=77), patch.object(app, "_game_running", return_value=False), \
                patch.object(app, "_bring_to_front"), \
                patch.object(web_ui.taskbar, "name_window", side_effect=lambda hwnd, program: order.append(f"named {hwnd} {program.name}")), \
                patch.object(web_ui.taskbar, "forget_window", side_effect=lambda hwnd: order.append(f"let go {hwnd}")):
            app.ui_ready()
            app.window.hide.side_effect = lambda: order.append("hidden")
            app._hide_while_closing()
        self.assertEqual(order, ["named 77 GDQuiet.exe", "shown", "hidden", "let go 77"])


if __name__ == "__main__":
    unittest.main()
