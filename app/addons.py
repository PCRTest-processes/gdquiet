"""Beta add-ons: a beta feature (now the Headphones tab) that works on every stable version.

The stable app has these hooks; an add-on only brings its own files and plugs into them.
It never replaces a file of the app, so it keeps working when the stable app updates
underneath it. It's downloaded with beta updates on (app_betas.py) and laid over the app
by beta_overlay.py (kind "addon"): its Python files become importable, and its page files
go in ui/addons/<id>/ of the page.

An add-on's beta.json says, besides its files:
  "kind": "addon", "format": 2, "hooks": HOOKS (the version of these hooks it was made
  for: a stable with other hooks starts without it), "id", "version" (its own, 1.0.0 and
  up), "entry" (its Python module), "tabs" ([{"nav", "view", "nav_after"}]: its tabs' page
  parts, files in ui/addons/<id>/, and the sidebar tab each goes after; hooks 1 had one,
  as "nav", "view" and "nav_after"), "css", "js" (in load order).

Its entry module may have (all optional):
  DEFAULTS        settings it adds, with their defaults (merged into config.DEFAULT_CONFIG
                  before the settings are loaded)
  CHOICES         {setting: allowed values} (set_setting refuses anything else)
  PROFILE_KEYS    settings kept in setup profiles
  PAGE_NEVER_SETS settings only the add-on changes (never as a plain setting from the page)
  THIS_PC_KEYS    settings kept on this PC only (not in backups or the online backup)
  RULE_ACTIONS    {id: (label, [(param, kind, label)])}: actions for rules (kind "choice":
                  RULE_CHOICES[id][param] is [(value, label)])
  make(app)       its part of the app: an object that may have
                    PAGE_METHODS: names the page may call (addon_call)
                    on_mute(muted), on_event(event, params) (what rules get: "new_best",
                    "died", "level_complete", "attempt_starts", ..., and "clip_saved"),
                    rule_action(kind, action, values) -> str, close()

Methods of GDQuietWebApp for these hooks are in app_addons.py."""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
from typing import Any

HOOKS = 2   # 2 (8.4.7): on_event, several tabs, THIS_PC_KEYS, the Levels tab's row details
FORMAT = 2
DEV_DIR_ENV = "GDQUIET_ADDON_DIR"   # (running from source, or a test: an add-on's source folder)

# Filled in by prepare(): what the loaded add-ons add.
loaded: list[dict[str, Any]] = []      # [{"id", "version", "manifest", "module", "folder"}]
choices: dict[str, tuple[Any, ...]] = {}
page_never_sets: set[str] = set()
rule_choices: dict[str, dict[str, list[tuple[str, str]]]] = {}
problem = ""                           # why an add-on in place couldn't load
_added: dict[str, Any] = {"defaults": [], "actions": [], "profile": ()}   # (what reset() takes back out)


