"""Beta packs: a beta update that carries only what's different from the stable release.

With beta updates on, the launcher installs the newest stable GD Quiet and then the beta
pack built for it (GDQuiet-Beta-<stable version>.zip, a few hundred KB instead of the
whole ~70 MB app) into %LOCALAPPDATA%\\GDQuiet\\beta. When GD Quiet starts, `activate()`
(the first thing gdquiet.py does) lays the pack over the stable app:

- GD Quiet's own Python files in the pack (app/*.py) are imported instead of the stable
  ones (a finder ahead of the bundled ones), so the beta's version, its new tabs and the
  changes it makes to existing files all come from the pack.
- Libraries the beta needs that stable doesn't have (site/...) are imported from there.
- The page (ui/...) is the stable page with the pack's files put over it, in
  %LOCALAPPDATA%\\GDQuiet\\beta-ui (rebuilt only when the pack or the app changes).

A pack is only used on the exact stable version it was built and tested for, and only
if every file in it matches beta.json (size and SHA-256). Anything else and GD Quiet
starts as the stable app, and says why on Settings > Beta updates. This file imports
nothing from the app (it runs before anything else is imported) and never raises.

Pack layout: beta.json, app/<module>.py, ui/<path>, site/<package path>.
beta.json: {"format": 1, "version": "8.3.0-beta.7", "base": "8.2.9", "features": [...],
"files": {"app/hp_link.py": {"sha256": "...", "size": 123}, ...}, "removed_ui": [...],
"full_size": <bytes of the full beta's app zip>}"""

from __future__ import annotations

import hashlib
import importlib.abc
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

BUILD_VERSION = ""   # this app's own version (written in by the release build)
FORMAT = 1
MANIFEST = "beta.json"
NEXT_DIR = "beta.next"   # a pack downloaded while GD Quiet ran: moved into place at the next start
PACK_DIR_ENV = "GDQUIET_BETA_DIR"   # (the release build tests a pack from another folder)
MAX_PACK_FILES = 2000

state: dict[str, Any] = {
    "active": False,      # the pack is in use
    "present": False,     # there's a pack in the beta folder
    "version": "",        # the pack's (beta) version
    "base": "",           # the stable version it's for
    "running_base": "",   # the stable app actually running
    "reason": "",         # why a pack that's there isn't used
    "files": [],          # [{"path", "size"}]
    "bytes": 0,
    "full_size": 0,
    "features": [],
}
_ui_root: Path | None = None


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "GDQuiet"


def pack_dir() -> Path:
    override = os.environ.get(PACK_DIR_ENV)
    return Path(override) if override else data_dir() / "beta"


def betas_on() -> bool:
    """Settings > Beta updates is on (read from the settings file: nothing is loaded yet)."""
    try:
        path = Path(os.environ.get("APPDATA") or str(Path.home())) / "GDQuiet" / "config.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        return bool(data.get("beta_updates", False)) if isinstance(data, dict) else False
    except (OSError, ValueError):
        return False


def promote_next(root: Path | None = None) -> bool:
    """A pack downloaded last time (beta.next) becomes the pack (beta). True if moved."""
    root = root or data_dir()
    nxt, live = root / NEXT_DIR, root / "beta"
    if not (nxt / MANIFEST).is_file():
        return False
    old = root / "beta.old"
    shutil.rmtree(old, ignore_errors=True)
    if live.exists():
        live.rename(old)
    try:
        nxt.rename(live)
    except OSError:
        if old.exists() and not live.exists():
            old.rename(live)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return True


