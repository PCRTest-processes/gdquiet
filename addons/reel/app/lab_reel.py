"""The Best-runs reel add-on: GD Quiet keeps a list of the clips it saves (OBS tab > auto-clips:
new bests and completions), and joins a level's (or the last 7 days') into one video, next to
the clips. Copied, never re-encoded: quick, and exactly as good as the clips. The clips and
your recordings are never changed (raw footage for Pointercrate and AREDL stays as it was).

Joining copied video only works when the clips were made with the same OBS settings (codec,
size): otherwise it says so instead of making a broken video."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from diagnostics import log
from addon_kit import data_file, load_json, save_json

MAX_KEPT = 500
WEEK_S = 7 * 24 * 3600


def join_clips(clips: list[Path], dest: Path) -> float:
    """Join `clips` (same codecs and size) into `dest`, copying packets. Returns its length in
    seconds. Raises ValueError (clips that can't be joined) or the reading error."""
    import av  # pyright: ignore[reportMissingImports]

    if not clips:
        raise ValueError("no clips")
    with av.open(str(clips[0])) as first:
        kinds = [(st.type, st.codec_context.name, getattr(st.codec_context, "width", 0), getattr(st.codec_context, "height", 0))
                 for st in first.streams if st.type in ("video", "audio")]
    for clip in clips[1:]:
        with av.open(str(clip)) as inp:
            got = [(st.type, st.codec_context.name, getattr(st.codec_context, "width", 0), getattr(st.codec_context, "height", 0))
                   for st in inp.streams if st.type in ("video", "audio")]
        if got != kinds:
            raise ValueError(f"{clip.name} was made with other OBS settings (codec or size) than the others")
    total = 0.0
    tmp = dest.with_suffix(".part" + dest.suffix)
    try:
        with av.open(str(tmp), "w") as out:
            out_streams: list[Any] = []
            for i, clip in enumerate(clips):
                with av.open(str(clip)) as inp:
                    streams = [st for st in inp.streams if st.type in ("video", "audio")]
                    if i == 0:
                        out_streams = [out.add_stream_from_template(st) for st in streams]
                    start: float | None = None
                    end = 0.0
                    for pkt in inp.demux(streams):
                        if pkt.pts is None or pkt.dts is None or pkt.time_base is None:
                            continue
                        tb = pkt.time_base
                        if start is None:
                            start = float(min(pkt.pts, pkt.dts) * tb)
                        shift = int(round((total - start) / tb))
                        pkt.pts += shift
                        pkt.dts += shift
                        end = max(end, float((pkt.pts + (pkt.duration or 0)) * tb))
                        pkt.stream = out_streams[streams.index(pkt.stream)]
                        out.mux(pkt)
                    total = max(total, end)
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    return total


class Reel:
    PAGE_METHODS = ("state", "reel_list", "reel_make")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.path = data_file(app, "reel")
        self.busy = ""
        self.message = ""
        self._lock = threading.Lock()

    def _clips(self) -> list[dict[str, Any]]:
        rows = load_json(self.path, [])
        return [r for r in rows if isinstance(r, dict) and isinstance(r.get("path"), str)]

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        if event != "clip_saved" or not params.get("path"):
            return
        with self._lock:
            rows = self._clips() + [{"path": str(params["path"]), "level": str(params.get("level") or "").split(" (")[0],
                                     "reason": str(params.get("reason") or ""), "at": int(time.time())}]
            save_json(self.path, rows[-MAX_KEPT:])

    def state(self) -> dict[str, Any]:
        return self.reel_list()

    def reel_list(self) -> dict[str, Any]:
        """The levels with clips still on this PC (and how many), for the tab."""
        counts: dict[str, int] = {}
        week = 0
        now = time.time()
        for r in self._clips():
            if not Path(r["path"]).is_file():
                continue
            counts[r["level"] or "Other"] = counts.get(r["level"] or "Other", 0) + 1
            week += now - float(r.get("at") or 0) < WEEK_S
        return {"levels": [{"level": k, "clips": v} for k, v in sorted(counts.items())], "week": week,
                "busy": self.busy, "message": self.message}

    def reel_make(self, which: Any) -> dict[str, Any]:
        which = str(which or "")
        if self.busy:
            return self.reel_list()
        now = time.time()
        if which == "__week__":
            rows = [r for r in self._clips() if now - float(r.get("at") or 0) < WEEK_S]
            title = f"GD Quiet reel - week of {time.strftime('%Y-%m-%d')}"
        else:
            rows = [r for r in self._clips() if (r["level"] or "Other") == which]
            title = f"GD Quiet reel - {which} - {time.strftime('%Y-%m-%d')}"
        clips = [Path(r["path"]) for r in sorted(rows, key=lambda r: r.get("at") or 0) if Path(r["path"]).is_file()]
        if not clips:
            self.message = "No clips for that on this PC."
            return self.reel_list()
        from obs_clips import safe_file_name

        dest = clips[-1].parent / f"{safe_file_name(title, 'GD Quiet reel')}{clips[0].suffix}"
        self.busy = f"Joining {len(clips)} clips..."
        threading.Thread(target=self._make, args=(clips, dest), daemon=True, name="GDQuiet-Reel").start()
        return self.reel_list()

    def _make(self, clips: list[Path], dest: Path) -> None:
        try:
            length = join_clips(clips, dest)
            self.message = f"Made {dest.name} ({int(length // 60)}:{int(length % 60):02d}), next to your clips."
            log().info("Reel: %s from %d clips", dest.name, len(clips))
        except Exception as exc:
            self.message = f"Couldn't make the reel: {exc}"
            log().info("Reel: %s", exc)
        finally:
            self.busy = ""


DEFAULTS: dict[str, Any] = {}


def make(app: Any) -> Reel:
    return Reel(app)
