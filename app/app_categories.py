"""GD Quiet: categories on the Levels tab (like "Straight fly challenges").

A level's category is saved on the level ("category"), so it syncs and backs up with
it. The list of categories (their order, and empty ones) is a setting; categories that
come in on synced levels are added to the end of it.
"""

from __future__ import annotations

import re
from typing import Any

from app_helpers import AppPart
from diagnostics import log

MAX_CATEGORIES = 40
MAX_NAME = 40
CATEGORY_FILTER = "cat:"   # levels_filter for one category: "cat:<name>"


def clean_category(name: Any) -> str:
    """A category name as typed: trimmed, single spaces, at most MAX_NAME characters."""
    if not isinstance(name, str):
        return ""
    return re.sub(r"\s+", " ", name).strip()[:MAX_NAME].strip()


def level_category(profile: Any) -> str:
    return clean_category(profile.get("category")) if isinstance(profile, dict) else ""


def categories_of(cfg: dict[str, Any]) -> list[str]:
    """Every category, in order: the saved list, then any only found on levels (A-Z)."""
    seen: set[str] = set()
    out: list[str] = []
    for name in cfg.get("level_categories") or []:
        name = clean_category(name)
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    extra = sorted(
        {level_category(p) for p in (cfg.get("level_profiles") or {}).values()} - {""},
        key=str.lower,
    )
    out.extend(name for name in extra if name.lower() not in seen)
    return out


def _same(name: str, other: str) -> bool:
    return name.lower() == other.lower()


class LevelCategoriesMixin(AppPart):
    """Make, rename and remove categories, and put levels in them."""

    def _find_category(self, name: str) -> str:
        """The saved spelling of a category (names match whatever the case), or ""."""
        name = clean_category(name)
        return next((c for c in categories_of(self.cfg) if _same(c, name)), "") if name else ""

    def add_level_category(self, name: Any) -> dict[str, Any]:
        self._clear_input_error()
        name = clean_category(name)
        if not name:
            self._footer_message = "Type a name for the category."
            return self.get_state()
        with self.cfg_lock:
            current = categories_of(self.cfg)
            if any(_same(c, name) for c in current):
                self._footer_message = f"There's already a category called {name}."
                return self.get_state()
            if len(current) >= MAX_CATEGORIES:
                self._footer_message = f"That's the most categories there can be ({MAX_CATEGORIES})."
                return self.get_state()
            self.cfg["level_categories"] = [*current, name]
        self._save_cfg()
        log().info("Level category added: %s", name)
        return self.get_state()

    def rename_level_category(self, old: Any, new: Any) -> dict[str, Any]:
        self._clear_input_error()
        new = clean_category(new)
        with self.cfg_lock:
            old = self._find_category(str(old or ""))
            if not old:
                return self.get_state()
            if not new:
                self._footer_message = "Type a name for the category."
                return self.get_state()
            current = categories_of(self.cfg)
            if any(_same(c, new) and not _same(c, old) for c in current):
                self._footer_message = f"There's already a category called {new}."
                return self.get_state()
            self.cfg["level_categories"] = [new if _same(c, old) else c for c in current]
            profiles = dict(self.cfg.get("level_profiles") or {})
            for key, profile in profiles.items():
                if _same(level_category(profile), old):
                    profiles[key] = {**profile, "category": new}
            self.cfg["level_profiles"] = profiles
            if _same(str(self.cfg.get("levels_filter") or ""), CATEGORY_FILTER + old):
                self.cfg["levels_filter"] = CATEGORY_FILTER + new
        self._save_cfg()
        log().info("Level category renamed: %s -> %s", old, new)
        return self.get_state()

    def remove_level_category(self, name: Any) -> dict[str, Any]:
        """Remove a category. Its levels stay, with no category."""
        self._clear_input_error()
        with self.cfg_lock:
            name = self._find_category(str(name or ""))
            if not name:
                return self.get_state()
            self.cfg["level_categories"] = [c for c in categories_of(self.cfg) if not _same(c, name)]
            profiles = dict(self.cfg.get("level_profiles") or {})
            moved = 0
            for key, profile in profiles.items():
                if _same(level_category(profile), name):
                    updated = dict(profile)
                    updated.pop("category", None)
                    profiles[key] = updated
                    moved += 1
            self.cfg["level_profiles"] = profiles
            if _same(str(self.cfg.get("levels_filter") or ""), CATEGORY_FILTER + name):
                self.cfg["levels_filter"] = "all"
        self._save_cfg()
        log().info("Level category removed: %s (%d levels now without one)", name, moved)
        return self.get_state()

    def set_level_category(self, keys: Any, name: Any) -> dict[str, Any]:
        """Put one level (a key) or several (a list of keys) in a category; "" for none.
        A category that doesn't exist yet is made."""
        self._clear_input_error()
        wanted = [keys] if isinstance(keys, str) else [k for k in keys or [] if isinstance(k, str)]
        name = clean_category(name)
        with self.cfg_lock:
            if name:
                found = self._find_category(name)
                if not found:
                    current = categories_of(self.cfg)
                    if len(current) >= MAX_CATEGORIES:
                        self._footer_message = f"That's the most categories there can be ({MAX_CATEGORIES})."
                        return self.get_state()
                    self.cfg["level_categories"] = [*current, name]
                    found = name
                name = found
            profiles = dict(self.cfg.get("level_profiles") or {})
            changed = 0
            for key in wanted:
                profile = profiles.get(key)
                if not isinstance(profile, dict):
                    continue
                updated = dict(profile)
                if name:
                    updated["category"] = name
                else:
                    updated.pop("category", None)
                if updated != profile:
                    profiles[key] = updated
                    changed += 1
            if not changed:
                return self.get_state()
            self.cfg["level_profiles"] = profiles
        self._save_cfg()
        log().info("%d level%s moved to %s", changed, "" if changed == 1 else "s", name or "(no category)")
        return self.get_state()
