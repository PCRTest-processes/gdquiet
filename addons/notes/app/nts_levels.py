"""The Level notes add-on: your own notes for each level (the hard parts, which start positions to
practice from, what to fix), shown on its tab and on the Levels tab, and, if you like, as a
reminder when you open the level. Kept on this PC, in GD Quiet's settings folder."""

from __future__ import annotations

import threading
from typing import Any

from addon_kit import cfg, data_file, load_json, save_json

MAX_NOTE = 2000


def tell(app: Any, text: str, *args: Any, **how: Any) -> None:
    """To whoever plays: GD Quiet's own message window, in your language. (Before 8.8.5 there was only the
    OBS overlay for that.)"""
    if hasattr(app, "tell_player"):
        app.tell_player(text, *args, **how)
        return
    for i, arg in enumerate(args):
        text = text.replace("{" + str(i) + "}", str(arg))
    app._raise_alert(text)


class Notes:
    PAGE_METHODS = ("state", "notes_save")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.path = data_file(app, "notes")
        raw = load_json(self.path, {})
        self.notes: dict[str, str] = {str(k): str(v)[:MAX_NOTE] for k, v in raw.items() if isinstance(v, str) and v.strip()}
        self._lock = threading.Lock()

    def _levels(self) -> list[dict[str, Any]]:
        try:
            return [{"key": lv["key"], "name": lv["name"]} for lv in self.app._levels_state(self.app._snapshot_cfg())]
        except Exception:
            return []

    def notes_save(self, key: Any, text: Any) -> dict[str, Any]:
        k = str(key or "")[:200]
        if not k:
            return self.state()
        t = str(text or "").replace("\r\n", "\n").strip()[:MAX_NOTE]
        with self._lock:
            if t:
                self.notes[k] = t
            else:
                self.notes.pop(k, None)
            save_json(self.path, self.notes)
        return self.state()

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        if event == "level_moved":   # (the level got its ID: its note goes with it)
            with self._lock:
                note = self.notes.pop(str(params.get("from")), "")
                if note:
                    there = self.notes.get(str(params.get("to")), "")
                    self.notes[str(params.get("to"))] = f"{note}\n{there}".strip()[:MAX_NOTE]
                    save_json(self.path, self.notes)
            return
        if event != "level_starts" or not cfg(self.app, "nts_remind")["nts_remind"]:
            return
        key = str(getattr(self.app, "_active_level_key", "") or "")
        note = self.notes.get(key, "")
        if note:
            first = note.split("\n", 1)[0][:140]
            tell(self.app, "Your notes: {0}", first, quick=True, overlay=False)   # (yours: not for viewers)

    def state(self) -> dict[str, Any]:
        with self._lock:
            notes = dict(self.notes)
        return {"notes": notes, "levels": self._levels(), "current": str(getattr(self.app, "_active_level_key", "") or "")}


DEFAULTS: dict[str, Any] = {"nts_remind": True}


def make(app: Any) -> Notes:
    return Notes(app)