def running_version() -> str:
    """The stable app's own version: written in at build, else version.txt next to it."""
    if BUILD_VERSION:
        return BUILD_VERSION
    try:
        return (Path(sys.executable).resolve().parent / "version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _safe(rel: str) -> bool:
    parts = rel.replace("\\", "/").split("/")
    return bool(rel) and not rel.startswith(("/", "\\")) and ":" not in rel and ".." not in parts and "" not in parts


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_manifest(folder: Path) -> dict[str, Any] | None:
    try:
        data = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def check_pack(folder: Path, base: str) -> tuple[dict[str, Any] | None, str]:
    """(manifest, "") if the pack in `folder` can be used on stable `base`, else (None, why)."""
    manifest = read_manifest(folder)
    if manifest is None:
        return None, "The beta pack's list of files is missing or damaged."
    if manifest.get("format") != FORMAT:
        return None, "The beta pack is for a different GD Quiet."
    if not base or str(manifest.get("base") or "") != base:
        return None, f"The beta pack is for GD Quiet {manifest.get('base') or '?'}, but {base or 'another version'} is installed."
    files = manifest.get("files")
    if not isinstance(files, dict) or not files or len(files) > MAX_PACK_FILES:
        return None, "The beta pack's list of files is damaged."
    for rel, info in files.items():
        if not (isinstance(rel, str) and _safe(rel) and rel.split("/")[0] in ("app", "ui", "site")
                and isinstance(info, dict)):
            return None, "The beta pack's list of files is damaged."
        if rel.startswith("app/") and not (rel.count("/") == 1 and rel.endswith(".py")):
            return None, "The beta pack's list of files is damaged."
        path = folder / rel
        try:
            if path.stat().st_size != int(info.get("size", -1)) or _sha256(path) != str(info.get("sha256", "")).lower():
                return None, f"A file in the beta pack doesn't match ({rel})."
        except (OSError, ValueError, TypeError):
            return None, f"A file in the beta pack is missing ({rel})."
    return manifest, ""


class PackFinder(importlib.abc.MetaPathFinder):
    """Imports the pack's modules ahead of the stable app's own (bundled) ones."""

    def __init__(self, folder: Path, modules: set[str]) -> None:
        self.app_dir = folder / "app"
        self.site_dir = folder / "site"
        self.modules = modules

    def find_spec(self, fullname: str, path: Any = None, target: Any = None) -> Any:
        if "." not in fullname and fullname in self.modules:
            return importlib.util.spec_from_file_location(fullname, self.app_dir / f"{fullname}.py")
        if not self.site_dir.is_dir():
            return None
        base = self.site_dir.joinpath(*fullname.split("."))
        init = base / "__init__.py"
        if init.is_file():
            return importlib.util.spec_from_file_location(fullname, init, submodule_search_locations=[str(base)])
        module = base.with_suffix(".py")
        if module.is_file():
            return importlib.util.spec_from_file_location(fullname, module)
        return None


def _bundled_ui() -> Path | None:
    meipass = getattr(sys, "_MEIPASS", None)
    for cand in ([Path(str(meipass)) / "ui"] if meipass else []) + [Path(__file__).resolve().parent / "ui"]:
        if (cand / "index.html").is_file():
            return cand
    return None


def _build_ui(folder: Path, manifest: dict[str, Any], base: str) -> Path | None:
    """The stable page with the pack's page files over it (kept until either changes)."""
    src = _bundled_ui()
    pack_ui = [rel for rel in manifest.get("files", {}) if rel.startswith("ui/")]
    if src is None:
        return None
    if not pack_ui:
        return None   # the page isn't changed: the stable one is used as it is
    root = data_dir() / "beta-ui"
    stamp = json.dumps({"version": manifest.get("version"), "base": base,
                        "files": {rel: manifest["files"][rel].get("sha256") for rel in sorted(pack_ui)},
                        "removed": sorted(manifest.get("removed_ui") or [])}, sort_keys=True)
    marker = root / "built.json"
    try:
        if marker.is_file() and marker.read_text(encoding="utf-8") == stamp and (root / "ui" / "index.html").is_file():
            return root / "ui"
    except OSError:
        pass
    staging = data_dir() / "beta-ui.new"
    shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(src, staging / "ui")
    for rel in pack_ui:
        dest = staging / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(folder / rel, dest)
    for rel in manifest.get("removed_ui") or []:
        if isinstance(rel, str) and rel.startswith("ui/") and _safe(rel):
            (staging / rel).unlink(missing_ok=True)
    (staging / "built.json").write_text(stamp, encoding="utf-8")
    shutil.rmtree(root, ignore_errors=True)
    staging.rename(root)
    return root / "ui"


def site_modules(files: Any) -> list[str]:
    """The library modules a pack brings (site/a/b/__init__.py is a.b, site/a/c.py is a.c)."""
    names = set()
    for rel in files:
        if not (rel.startswith("site/") and rel.endswith(".py")):
            continue
        parts = rel[len("site/"):-len(".py")].split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts and all(p.isidentifier() for p in parts):
            names.add(".".join(parts))
    return sorted(names)


def activate() -> bool:
    """Use the beta pack if there's one for this stable app. True if it's in use."""
    global _ui_root
    try:
        if not os.environ.get(PACK_DIR_ENV):
            try:
                promote_next()
            except OSError as exc:
                state["reason"] = f"The new beta pack couldn't be put in place: {exc}"
        folder = pack_dir()
        base = running_version()
        state["running_base"] = base
        if not (folder / MANIFEST).is_file():
            return False
        state["present"] = True
        found = read_manifest(folder) or {}
        state["version"], state["base"] = str(found.get("version") or ""), str(found.get("base") or "")
        if not (getattr(sys, "frozen", False) or os.environ.get(PACK_DIR_ENV)):
            state["reason"] = "Beta packs are only used by the installed app."
            return False
        if not os.environ.get(PACK_DIR_ENV) and not betas_on():
            state["reason"] = "Beta updates are off, so GD Quiet runs as the stable version."
            return False
        manifest, why = check_pack(folder, base)
        if manifest is None:
            state["reason"] = why
            return False
        files = manifest["files"]
        modules = {rel[4:-3] for rel in files if rel.startswith("app/")}
        modules.discard("beta_overlay")   # (this file runs before any pack could replace it)
        ui = _build_ui(folder, manifest, base)
        sys.meta_path.insert(0, PackFinder(folder, modules))
        _ui_root = ui
        state.update({
            "active": True,
            "version": str(manifest.get("version") or ""),
            "base": base,
            "reason": "",
            "files": [{"path": rel, "size": int(info.get("size") or 0)} for rel, info in sorted(files.items())],
            "bytes": sum(int(info.get("size") or 0) for info in files.values()),
            "full_size": int(manifest.get("full_size") or 0),
            "features": [str(f) for f in manifest.get("features") or [] if isinstance(f, str)][:30],
            "modules": sorted(modules),
            "site_modules": site_modules(files),
        })
        return True
    except Exception as exc:   # never stop GD Quiet starting
        state["reason"] = f"The beta pack couldn't be used: {exc}"
        return False


def ui_root() -> Path | None:
    """The page folder to use instead of the bundled one, while a pack changes the page."""
    return _ui_root