def _source_manifest(folder: Path) -> dict[str, Any] | None:
    """An add-on's source folder (addons/<id>: addon.json, app/, ui/), as a manifest."""
    try:
        data = json.loads((folder / "addon.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def active() -> list[tuple[Path, dict[str, Any], Path]]:
    """[(folder, manifest, page folder)] of the add-on in use: the one beta_overlay put in
    place, or (from source) the one GDQUIET_ADDON_DIR points at."""
    import beta_overlay

    out = []
    st = beta_overlay.state
    if st.get("active") and st.get("kind") == "addon" and st.get("folder"):
        folder = Path(st["folder"])
        manifest = beta_overlay.read_manifest(folder) or {}
        out.append((folder, manifest, folder / "ui" / "addons" / str(manifest.get("id") or "")))
    dev = os.environ.get(DEV_DIR_ENV)
    if dev and not out:
        folder = Path(dev)
        manifest = _source_manifest(folder)
        if manifest and manifest.get("hooks") == HOOKS:
            import sys

            if str(folder / "app") not in sys.path:
                sys.path.insert(0, str(folder / "app"))
            out.append((folder, manifest, folder / "ui"))
    return out


def prepare() -> list[dict[str, Any]]:
    """Import the add-ons in use and merge what they add (before the settings load).
    Never raises: an add-on that can't load is left out (and said why in .problem)."""
    global problem
    if loaded:
        return loaded
    import backup
    import config
    import rules
    import setup_profiles

    for folder, manifest, ui in active():
        try:
            module = importlib.import_module(str(manifest.get("entry") or ""))
            for key, value in (getattr(module, "DEFAULTS", None) or {}).items():
                if key not in config.DEFAULT_CONFIG:
                    config.DEFAULT_CONFIG[key] = value
                    _added["defaults"].append(key)
            choices.update(getattr(module, "CHOICES", None) or {})
            page_never_sets.update(getattr(module, "PAGE_NEVER_SETS", None) or ())
            this_pc = tuple(k for k in (getattr(module, "THIS_PC_KEYS", None) or ()) if k not in backup.THIS_PC_KEYS)
            if this_pc:
                backup.THIS_PC_KEYS = tuple(backup.THIS_PC_KEYS) + this_pc
                backup.CLOUD_LEAVE_OUT = frozenset(backup.CLOUD_LEAVE_OUT) | set(this_pc)
                _added["this_pc"] = tuple(_added.get("this_pc") or ()) + this_pc
            extra_profile = tuple(k for k in (getattr(module, "PROFILE_KEYS", None) or ()) if k not in setup_profiles.PROFILE_KEYS)
            setup_profiles.PROFILE_KEYS = tuple(setup_profiles.PROFILE_KEYS) + extra_profile
            _added["profile"] = tuple(_added["profile"]) + extra_profile
            for action, spec in (getattr(module, "RULE_ACTIONS", None) or {}).items():
                if action not in rules.ACTIONS:
                    rules.ACTIONS[action] = spec
                    _added["actions"].append(action)
            for action, params in (getattr(module, "RULE_CHOICES", None) or {}).items():
                rule_choices[action] = {p: [tuple(c) for c in cs] for p, cs in params.items()}
                rules.CHOICES[action] = {p: [c[0] for c in cs] for p, cs in params.items()}
            loaded.append({"id": str(manifest.get("id") or ""), "version": str(manifest.get("version") or ""),
                           "manifest": manifest, "module": module, "folder": folder, "ui": ui})
        except Exception as exc:   # never stop GD Quiet starting
            problem = f"The beta add-on couldn't load: {exc}"
    return loaded



def reset() -> None:
    """Take back what prepare() added (the tests start many GD Quiets in one run)."""
    global problem
    import backup
    import config
    import rules
    import setup_profiles

    this_pc = tuple(_added.get("this_pc") or ())
    backup.THIS_PC_KEYS = tuple(k for k in backup.THIS_PC_KEYS if k not in this_pc)
    backup.CLOUD_LEAVE_OUT = frozenset(k for k in backup.CLOUD_LEAVE_OUT if k not in this_pc)
    for key in _added["defaults"]:
        config.DEFAULT_CONFIG.pop(key, None)
    for action in _added["actions"]:
        rules.ACTIONS.pop(action, None)
        rules.CHOICES.pop(action, None)
    setup_profiles.PROFILE_KEYS = tuple(k for k in setup_profiles.PROFILE_KEYS if k not in _added["profile"])
    _added.update(defaults=[], actions=[], profile=(), this_pc=())
    loaded.clear()
    choices.clear()
    page_never_sets.clear()
    rule_choices.clear()
    problem = ""


def page_parts(entry: dict[str, Any]) -> dict[str, Any]:
    """An add-on's tab for the page: its HTML parts, and its styles and scripts (paths in
    the page folder)."""
    manifest, ui = entry["manifest"], Path(entry["ui"])
    base = f"addons/{entry['id']}/"

    def text(name: Any) -> str:
        if not isinstance(name, str) or not name or ".." in name or ":" in name or name.startswith(("/", "\\")):
            return ""
        try:
            return (ui / name).read_text(encoding="utf-8")
        except OSError:
            return ""

    tabs = manifest.get("tabs") if isinstance(manifest.get("tabs"), list) else [
        {"nav": manifest.get("nav"), "view": manifest.get("view"), "nav_after": manifest.get("nav_after")}]
    return {
        "id": entry["id"],
        "version": entry["version"],
        "tabs": [{"nav": text(t.get("nav")), "view": text(t.get("view")), "nav_after": str(t.get("nav_after") or "")}
                 for t in tabs if isinstance(t, dict)],
        "css": [base + str(c) for c in manifest.get("css") or [] if isinstance(c, str)],
        "js": [base + str(j) for j in manifest.get("js") or [] if isinstance(j, str)],
    }


def strings(code: str) -> dict[str, str]:
    """The add-ons' own translations for language `code` (ui/addons/<id>/i18n/<code>.json)."""
    out: dict[str, str] = {}
    for entry in loaded:
        try:
            data = json.loads((Path(entry["ui"]) / "i18n" / f"{code}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out.update({k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)})
    return out
