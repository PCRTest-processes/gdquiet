"""8.2.1: before opening its window, GD Quiet waits for the last GD Quiet's page engine
(after an update or a quick restart) to let go of its page data folder: a window opened
meanwhile stayed white and "Not responding" until it did."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import web_ui  # noqa: E402

STORAGE = r"C:\Users\Someone\AppData\Roaming\GDQuiet\webview"


def engine(folder: str = STORAGE) -> SimpleNamespace:
    return SimpleNamespace(info={"name": "msedgewebview2.exe",
                                 "cmdline": ["msedgewebview2.exe", "--type=renderer", f"--user-data-dir={folder}\\EBWebView"]})


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


class HandoverTests(unittest.TestCase):
    def test_opens_straight_away_when_nothing_holds_the_folder(self) -> None:
        clock = Clock()
        others = [SimpleNamespace(info={"name": "msedgewebview2.exe", "cmdline": ["--user-data-dir=C:\\Other\\App"]}),
                  SimpleNamespace(info={"name": "chrome.exe", "cmdline": [STORAGE]})]
        waited = web_ui.wait_for_old_webview(STORAGE, processes=lambda: others, sleep=clock.sleep, clock=clock)
        self.assertEqual(waited, 0.0)

    def test_waits_for_the_last_page_engine_to_close(self) -> None:
        clock = Clock()
        # The old engine is still there for 1.5 s.
        procs = lambda: [engine()] if clock.t < 1.5 else []  # noqa: E731
        waited = web_ui.wait_for_old_webview(STORAGE, processes=procs, sleep=clock.sleep, clock=clock)
        self.assertGreaterEqual(waited, 1.5)
        self.assertLess(waited, 2.0)

    def test_never_holds_the_window_back_for_long(self) -> None:
        clock = Clock()
        waited = web_ui.wait_for_old_webview(STORAGE, timeout_s=10.0, processes=lambda: [engine()],
                                             sleep=clock.sleep, clock=clock)
        self.assertGreaterEqual(waited, 10.0)
        self.assertLess(waited, 10.5)

    def test_matches_the_folder_whatever_its_case(self) -> None:
        clock = Clock()
        procs = lambda: [engine(STORAGE.upper())] if clock.t < 1.0 else []  # noqa: E731
        self.assertGreaterEqual(web_ui.wait_for_old_webview(STORAGE, processes=procs, sleep=clock.sleep, clock=clock), 1.0)

    def test_a_failure_to_list_processes_doesnt_block(self) -> None:
        def broken():
            raise PermissionError("no")
        self.assertEqual(web_ui.wait_for_old_webview(STORAGE, processes=broken, clock=lambda: 0.0), 0.0)

    def test_it_runs_before_the_window_opens(self) -> None:
        src = (Path(web_ui.__file__)).read_text(encoding="utf-8")
        run = src[src.index("def run_web_app()"):]
        self.assertLess(run.index("wait_for_old_webview(storage)"), run.index("webview.start("))


if __name__ == "__main__":
    unittest.main()
