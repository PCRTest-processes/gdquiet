"""The Record check add-on: before you send a record to a list (Pointercrate, AREDL), checks
the video file the way their reviewers would look at it first. Each clip GD Quiet saves is
checked on its own (if you like), and any file can be picked to check.

What it checks by itself: the file opens; its picture (size, frame rate); that it has a sound
track and the sound isn't silent; how long it is. What it can't hear for you is listed as
reminders: your clicks audible, the whole run shown, the raw footage kept. It only reads the
file: nothing is changed, sent or uploaded."""

from __future__ import annotations

import array
import time
from pathlib import Path
from typing import Any

from addon_kit import Worker, cfg, data_file, load_json, save_json
from diagnostics import log

KEEP = 12                    # results kept for the tab
SOUND_SECONDS = 180.0        # how much of the sound is listened to (from the start)
SILENT = 0.002               # loudest sample below this (of 1.0): the sound track is silent
VIDEO_TYPES = ("Videos (*.mp4;*.mkv;*.mov;*.flv;*.webm;*.m4v;*.ts)", "All files (*.*)")


def _peak(frame: Any) -> float:
    """The loudest sample in an audio frame (0 to 1), without numpy."""
    fmt = frame.format.name
    code = {"fltp": "f", "flt": "f", "s16": "h", "s16p": "h", "s32": "i", "s32p": "i", "dblp": "d", "dbl": "d"}.get(fmt)
    if code is None:
        return 1.0   # (a kind it can't read: not counted as silent)
    scale = {"f": 1.0, "d": 1.0, "h": 32768.0, "i": 2147483648.0}[code]
    top = 0.0
    for plane in frame.planes:
        a = array.array(code)
        a.frombytes(bytes(plane)[: (plane.buffer_size // a.itemsize) * a.itemsize])
        if a:
            top = max(top, max(abs(min(a)), abs(max(a))) / scale)
    return top


def check_file(path: Path) -> dict[str, Any]:
    """The checks for one video file: {"file", "name", "when", "ok", "checks": [{"id", "ok",
    "text"}]}, ok True (good), False (a problem) or None (look yourself)."""
    import av  # pyright: ignore[reportMissingImports]

    checks: list[dict[str, Any]] = []
    out = {"file": str(path), "name": path.name, "when": int(time.time()), "checks": checks}

    def add(cid: str, ok: bool | None, text: str) -> None:
        checks.append({"id": cid, "ok": ok, "text": text})

    try:
        container = av.open(str(path))
    except Exception as exc:
        add("open", False, f"The file couldn't be opened: {exc}")
        out["ok"] = False
        return out
    with container:
        video = next((s for s in container.streams if s.type == "video"), None)
        audio = next((s for s in container.streams if s.type == "audio"), None)
        length = float(container.duration or 0) / 1_000_000 if container.duration else 0.0
        if video is None:
            add("video", False, "There's no picture in this file.")
        else:
            w, h = int(video.codec_context.width or 0), int(video.codec_context.height or 0)
            rate = float(video.average_rate or video.guessed_rate or 0)
            add("size", h >= 720, f"Picture: {w}×{h}" + ("" if h >= 720 else " (lists can turn down blurry videos: record at 720p or more)"))
            add("fps", rate >= 50 if rate else None,
                f"Frame rate: {rate:.0f} fps" + ("" if rate >= 50 else " (record at 60 fps so the clicks line up with the picture)")
                if rate else "Frame rate: unknown")
        if audio is None:
            add("sound", False, "There's no sound in this file: lists ask to hear your clicks.")
        else:
            peak = 0.0
            try:
                for frame in container.decode(audio):
                    peak = max(peak, _peak(frame))
                    if frame.time is not None and frame.time > SOUND_SECONDS or peak >= 0.05:
                        break
            except Exception as exc:
                log().info("Record check: couldn't listen to %s: %s", path.name, exc)
                peak = 1.0
            add("sound", peak >= SILENT, "Sound: there's sound" if peak >= SILENT
                else "Sound: the sound track is silent (is OBS recording the right audio?)")
        add("length", length >= 5 if length else None, f"Length: {int(length // 60)}:{int(length % 60):02d}" if length else "Length: unknown")
    add("clicks", None, "Listen for your clicks: lists ask for them to be heard through the whole run.")
    add("whole", None, "The whole run is shown, from the start of the attempt to the end screen.")
    add("raw", None, "Keep the raw footage (the full recording, not only the clip): reviewers may ask for it.")
    out["ok"] = all(c["ok"] is not False for c in checks)
    return out


class RecordCheck:
    PAGE_METHODS = ("state", "check_file", "pick_file")

    def __init__(self, app: Any, worker: Worker) -> None:
        self.app = app
        self.worker = worker
        self.path = data_file(app, "recordcheck")
        self.results: list[dict[str, Any]] = [r for r in load_json(self.path, {"results": []}).get("results", []) if isinstance(r, dict)]
        self.busy = ""

    def state(self) -> dict[str, Any]:
        return {"results": self.results[:KEEP], "busy": self.busy}

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        if event == "clip_saved" and cfg(self.app, "rc_auto")["rc_auto"] and params.get("path"):
            path = Path(str(params["path"]))
            self.worker.put(lambda: self._check(path))

    def _check(self, path: Path) -> dict[str, Any]:
        self.busy = f"Checking {path.name}..."
        try:
            result = check_file(path)
        except Exception as exc:
            result = {"file": str(path), "name": path.name, "when": int(time.time()), "ok": False,
                      "checks": [{"id": "open", "ok": False, "text": f"Couldn't check it: {exc}"}]}
        finally:
            self.busy = ""
        self.results = [result] + [r for r in self.results if r.get("file") != str(path)]
        self.results = self.results[:KEEP]
        save_json(self.path, {"results": self.results})
        return result

    def check_file(self, path: Any) -> dict[str, Any]:
        p = Path(str(path or ""))
        if not str(path or "") or not p.is_file():
            return {"error": "Pick a video file to check."}
        self._check(p)
        return self.state()

    def pick_file(self) -> dict[str, Any]:
        """The page's "Check a video...": Windows' file picker, then the checks."""
        try:
            import webview

            picked = webview.windows[0].create_file_dialog(webview.OPEN_DIALOG, file_types=VIDEO_TYPES)
        except Exception as exc:
            return {"error": f"Couldn't open the file picker: {exc}", **self.state()}
        if not picked:
            return self.state()
        return self.check_file(picked[0])

    def close(self) -> None:
        self.worker.stop()


DEFAULTS: dict[str, Any] = {"rc_auto": True}
PROFILE_KEYS: tuple[str, ...] = ()


def make(app: Any) -> RecordCheck:
    return RecordCheck(app, Worker("GDQuiet-RecordCheck"))
