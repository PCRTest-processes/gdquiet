"""The "Make GD Quiet yours" window (app-features.js): what tabs to show (simple, picked
sections, or everything), light or dark, and the tabs marked Beta shown or not (only
that: beta updates are their own setting, Settings > Beta updates). It's shown, and stays
until it's answered, the first time GD Quiet opens after the update that added it (for
everyone, new and old), unless it was answered before: on this PC, or with the Discord
account on another PC (the answer is kept with the account too, see auth.save_account_data).

Everything it sets can be changed later in Settings (Sidebar, Look): it only hides tabs,
and hidden tabs keep working.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import threading
from typing import Any

from app_helpers import AppPart
from diagnostics import log

ACCOUNT_KEY = "gdquiet_features"
LAYOUTS = ("simple", "custom", "everything")

# The tabs each section shows. Always there: Overview, Apps to mute (and its Audio
# mixer), how GD Quiet reads the % (Screen capture, Game memory) and Settings.
FEATURE_SECTIONS: dict[str, tuple[str, ...]] = {
    "discord": ("deafen",),
    "levels": ("levels", "startpos", "practice", "goals", "platformer"),
    "heart": ("heart",),
    "rules": ("rules",),
    "performance": ("processing",),
    "obs": ("obs",),
    "tracker": ("tracker",),
}
# Tabs marked Beta (hidden when beta features are turned down).
BETA_TABS = ("headphones", "lab", "startpos")


def tabs_to_hide(layout: str, sections: list[str], beta: bool) -> list[str]:
    if layout == "everything":
        shown = set(FEATURE_SECTIONS)
    elif layout == "custom":
        shown = {s for s in sections if s in FEATURE_SECTIONS}
    else:
        shown = set()
    hidden = {tab for section, tabs in FEATURE_SECTIONS.items() if section not in shown for tab in tabs}
    if not beta:
        hidden |= set(BETA_TABS)
    return sorted(hidden)


def clean_choices(raw: Any) -> dict[str, Any] | None:
    """The answer, checked (None if it isn't a whole answer)."""
    if not isinstance(raw, dict):
        return None
    layout = raw.get("layout")
    theme = raw.get("theme")
    beta = raw.get("beta")
    if layout not in LAYOUTS or theme not in ("dark", "light", "system") or not isinstance(beta, bool):
        return None
    sections = raw.get("sections") if isinstance(raw.get("sections"), list) else []
    sections = sorted({s for s in sections if isinstance(s, str) and s in FEATURE_SECTIONS})
    return {"layout": layout, "sections": sections if layout == "custom" else [], "theme": theme, "beta": beta}


class FeaturesMixin(AppPart):
    # The account last looked at for an answer made on another PC (once per sign-in), and
    # what that found: (user, read, answer), until it's acted on.
    _features_checked_for = ""
    _features_account: tuple[str, bool, dict[str, Any] | None] | None = None

    def _apply_features(self, choices: dict[str, Any]) -> None:
        # ("Beta features" only shows or hides the tabs marked Beta: beta updates are their
        # own setting, Settings > Beta updates, never changed here.)
        with self.cfg_lock:
            self.cfg["hidden_tabs"] = tabs_to_hide(choices["layout"], choices["sections"], choices["beta"])
            # (Practice and Goals show under Levels only with the expanded tabs.)
            self.cfg["ui_tabs"] = "ultimate" if (choices["layout"] == "everything" or "levels" in choices["sections"]) else "default"
            self.cfg["theme"] = choices["theme"]
            self.cfg["feature_layout"] = choices["layout"]
            self.cfg["feature_sections"] = list(choices["sections"])
            self.cfg["features_picked"] = True
        self._save_cfg()
        log().info("Make GD Quiet yours: %s, %d sections, %s, beta %s", choices["layout"], len(choices["sections"]),
                   choices["theme"], "on" if choices["beta"] else "off")

    def save_feature_choices(self, raw: Any) -> dict[str, Any]:
        """The window's Done: apply it, keep it on this PC, and with the account if signed in."""
        choices = clean_choices(raw)
        if choices is None:
            self._footer_message = "Pick an answer for each question first."
            return self.get_state()
        self._apply_features(choices)
        if self.auth.signed_in:
            self._features_to_account(choices)
        return self.get_state()

    def _features_to_account(self, choices: dict[str, Any]) -> None:
        """Keep the answer with the Discord account, in the background (quietly: it's
        kept on this PC either way)."""
        threading.Thread(target=self.auth.save_account_data, args=(ACCOUNT_KEY, choices), daemon=True,
                         name="GDQuiet-Features").start()

    def _features_check_account(self, user: str) -> None:
        """In the background: what the account has saved now (another PC may have answered)."""
        read, value = self.auth.fetch_account_data(ACCOUNT_KEY)
        self._features_account = (user, read, clean_choices(value) if read else None)

    def _features_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """For the page; also picks up an answer made on another PC once signed in."""
        picked = bool(cfg.get("features_picked", False))
        user = self.auth.user_id() or ""
        if user and user != self._features_checked_for:
            self._features_checked_for = user   # (asked once per sign-in, in the background)
            self._features_account = None
            threading.Thread(target=self._features_check_account, args=(user,), daemon=True,
                             name="GDQuiet-Features").start()
        got = self._features_account
        if got is not None and got[0] == user:
            self._features_account = None   # (acted on once)
            _user, read, saved = got
            if not picked and saved is not None:
                self._apply_features(saved)   # answered on another PC: not asked again here
                picked = True
            elif picked and read and saved is None:
                # Answered here before signing in, and the account has nothing yet: keep it there too
                # (never over an answer the account already has).
                mine = clean_choices({"layout": cfg.get("feature_layout"), "sections": cfg.get("feature_sections"),
                                      "theme": cfg.get("theme"),
                                      "beta": not any(t in (cfg.get("hidden_tabs") or []) for t in BETA_TABS)})
                if mine is not None:
                    self._features_to_account(mine)
        return {"picked": picked, "can_sign_in": bool(self.auth.configured) and not user}
