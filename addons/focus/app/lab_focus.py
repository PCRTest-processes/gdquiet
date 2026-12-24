"""The Focus sound add-on: while GD Quiet mutes your music, a soft brown noise, rain or white
noise plays instead (sudden silence is jarring), made on this PC (no files to download),
fading in and out. It plays through Windows' media player part (MCI), on its own worker
thread."""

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
from addon_kit import Worker, cfg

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
    PAGE_METHODS = ("state", "focus_test")

    def __init__(self, app: Any, worker: Worker) -> None:
        self.app = app
        self.worker = worker
        self.playing = False
        self.testing = False       # "Listen" is playing it for a moment
        self.want = False          # should it be playing (decided here, done by the worker)

    def _settings(self) -> tuple[bool, str, int]:
        c = cfg(self.app, "lab_focus_on", "lab_focus_sound", "lab_focus_volume")
        volume = c["lab_focus_volume"]
        kind = c["lab_focus_sound"] if c["lab_focus_sound"] in SOUNDS else "brown"
        return bool(c["lab_focus_on"]), kind, max(0, min(100, int(35 if volume is None else volume)))

    def state(self) -> dict[str, Any]:
        return {"playing": self.playing}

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
        wanted = self.want or self.testing
        if wanted and not self.playing:
            self._start(kind, volume)
        elif not wanted and self.playing:
            self._stop()

    def tick(self) -> None:
        if self.want and not self._settings()[0]:   # (switched off while it plays)
            self.on_mute(False)

    def focus_test(self) -> dict[str, Any]:
        def listen() -> None:
            self.testing = True
            try:
                self._apply()
                time.sleep(3.0)
            finally:
                self.testing = False
            self._apply()   # (playing on only if it's wanted now: an unmute can have come meanwhile)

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
            if not (self.want or self.testing) and i > 1:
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
        self.want = self.testing = False
        if self.playing:
            _mci(f"close {ALIAS}")
            self.playing = False


DEFAULTS: dict[str, Any] = {"lab_focus_on": False, "lab_focus_sound": "brown", "lab_focus_volume": 35}
CHOICES = {"lab_focus_sound": SOUNDS}
PROFILE_KEYS = ("lab_focus_on",)


def make(app: Any) -> Focus:
    return Focus(app, Worker("GDQuiet-Focus"))
