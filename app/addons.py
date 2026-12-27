"""Add-ons: extra features (Headphones, Lights, Twitch chat...) that work on every stable
version. Each is its own download and release, picked on the Add-ons tab, and comes as its
own files only, plugged into hooks the app has: it never replaces a file of the app, so it
keeps working when the stable app updates underneath it. beta_overlay.py lays each one over
the app at start (its Python files become importable; its page files go in
ui/addons/<id>/); app_addons.py downloads them (and their updates) and runs the hooks.

An add-on's beta.json says, besides its files:
  "kind": "addon", "format": 2, "hooks": HOOKS (the version of these hooks it was made for:
  a stable with other hooks starts without it), "id", "name", "description" (for the
  Add-ons tab), "version" (its own, 1.0.0 and up), "entry" (its Python module), "tab"
  ({"page", "label", "icon"}: its sub-tab under Add-ons; icon is an SVG), "view" (its
  page, a file in ui/addons/<id>/), "css", "js" (in load order).

Its entry module may have (all optional):
  DEFAULTS        settings it adds, with their defaults (merged into config.DEFAULT_CONFIG
                  before the settings are loaded)
  CHOICES         {setting: allowed values} (set_setting refuses anything else)
  PROFILE_KEYS    settings kept in setup profiles
  PAGE_NEVER_SETS settings only the add-on changes (never as a plain setting from the page)
  THIS_PC_KEYS    settings kept on this PC only (not in backups or the online backup)
  RESET_KEEPS     settings "Reset all settings" leaves as they are (a sign-in, where your files are;
                  8.8.0 and later)
  RULE_ACTIONS    {id: (label, [(param, kind, label)])}: actions for rules (kind "choice":
                  RULE_CHOICES[id][param] is [(value, label)])
  make(app)       its part of the app: an object that may have
                    PAGE_METHODS: names the page may call (addon_call)
                    on_mute(muted), on_event(event, params) (what rules get: "new_best",
                    "died", "level_complete" (with full: False when it didn't start at 0%),
                    "attempt_starts", ..., and "clip_saved"),
                    tick() (every 2 seconds), rule_action(kind, action, values) -> str, close()
add-ons may use addon_kit (a worker thread, a small data file, settings, colors).

Methods of GDQuietWebApp for these hooks are in app_addons.py."""

from __future__ import annotations

import importlib
import json
import os
import re
from pathlib import Path
from typing import Any

import addon_kit  # noqa: F401  (packed with the app for add-ons to use)
import sheets_sync  # noqa: F401  (this one too: the Google client that Save backup and the Tracker sign in with)

HOOKS = 3   # 3 (8.4.8): any number of add-ons, each with one tab under Add-ons, tick(), addon_kit
FORMAT = 2
DEV_DIR_ENV = "GDQUIET_ADDON_DIR"   # (running from source, or a test: add-ons' source folders, ; between)

# Filled in by prepare(): what the loaded add-ons add.
loaded: list[dict[str, Any]] = []      # [{"id", "version", "manifest", "module", "folder"}]
choices: dict[str, tuple[Any, ...]] = {}
page_never_sets: set[str] = set()
reset_keeps: set[str] = set()
rule_choices: dict[str, dict[str, list[tuple[str, str]]]] = {}
problem = ""                           # why an add-on in place couldn't load (the last one)
problems: dict[str, str] = {}          # {id: why it couldn't load}
_added: dict[str, Any] = {"defaults": [], "actions": [], "profile": ()}   # (what reset() takes back out)


