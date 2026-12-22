"""The app's side of beta add-ons (addons.py): starting the add-on in use, and the hooks it
plugs into (its tab on the page, calls from its page, muting, rules).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

from typing import Any

import addons
from app_helpers import AppPart
from diagnostics import log

MAX_CALL_ARGS = 8


class AddonsMixin(AppPart):
    _addon_parts: dict[str, Any] = {}

    def _addons_init(self) -> None:
        """Called once from GDQuietWebApp.__init__ (after addons.prepare and the settings)."""
        self._addon_parts = {}
        for entry in addons.loaded:
            with self.cfg_lock:   # (its settings, with their defaults where they're missing)
                for key, value in (getattr(entry["module"], "DEFAULTS", None) or {}).items():
                    self.cfg.setdefault(key, value)
            make = getattr(entry["module"], "make", None)
            try:
                self._addon_parts[entry["id"]] = make(self) if callable(make) else None
                log().info("Beta add-on %s %s in use", entry["id"], entry["version"])
            except Exception as exc:   # never stop GD Quiet starting
                log().exception("Beta add-on %s couldn't start", entry["id"])
                addons.problem = f"The beta add-on couldn't start: {exc}"

    def get_addons(self) -> dict[str, Any]:
        """The page: each add-on's tab (its HTML, styles and scripts)."""
        return {"addons": [addons.page_parts(e) for e in addons.loaded if e["id"] in self._addon_parts],
                "problem": addons.problem}

    def addon_call(self, addon_id: Any, method: Any, args: Any = None) -> Any:
        """A call from an add-on's page script to its part of the app (only the names it lists
        in PAGE_METHODS)."""
        part = self._addon_parts.get(addon_id) if isinstance(addon_id, str) else None
        if part is None or not isinstance(method, str) or method not in getattr(part, "PAGE_METHODS", ()):
            return {"error": "That isn't something the beta add-on does."}
        call_args = list(args) if isinstance(args, (list, tuple)) else []
        return getattr(part, method)(*call_args[:MAX_CALL_ARGS])

    def _addons_on_mute(self, muted: bool) -> None:
        for addon_id, part in self._addon_parts.items():
            hook = getattr(part, "on_mute", None)
            if callable(hook):
                try:
                    hook(muted)
                except Exception:
                    log().exception("Beta add-on %s: on_mute failed", addon_id)

    def _addons_event(self, event: str, params: dict[str, Any]) -> None:
        """Something happened (what rules get, and "clip_saved"): tell the add-on. Never
        raises (it's called from the reading thread)."""
        for addon_id, part in self._addon_parts.items():
            hook = getattr(part, "on_event", None)
            if callable(hook):
                try:
                    hook(event, dict(params))
                except Exception:
                    log().exception("Beta add-on %s: on_event(%s) failed", addon_id, event)

    def _addon_rule_action(self, kind: str, action: dict[str, Any], values: dict[str, Any]) -> str | None:
        """A rule's action that a beta add-on added (None: not one of theirs)."""
        for part in self._addon_parts.values():
            hook = getattr(part, "rule_action", None)
            if callable(hook):
                done = hook(kind, action, values)
                if done is not None:
                    return str(done)
        return None

    def _addons_close(self) -> None:
        for addon_id, part in self._addon_parts.items():
            hook = getattr(part, "close", None)
            if callable(hook):
                try:
                    hook()
                except Exception:
                    log().exception("Beta add-on %s: close failed", addon_id)
