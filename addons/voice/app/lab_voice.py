"""The Voice commands add-on: say "quiet mute", "quiet unmute", "quiet pause", "quiet resume"
or "quiet clip" and GD Quiet does it (only GD Quiet: nothing is sent to the game). It uses
Windows' own speech recognition on this PC, listening only for those phrases (the word
"quiet" first, so talking to friends doesn't set it off), and only acts when it's sure.

Windows needs to let desktop apps use the microphone (Settings > Privacy & security >
Microphone), and a speech language installed (Settings > Time & language > Speech)."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from diagnostics import log
from addon_kit import cfg

PHRASES = {
    "quiet mute": "mute",
    "quiet unmute": "unmute",
    "quiet pause": "pause",
    "quiet resume": "resume",
    "quiet clip": "clip",
    "quiet clip that": "clip",
}
SURE = (0, 1)   # SpeechRecognitionConfidence: High, Medium (Low and Rejected are ignored)


def action_for(text: str, confidence: int) -> str | None:
    """What a heard phrase does (None: not one, or not sure enough)."""
    if confidence not in SURE:
        return None
    return PHRASES.get(" ".join(str(text or "").lower().replace(",", " ").split()))


class Voice:
    PAGE_METHODS = ("state",)

    def __init__(self, app: Any) -> None:
        self.app = app
        self.status = "off"         # off | starting | listening | error
        self.message = ""
        self.heard = ""
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._gave_up = False   # (couldn't start: tried again only after it's turned off and on)

    def state(self) -> dict[str, Any]:
        return {"status": self.status, "message": self.message, "heard": self.heard, "phrases": sorted(PHRASES)}

    def sync(self) -> None:
        on = bool(cfg(self.app, "lab_voice_on")["lab_voice_on"])
        if not on:
            self._gave_up = False
        running = self._thread is not None and self._thread.is_alive()
        if on and not running and not self._gave_up:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="GDQuiet-Voice")
            self._thread.start()
        elif not on and running:
            self.close()

    def heard_phrase(self, text: str, confidence: int) -> None:
        action = action_for(text, confidence)
        if action is None:
            return
        self.heard = text
        worked, message = self.app._deck_do(action, "")   # (the same actions as the Stream Deck links)
        self.message = message or ""
        log().info("Voice: %s -> %s", text, action)

    def _run(self) -> None:
        self.status = "starting"
        loop = asyncio.new_event_loop()
        self._loop = loop
        try:
            loop.run_until_complete(self._listen())
        except Exception as exc:
            self.status, self.message = "error", f"Voice commands couldn't start: {exc}"
            self._gave_up = True
            log().info("Voice: %s", exc)
        finally:
            loop.close()
            self._loop = None
            if self.status != "error":
                self.status = "off"

    async def _listen(self) -> None:
        from winrt.windows.media.speechrecognition import SpeechRecognitionListConstraint, SpeechRecognizer

        recognizer = SpeechRecognizer()
        recognizer.constraints.append(SpeechRecognitionListConstraint(list(PHRASES)))
        compiled = await recognizer.compile_constraints_async()
        if int(compiled.status) != 0:
            raise RuntimeError("Windows couldn't set up the phrases (is a speech language installed?)")
        session = recognizer.continuous_recognition_session
        session.add_result_generated(lambda _s, args: self.heard_phrase(args.result.text, int(args.result.confidence)))
        await session.start_async()
        self.status, self.message = "listening", "Listening for \"quiet ...\"."
        while not self._stop.is_set():
            await asyncio.sleep(0.25)
        try:
            await session.stop_async()
        except Exception:
            pass
        recognizer.close()

    def tick(self) -> None:
        self.sync()

    def close(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3)


DEFAULTS: dict[str, Any] = {"lab_voice_on": False}


def make(app: Any) -> Voice:
    return Voice(app)
