"""GD Quiet's sounds: the short chimes it plays and the test tone for the recording check."""

from __future__ import annotations

import math
import os
import struct
import wave
from pathlib import Path


def _write_test_tone(path: Path, seconds: float = 1.6, freq: float = 440.0, amplitude: float = 0.15) -> None:
    rate = 44100
    total = int(rate * seconds)
    frames = bytearray()
    for i in range(total):
        fade = min(1.0, i / 2000, (total - i) / 2000)
        frames += struct.pack("<h", int(32767 * amplitude * fade * math.sin(2 * math.pi * freq * i / rate)))
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))


_CHIMES = {
    # GD Quiet's own sounds: two short soft notes. Windows' "Asterisk" / "Default
    # Beep" (MessageBeep) played before, and on many PCs those are its error sounds.
    "best": (784.0, 1175.0),    # up: a new best or a level completed
    "mute": (659.0, 523.0),     # down: apps muted (Play sound chime on audio change)
    "unmute": (523.0, 659.0),   # up: audio back
}


def _write_chime(path: Path, notes: tuple[float, float], amplitude: float = 0.12) -> None:
    rate, note_s = 44100, 0.11
    frames = bytearray()
    for freq in notes:
        total = int(rate * note_s)
        for i in range(total):
            # Quick fade in, longer fade out: a soft "ding", no clicks.
            env = min(1.0, i / 300) * (1.0 - i / total) ** 1.5
            frames += struct.pack("<h", int(32767 * amplitude * env * math.sin(2 * math.pi * freq * i / rate)))
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))


def play_chime(kind: str) -> None:
    """Play one of GD Quiet's chimes without waiting. Never Windows' error sound:
    with SND_NODEFAULT a missing file plays nothing instead of the default beep."""
    notes = _CHIMES.get(kind)
    if notes is None or os.environ.get("GDQUIET_NO_SOUNDS"):
        return   # (the tests: no sounds on the developer's PC)
    try:
        import tempfile
        import winsound

        path = Path(tempfile.gettempdir()) / f"gdquiet_chime_{kind}.wav"
        if not path.is_file():
            _write_chime(path, notes)
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:
        pass