def _source_manifest(folder: Path) -> dict[str, Any] | None:
    """An add-on's source folder (addons/<id>: addon.json, app/, ui/), as a manifest."""
    try:
        data = json.loads((folder / "addon.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def active() -> list[tuple[Path, dict[str, Any], Path]]:
    """[(folder, manifest, page folder)] of the add-ons in use: the ones beta_overlay put in
    place, or (from source) the ones GDQUIET_ADDON_DIR points at."""
    import sys

    import beta_overlay

    out = []
    for entry in beta_overlay.state.get("addons") or []:
        if entry.get("active"):
            folder = Path(entry["folder"])
            manifest = beta_overlay.read_manifest(folder) or {}
            out.append((folder, manifest, folder / "ui" / "addons" / str(manifest.get("id") or "")))
    dev = os.environ.get(DEV_DIR_ENV)
    if dev and not out:
        for part in [p for p in dev.split(os.pathsep) if p]:
            folder = Path(part)
            manifest = _source_manifest(folder)
            if manifest and manifest.get("hooks") == HOOKS:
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
            reset_keeps.update(getattr(module, "RESET_KEEPS", None) or ())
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
            addon_id = str(manifest.get("id") or "")
            problem = problems[addon_id] = f"The {manifest.get('name') or addon_id} add-on couldn't load: {exc}"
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
    reset_keeps.clear()
    rule_choices.clear()
    problem = ""
    problems.clear()


# Icons: only plain drawings. The SVG is read and written out again from these parts alone
# (anything else, like a script, a link, a picture or an event attribute, and it's refused),
# so what reaches the page is never the text the add-on gave.
_SVG_TAGS = {"svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}
_SVG_ATTRS = {"viewbox", "width", "height", "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin",
              "stroke-miterlimit", "stroke-dasharray", "fill-rule", "clip-rule", "opacity", "fill-opacity",
              "stroke-opacity", "d", "x", "y", "rx", "ry", "cx", "cy", "r", "x1", "y1", "x2", "y2", "points",
              "transform", "xmlns"}
_SVG_VALUE = re.compile(r"^[A-Za-z0-9 .,#%()\-:/]*$")
_SVG_NAMES = {"viewbox": "viewBox"}


def safe_svg(icon: Any) -> str:
    """`icon` as a plain drawing (an <svg> of shapes only), written out again; "" if it's
    anything else."""
    from html.parser import HTMLParser

    text = str(icon or "").strip()
    if not text.startswith("<svg") or len(text) > 4000:
        return ""

    class Reader(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.out: list[str] = []
            self.open: list[str] = []
            self.bad = False

        def _tag(self, tag: str, attrs: list[tuple[str, str | None]]) -> str:
            if tag not in _SVG_TAGS or (tag == "svg") != (not self.open and not self.out):
                self.bad = True
                return ""
            parts = [tag]
            for name, value in attrs:
                value = value or ""
                if name not in _SVG_ATTRS or not _SVG_VALUE.match(value) or "url" in value.lower() or "script" in value.lower():
                    self.bad = True
                    return ""
                if name == "xmlns" and value != "http://www.w3.org/2000/svg":
                    self.bad = True
                    return ""
                parts.append(f'{_SVG_NAMES.get(name, name)}="{value}"')
            return " ".join(parts)

        def handle_starttag(self, tag, attrs):
            made = self._tag(tag, attrs)
            if made:
                self.out.append(f"<{made}>")
                self.open.append(tag)

        def handle_startendtag(self, tag, attrs):
            made = self._tag(tag, attrs)
            if made and tag != "svg":
                self.out.append(f"<{made}/>")
            elif made:
                self.bad = True

        def handle_endtag(self, tag):
            if not self.open or self.open[-1] != tag:
                self.bad = True
                return
            self.open.pop()
            self.out.append(f"</{tag}>")

        def handle_data(self, data):
            if data.strip():
                self.bad = True

        def handle_comment(self, data):
            self.bad = True

        def handle_decl(self, decl):
            self.bad = True

        def handle_pi(self, data):
            self.bad = True

        def unknown_decl(self, data):
            self.bad = True

    reader = Reader()
    try:
        reader.feed(text)
        reader.close()
    except Exception:
        return ""
    if reader.bad or reader.open or not reader.out or reader.out[-1] != "</svg>":
        return ""
    return "".join(reader.out)


def page_parts(entry: dict[str, Any]) -> dict[str, Any]:
    """An add-on's tab for the page: its sub-tab (page, label, icon), its page, and its styles
    and scripts (paths in the page folder)."""
    manifest, ui = entry["manifest"], Path(entry["ui"])
    base = f"addons/{entry['id']}/"

    def text(name: Any) -> str:
        if not isinstance(name, str) or not name or ".." in name or ":" in name or name.startswith(("/", "\\")):
            return ""
        try:
            return (ui / name).read_text(encoding="utf-8")
        except OSError:
            return ""

    tab = manifest.get("tab") if isinstance(manifest.get("tab"), dict) else {}
    return {
        "id": entry["id"],
        "version": entry["version"],
        "name": str(manifest.get("name") or entry["id"]),
        "beta": manifest.get("beta") is True,
        "tab": {"page": str(tab.get("page") or entry["id"]), "label": str(tab.get("label") or manifest.get("name") or entry["id"]),
                "icon": safe_svg(tab.get("icon"))},
        "view": text(manifest.get("view")),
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
