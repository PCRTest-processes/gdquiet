"""GD Quiet: categories on the Levels tab (like "Straight fly challenges").

A level's category is saved on the level ("category"), so it syncs and backs up with
it. The list of categories (their order, and empty ones) is a setting; categories that
come in on synced levels are added to the end of it.
"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any, Iterable

from app_helpers import AppPart
from diagnostics import log
from profiles import apply_level_profile, profile_enabled, profile_threshold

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


def category_settings(cfg: dict[str, Any], name: str) -> dict[str, Any]:
    """A category's own % and apps ({} when it has none). Names match whatever the case."""
    if not name:
        return {}
    table = cfg.get("level_category_settings") or {}
    if not isinstance(table, dict):
        return {}
    found = next((v for k, v in table.items() if isinstance(k, str) and _same(k, name)), None)
    return found if isinstance(found, dict) else {}


def _setting_pct(settings: dict[str, Any]) -> float | None:
    value = settings.get("mute_at_percent")
    try:
        pct = None if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        return None
    return pct if pct is not None and 0.0 <= pct <= 100.0 else None


def effective_profile(cfg: dict[str, Any], profile: Any) -> Any:
    """A level with its category's % and apps filled in where it has none of its own."""
    if not isinstance(profile, dict):
        return profile
    settings = category_settings(cfg, level_category(profile))
    if not settings:
        return profile
    merged = dict(profile)
    pct = _setting_pct(settings)
    if profile_threshold(profile) is None and pct is not None:
        merged["mute_at_percent"] = pct
    apps = settings.get("selected_apps")
    if not isinstance(profile.get("selected_apps"), list) and isinstance(apps, list):
        merged["selected_apps"] = [a for a in apps if isinstance(a, str)]
    return merged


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

    def move_level_category(self, name: Any, step: Any) -> dict[str, Any]:
        """Move a category one place up (`step` < 0) or down, so its section shows above or
        below its neighbour on the Levels tab."""
        self._clear_input_error()
        with self.cfg_lock:
            name = self._find_category(str(name or ""))
            current = categories_of(self.cfg)
            if not name:
                return self.get_state()
            i = next(k for k, c in enumerate(current) if _same(c, name))
            try:
                j = i + (-1 if float(step) < 0 else 1)
            except (TypeError, ValueError):
                return self.get_state()
            if not 0 <= j < len(current):
                return self.get_state()
            current[i], current[j] = current[j], current[i]
            self.cfg["level_categories"] = current
        self._save_cfg()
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
            table = {k: v for k, v in (self.cfg.get("level_category_settings") or {}).items() if not _same(k, old)}
            settings = category_settings(self.cfg, old)
            if settings:
                table[new] = settings
            self.cfg["level_category_settings"] = table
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
            # For Undo: where it was, its settings and its levels.
            index = next(i for i, c in enumerate(categories_of(self.cfg)) if _same(c, name))
            saved_settings = dict(category_settings(self.cfg, name))
            members = [k for k, p in (self.cfg.get("level_profiles") or {}).items() if _same(level_category(p), name)]
            self.cfg["level_categories"] = [c for c in categories_of(self.cfg) if not _same(c, name)]
            self.cfg["level_category_settings"] = {
                k: v for k, v in (self.cfg.get("level_category_settings") or {}).items() if not _same(k, name)
            }
            profiles = dict(self.cfg.get("level_profiles") or {})
            moved = 0
            for key, profile in profiles.items():
                if _same(level_category(profile), name):
                    updated = dict(profile)
                    updated.pop("category", None)
                    profiles[key] = updated
                    moved += 1
            self.cfg["level_profiles"] = profiles
            filter_before = str(self.cfg.get("levels_filter") or "")
            if _same(filter_before, CATEGORY_FILTER + name):
                self.cfg["levels_filter"] = "all"
            self._reapply_active_level(keys=members)
        self._save_cfg()
        log().info("Level category removed: %s (%d levels now without one)", name, moved)

        def restore() -> bool:
            current = categories_of(self.cfg)
            if any(_same(c, name) for c in current) or len(current) >= MAX_CATEGORIES:
                return False   # made again meanwhile, or no room for it now
            current.insert(min(index, len(current)), name)
            self.cfg["level_categories"] = current
            if saved_settings:
                table = dict(self.cfg.get("level_category_settings") or {})
                table[name] = saved_settings
                self.cfg["level_category_settings"] = table
            profiles = dict(self.cfg.get("level_profiles") or {})
            for key in members:
                profile = profiles.get(key)
                if isinstance(profile, dict) and not level_category(profile):
                    profiles[key] = {**profile, "category": name}
            self.cfg["level_profiles"] = profiles
            if self.cfg.get("levels_filter") == "all" and filter_before.startswith(CATEGORY_FILTER):
                self.cfg["levels_filter"] = filter_before   # (it was showing this category)
            self._reapply_active_level(keys=members)
            return True

        self._remember_undo(f"Removed the category {name}", restore)
        return self.get_state()

    def set_level_category(self, keys: Any, name: Any) -> dict[str, Any]:
        """Put one level (a key) or several (a list of keys) in a category; "" for none.
        A category that doesn't exist yet is made."""
        self._clear_input_error()
        wanted = [keys] if isinstance(keys, str) else [k for k in keys or [] if isinstance(k, str)]
        name = clean_category(name)
        created = ""   # a category this move made (Undo takes it away again if it's empty)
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
                    created = name
                name = found
            profiles = dict(self.cfg.get("level_profiles") or {})
            changed = 0
            before: dict[str, dict[str, Any]] = {}   # for Undo: each moved level's category and on/off
            for key in wanted:
                profile = profiles.get(key)
                if not isinstance(profile, dict):
                    continue
                updated = dict(profile)
                if name:
                    updated["category"] = name
                    if self._category_switches_on(updated):
                        updated["enabled"] = True
                else:
                    updated.pop("category", None)
                if updated != profile:
                    before[key] = {f: profile[f] for f in ("category", "enabled") if f in profile}
                    profiles[key] = updated
                    changed += 1
            if not changed:
                return self.get_state()
            self.cfg["level_profiles"] = profiles
            self._reapply_active_level(keys=before)
        self._save_cfg()
        log().info("%d level%s moved to %s", changed, "" if changed == 1 else "s", name or "(no category)")

        def restore() -> bool:
            profiles = dict(self.cfg.get("level_profiles") or {})
            for key, was in before.items():
                profile = profiles.get(key)
                if not isinstance(profile, dict):
                    continue
                updated = {k: v for k, v in profile.items() if k not in ("category", "enabled")}
                updated.update(was)
                profiles[key] = updated
            self.cfg["level_profiles"] = profiles
            # The category this move made, if nothing's in it now (not one made since).
            if created and not any(_same(level_category(p), created) for p in profiles.values() if isinstance(p, dict)):
                self.cfg["level_categories"] = [c for c in categories_of(self.cfg) if not _same(c, created)]
            self._reapply_active_level(keys=before)
            return True

        if name:
            text = f"Moved 1 level to {name}" if changed == 1 else f"Moved {changed} levels to {name}"
        else:
            text = "Took 1 level out of its category" if changed == 1 else f"Took {changed} levels out of their category"
        self._remember_undo(text, restore)
        return self.get_state()

    def _category_switches_on(self, profile: dict[str, Any]) -> bool:
        """A switched-off level with no % of its own, in a category with a %: like giving a
        level a %, that switches it on (auto-added levels start switched off with none)."""
        return (
            not profile_enabled(profile)
            and profile_threshold(profile) is None
            and _setting_pct(category_settings(self.cfg, level_category(profile))) is not None
        )

    def _reapply_active_level(self, keys: Iterable[str] = (), category: str = "") -> None:
        """Levels (`keys`) changed category, or a `category`'s settings changed: if the
        level being played is one of them, use what applies to it now. It starts from the
        overall % and apps, so a category's that no longer apply don't stay. Watching
        isn't switched on (only giving a level its own % does that).
        Must be called with cfg_lock held."""
        key = self._active_level_key
        profile = (self.cfg.get("level_profiles") or {}).get(key) if key else None
        if not isinstance(profile, dict):
            return
        if key not in set(keys) and not (category and _same(level_category(profile), category)):
            return
        if self._overall_settings is not None:
            for setting, value in self._overall_settings.items():
                self.cfg[setting] = deepcopy(value)
        if profile_enabled(profile):
            self._remember_overall_settings()
            self.cfg.update(apply_level_profile(self.cfg, effective_profile(self.cfg, profile)))

    def set_level_category_settings(self, name: Any, pct: Any = None, apps: Any = None, which: str = "pct") -> dict[str, Any]:
        """A category's % (`which`="pct": a number, or "" for none) or apps ("apps": a list,
        or None for none). Levels in it use these when they don't have their own."""
        self._clear_input_error()
        with self.cfg_lock:
            name = self._find_category(str(name or ""))
            if not name:
                return self.get_state()
            settings = dict(category_settings(self.cfg, name))
            if which == "pct":
                if pct is None or str(pct).strip() == "":
                    settings.pop("mute_at_percent", None)
                else:
                    try:
                        value = float(str(pct).strip().rstrip("%"))
                    except ValueError:
                        value = float("nan")
                    if not 0.0 <= value <= 100.0:   # also NaN
                        self._footer_message = "That needs to be a number."
                        return self.get_state()
                    settings["mute_at_percent"] = round(value, 3)
            elif which == "apps":
                if isinstance(apps, list):
                    settings["selected_apps"] = sorted({str(a).strip().lower() for a in apps if isinstance(a, str) and a.strip()})[:200]
                else:
                    settings.pop("selected_apps", None)
            else:
                return self.get_state()
            table = {k: v for k, v in (self.cfg.get("level_category_settings") or {}).items() if not _same(k, name)}
            if settings:
                table[name] = settings
            self.cfg["level_category_settings"] = table
            profiles = dict(self.cfg.get("level_profiles") or {})
            switched = 0
            for key, profile in profiles.items():
                if isinstance(profile, dict) and _same(level_category(profile), name) and self._category_switches_on(profile):
                    profiles[key] = {**profile, "enabled": True}
                    switched += 1
            if switched:
                self.cfg["level_profiles"] = profiles
            self._reapply_active_level(category=name)
        self._save_cfg()
        log().info("Category %s settings: %s (%d levels switched on)", name, settings, switched)
        return self.get_state()
