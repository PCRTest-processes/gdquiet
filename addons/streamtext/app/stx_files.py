"""The Stream text add-on: the level, best, attempts and live % as small text files, for OBS's
own Text source (Read from file), so a stream can show them in any font and place.

The files are in GD Quiet's settings folder (stream\\level.txt, best.txt, attempts.txt,
percent.txt and line.txt, a line you write yourself). A file is only written when what it says
changes, and they're emptied when this is off or GD Quiet closes, so a stream never shows old
numbers."""

from __future__ import annotations

import math
import os
import threading
import time
from pathlib import Path
from typing import Any

from addon_kit import cfg
from diagnostics import log

PERCENT_S = 0.25      # the live % is looked at this often
VALUES_S = 1.0        # the level, best and attempts change more rarely
NAMES = ("level", "best", "attempts", "percent", "line")
DEFAULT_LINE = "{level} | Best {best} | {attempts} attempts"
MAX_LINE = 200


def folder() -> Path:
    from config import app_data_dir

    return app_data_dir() / "stream"


def show_percent(value: Any, decimals: bool) -> str:
    """54.37 -> "54%" (rounded down, as Geometry Dash does), or "54.37%" with decimals."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return ""
    return f"{value:.2f}%" if decimals else f"{math.floor(value)}%"


def fill(line: str, texts: dict[str, str]) -> str:
    """The player's line with {level}, {best}... filled in; anything else in braces stays."""
    for name, text in texts.items():
        line = line.replace("{" + name + "}", text)
    return line


class StreamText:
    PAGE_METHODS = ("state", "stream_open")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.message = ""
        self.written: dict[str, str] = {}      # what each file says now
        self._values: dict[str, Any] = {}
        self._values_at = float("-inf")
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def texts(self) -> dict[str, str]:
        """What each file should say."""
        c = cfg(self.app, "stx_line", "stx_decimals")
        now = time.monotonic()
        if now - self._values_at >= VALUES_S:
            self._values, self._values_at = self.app._rule_values(), now
        v = self._values
        attempts = v.get("level.attempts")
        out = {
            "level": str(v.get("level.name") or ""),
            "best": show_percent(v.get("level.best"), bool(c["stx_decimals"])),
            # (A whole number, however it was kept: 4128.0 is 4,128.)
            "attempts": f"{int(attempts):,}" if isinstance(attempts, (int, float)) and not isinstance(attempts, bool)
                        and math.isfinite(attempts) and attempts == int(attempts) and attempts >= 0 else "",
            "percent": show_percent(self.app.get_live().get("percent"), bool(c["stx_decimals"])),
        }
        line = " ".join(str(c["stx_line"] or "").split())[:MAX_LINE]
        out["line"] = fill(line, out) if out["level"] else ""
        return out

    def write(self, texts: dict[str, str]) -> None:
        """The files that changed. One that can't be written now (OBS is reading it) is tried
        again on the next look."""
        with self._lock:
            for name in NAMES:
                text = texts.get(name, "")
                if self.written.get(name) == text:
                    continue
                path = folder() / f"{name}.txt"
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_suffix(".tmp")
                    tmp.write_text(text, encoding="utf-8")
                    tmp.replace(path)
                except PermissionError:
                    continue
                except OSError as exc:
                    self.message = f"Couldn't write the files: {exc.strerror or exc}"
                    return
                self.written[name] = text
            self.message = ""

    def clear(self) -> None:
        """Empty the files there are (none are made for someone who never turned this on)."""
        for _ in range(3):
            self.write({n: "" for n in NAMES})
            if all(self.written.get(n) == "" for n in NAMES):
                return
            time.sleep(0.05)

    def _loop(self) -> None:
        failed = False
        while not self._stop.wait(PERCENT_S):
            if not cfg(self.app, "stx_on")["stx_on"]:
                break
            try:
                self.write(self.texts())
                failed = False
            except Exception:
                if not failed:   # (once, not four times a second)
                    log().exception("Stream text: couldn't update the files")
                failed = True
        self.clear()

    def tick(self) -> None:
        if self._stop.is_set() or (self._thread is not None and self._thread.is_alive()):
            return
        if cfg(self.app, "stx_on")["stx_on"]:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="GDQuiet-StreamText")
            self._thread.start()
        elif not self.written and (folder() / "level.txt").is_file():
            self.clear()   # (left from a GD Quiet that didn't close by itself)

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2.0)

    def stream_open(self) -> dict[str, Any]:
        try:
            folder().mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder()))   # noqa: S606  (the page's "Open the folder")
        except OSError as exc:
            self.message = f"Couldn't open the folder: {exc.strerror or exc}"
        return self.state()

    def state(self) -> dict[str, Any]:
        return {"folder": str(folder()), "message": self.message,
                "files": [{"name": f"{n}.txt", "text": self.written.get(n, "")} for n in NAMES]}


DEFAULTS: dict[str, Any] = {"stx_on": False, "stx_decimals": False, "stx_line": DEFAULT_LINE}
PROFILE_KEYS = ("stx_on",)


def make(app: Any) -> StreamText:
    return StreamText(app)
