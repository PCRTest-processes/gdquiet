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


def _write_chime(path: Path, notes: tuple[float, ...], amplitude: float = 0.12, note_s: float = 0.11) -> None:
    rate = 44100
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


SOUND_KINDS = ("best", "mute", "unmute")
MAX_SOUND_BYTES = 10 * 1024 * 1024


def wav_problem(path: Path) -> str:
    """Why `path` can't be one of GD Quiet's sounds, or "" if it can. Windows plays plain
    (PCM) .wav files only, so an MP3 renamed to .wav, or a compressed WAV, is refused."""
    try:
        size = path.stat().st_size
    except OSError:
        return "That file couldn't be opened."
    if path.suffix.lower() != ".wav":
        return "Pick a .wav file (Windows plays sounds from .wav files only)."
    if size > MAX_SOUND_BYTES:
        return "That sound is too big (10 MB at most): a short clip works best."
    try:
        with wave.open(str(path), "rb") as wav:
            if wav.getnframes() <= 0 or wav.getcomptype() != "NONE":
                return "That .wav can't be played by Windows (it's empty or compressed)."
    except (wave.Error, EOFError, OSError):
        return "That isn't a .wav file Windows can play (try saving it again as 16-bit PCM WAV)."
    return ""


def play_chime(kind: str, custom: Path | None = None) -> None:
    """Play one of GD Quiet's chimes, or the player's own sound for it (`custom`, already
    checked), without waiting. Never Windows' error sound: with SND_NODEFAULT a missing
    file plays nothing instead of the default beep."""
    notes = _CHIMES.get(kind)
    if notes is None or os.environ.get("GDQUIET_NO_SOUNDS"):
        return   # (the tests: no sounds on the developer's PC)
    try:
        import tempfile
        import winsound

        if custom is not None and custom.is_file():
            path = custom
        else:
            path = Path(tempfile.gettempdir()) / f"gdquiet_chime_{kind}.wav"
            if not path.is_file():
                _write_chime(path, notes)
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:
        pass
