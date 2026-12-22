"""The Beta lab's shared parts: one background worker (so lights, the microphone and the focus
sound never hold up GD Quiet's reading), and a small JSON file per feature in GD Quiet's
settings folder."""

from __future__ import annotations

import json
import queue
import threading
from pathlib import Path
from typing import Any, Callable

from diagnostics import log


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


def data_file(app: Any, name: str) -> Path:
    from config import app_data_dir

    return app_data_dir() / f"beta_{name}.json"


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
