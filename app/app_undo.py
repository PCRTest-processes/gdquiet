"""GD Quiet: "Undo" for the last change on the Levels tab that's hard to put back by
hand: removing a level, removing a category, or moving levels between categories.

The page shows an Undo button for UNDO_S seconds. Only the latest change can be undone,
and only what it changed is put back (a level you played meanwhile keeps its new stats).
"""

from __future__ import annotations

import time
from typing import Any, Callable

from app_helpers import AppPart
from diagnostics import log

UNDO_S = 30.0


class UndoMixin(AppPart):
    _undo: dict[str, Any] | None = None
    _undo_ids = 0

    def _remember_undo(self, text: str, restore: Callable[[], bool]) -> None:
        """`restore` runs with cfg_lock held and returns False if there was nothing to put back."""
        self._undo_ids += 1
        self._undo = {"id": self._undo_ids, "text": text, "at": time.monotonic(), "restore": restore}

    def _undo_state(self) -> dict[str, Any] | None:
        undo = self._undo
        if not undo or time.monotonic() - undo["at"] > UNDO_S:
            return None
        return {"id": undo["id"], "text": undo["text"]}

    def undo_last(self, undo_id: Any) -> dict[str, Any]:
        undo = self._undo
        if not undo or str(undo["id"]) != str(undo_id) or time.monotonic() - undo["at"] > UNDO_S:
            self._footer_message = "Too late to undo that."
            return self.get_state()
        self._undo = None
        with self.cfg_lock:
            done = bool(undo["restore"]())
        if done:
            self._save_cfg()
            self._footer_message = f"Undone: {undo['text']}"
            log().info("Undone: %s", undo["text"])
        else:
            self._footer_message = "Nothing to undo: it was already changed back."
        return self.get_state()
