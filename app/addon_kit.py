"""Small helpers for add-ons (addons.py), kept in the app so add-ons don't each bring their
own copy: a background worker (so an add-on never holds up GD Quiet's reading), a small JSON
file per add-on in GD Quiet's settings folder, reading settings, and colors."""

from __future__ import annotations

import json
import queue
import threading
from pathlib import Path
from typing import Any, Callable

from diagnostics import log

# Parts of Python the add-ons use, imported here so the packaged app has them (PyInstaller
# only packs what something in the app imports): an add-on brings only its own files.
import asyncio  # noqa: E402,F401
import colorsys  # noqa: E402,F401
import comtypes.client  # noqa: E402,F401  (Windows' voice, SAPI)
import ssl  # noqa: E402,F401
import wave

import PIL.ImageGrab  # noqa: F401  (Best screenshots captures with it: nothing else in the app imports it)  # noqa: E402,F401


class Worker:
    """Runs jobs one after another on its own thread (in the order they came)."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._jobs: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def put(self, job: Callable[[], None]) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, daemon=True, name=self.name)
                self._thread.start()
        self._jobs.put(job)

    def _run(self) -> None:
        while True:
            job = self._jobs.get()
            if job is None:
                return
            try:
                job()
            except Exception:
                log().exception("%s: a job failed", self.name)

    def stop(self) -> None:
        self._jobs.put(None)


# Data files from before add-ons were each their own (the beta add-on's): {name: old name}.
_OLD_DATA = {"reel": "beta_reel.json", "levelinfo": "beta_levels.json"}


def data_file(app: Any, name: str) -> Path:
    """An add-on's own small data file (addon_<name>.json in GD Quiet's settings folder). One
    the beta add-on kept (beta_<name>.json) is moved over the first time."""
    from config import app_data_dir

    path = app_data_dir() / f"addon_{name}.json"
    old = app_data_dir() / _OLD_DATA.get(name, f"beta_{name}.json")
    if not path.exists() and old.is_file():
        try:
            old.replace(path)
        except OSError:
            pass
    return path


def load_json(path: Path, default: Any) -> Any:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def save_json(path: Path, data: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def cfg(app: Any, *keys: str) -> dict[str, Any]:
    with app.cfg_lock:
        return {k: app.cfg.get(k) for k in keys}


def hex_rgb(text: Any, default: tuple[int, int, int] = (255, 255, 255)) -> tuple[int, int, int]:
    s = str(text or "").strip().lstrip("#")
    if len(s) != 6:
        return default
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return default
