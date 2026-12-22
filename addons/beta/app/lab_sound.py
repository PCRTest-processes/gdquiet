"""Beta lab > Focus sound and Spoken callouts.

Focus sound: while GD Quiet mutes your music, a soft brown noise, rain or white noise plays
instead (sudden silence is jarring), made on this PC (no files to download), fading in and
out. It plays through Windows' media player part (MCI), on the lab's worker thread.

Spoken callouts: Windows' own voice (SAPI) says "New best, 87 percent" once the run is over
(never during it), "You beat Bloodbath!", or that a goal is reached."""

from __future__ import annotations

import math
import os
import random
import struct
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any

from diagnostics import log
from lab_common import Worker, cfg

SOUNDS = ("brown", "rain", "white")
RATE = 22050
LOOP_S = 8.0
FADE_S = 1.2
ALIAS = "gdqfocus"


def noise_samples(kind: str, seconds: float = LOOP_S, rate: int = RATE, seed: int = 7) -> list[int]:
    """16-bit samples of `kind` noise that loop without a click (the end fades into the start)."""
    rnd = random.Random(seed)
    n = int(seconds * rate)
    out: list[float] = []
    if kind == "white":
        out = [rnd.uniform(-1.0, 1.0) * 0.35 for _ in range(n)]
    else:
        level = 0.0
        for _ in range(n):   # brown noise: white noise added up, slowly pulled back to 0
            level = (level + rnd.uniform(-1.0, 1.0) * 0.02) * 0.998
            out.append(level * 3.0)
        if kind == "rain":
            for _ in range(int(seconds * 260)):   # drops: short, soft ticks at random
                at = rnd.randrange(n - 400)
                size = rnd.uniform(0.05, 0.25)
                for k in range(300):
                    out[at + k] += size * math.exp(-k / 40.0) * rnd.uniform(-1.0, 1.0)
    fade = int(0.5 * rate)
    for k in range(fade):   # loop: the last half second blends into the first
        t = k / fade
        out[k] = out[k] * t + out[n - fade + k] * (1.0 - t)
    out = out[: n - fade]
    peak = max(1e-6, max(abs(v) for v in out))
    scale = 0.6 / peak
    return [int(max(-1.0, min(1.0, v * scale)) * 32767) for v in out]


def noise_file(kind: str) -> Path:
    path = Path(tempfile.gettempdir()) / f"gdquiet_focus_{kind}.wav"
    if not path.is_file():
        samples = noise_samples(kind)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return path


def _mci(command: str) -> int:
    if os.environ.get("GDQUIET_NO_SOUNDS"):
        return 0   # (the tests: no sounds on the developer's PC)
    import ctypes

    return int(ctypes.windll.winmm.mciSendStringW(command, None, 0, None))


class Focus:
    PAGE_METHODS = ("focus_test",)

    def __init__(self, app: Any, worker: Worker) -> None:
        self.app = app
        self.worker = worker
        self.playing = False
        self.want = False          # should it be playing (decided here, done by the worker)

    def _settings(self) -> tuple[bool, str, int]:
        c = cfg(self.app, "lab_focus_on", "lab_focus_sound", "lab_focus_volume")
        kind = c["lab_focus_sound"] if c["lab_focus_sound"] in SOUNDS else "brown"
        return bool(c["lab_focus_on"]), kind, max(0, min(100, int(c["lab_focus_volume"] or 35)))

    def on_mute(self, muted: bool) -> None:
        # Decided straight away, done on the worker in order: an unmute that comes while the
        # start is still waiting there stops it (it used to be lost: the noise never stopped).
        on, _kind, _volume = self._settings()
        want = bool(muted) and on
        if want == self.want:
            return
        self.want = want
        self.worker.put(self._apply)

    def _apply(self) -> None:
        _on, kind, volume = self._settings()
        if self.want and not self.playing:
            self._start(kind, volume)
        elif not self.want and self.playing:
            self._stop()

    def focus_test(self) -> dict[str, Any]:
        _on, kind, volume = self._settings()

        def listen() -> None:
            was, self.want = self.want, True
            self._start(kind, volume)
            time.sleep(3.0)
            self.want = was
            if not was:
                self._stop()

        self.worker.put(listen)
        return {"ok": True}

    def _start(self, kind: str, volume: int) -> None:
        path = noise_file(kind)
        _mci(f"close {ALIAS}")
        if _mci(f'open "{path}" type mpegvideo alias {ALIAS}') != 0:
            log().info("Focus sound: Windows couldn't open it")
            return
        self.playing = True
        _mci(f"setaudio {ALIAS} volume to 0")
        _mci(f"play {ALIAS} repeat")
        steps = 12
        for i in range(1, steps + 1):   # fade in (cut short when it's no longer wanted)
            if not self.want and i > 1:
                break
            _mci(f"setaudio {ALIAS} volume to {int(volume * 10 * i / steps)}")
            time.sleep(FADE_S / steps)

    def _stop(self) -> None:
        if not self.playing:
            return
        _on, _kind, volume = self._settings()
        steps = 12
        for i in range(steps - 1, -1, -1):   # fade out
            _mci(f"setaudio {ALIAS} volume to {int(volume * 10 * i / steps)}")
            time.sleep(FADE_S / steps)
        _mci(f"stop {ALIAS}")
        _mci(f"close {ALIAS}")
        self.playing = False

    def close(self) -> None:
        self.want = False
        if self.playing:
            _mci(f"close {ALIAS}")
            self.playing = False


# ---- spoken callouts ----

def say_percent(pct: Any) -> str:
    try:
        value = float(pct)
    except (TypeError, ValueError):
        return ""
    return f"{value:.2f}".rstrip("0").rstrip(".")


class Callouts:
    PAGE_METHODS = ("callouts_test",)

    def __init__(self, app: Any) -> None:
        self.app = app
        self.waiting: list[str] = []      # said once the run is over
        self._lock = threading.Lock()
        self.voice = Worker("GDQuiet-Callouts")
        self.spoken: list[str] = []       # (the tests: what was said)

    def _on(self, what: str) -> bool:
        c = cfg(self.app, "lab_callouts_on", f"lab_callouts_{what}")
        return bool(c["lab_callouts_on"]) and bool(c[f"lab_callouts_{what}"])

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        if event == "new_best" and self._on("best"):
            pct = say_percent(params.get("percent"))
            with self._lock:
                self.waiting = [w for w in self.waiting if not w.startswith("New best")] + [f"New best, {pct} percent" if pct else "New best"]
        elif event == "goal_reached" and self._on("goal"):
            with self._lock:
                self.waiting.append("Goal reached")
        elif event == "level_complete" and self._on("complete"):
            with self._lock:
                self.waiting = []
            name = str(self.app._active_level_name or "").split(" (")[0]
            self.say(f"You beat {name}!" if name else "You beat it!")
        elif event in ("died", "level_ends", "attempt_starts"):
            with self._lock:
                said, self.waiting = self.waiting, []
            for text in said:
                self.say(text)

    def callouts_test(self) -> dict[str, Any]:
        self.say("New best, 87 percent")
        return {"ok": True}

    def say(self, text: str) -> None:
        self.spoken.append(text)
        if os.environ.get("GDQUIET_NO_SOUNDS"):
            return
        self.voice.put(lambda: self._speak(text))

    @staticmethod
    def _speak(text: str) -> None:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            voice = comtypes.client.CreateObject("SAPI.SpVoice")
            voice.Speak(text, 0)
        finally:
            comtypes.CoUninitialize()

    def close(self) -> None:
        self.voice.stop()
