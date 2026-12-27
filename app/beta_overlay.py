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

Stable updates work the same way (8.3.3+): an update pack (GDQuiet-Patch-<version>.zip,
kind "patch") made for the stable app that's installed brings it up to the newest stable
version, in %LOCALAPPDATA%\\GDQuiet\\patch, whether or not beta updates are on. A beta pack
then goes on top of that, for the stable version the update pack brought. version.txt next
to the app says the version in use, so the launcher doesn't download the whole app again.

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
# Beta add-ons (addons.py, kind "addon"): only add files, so one works on every stable
# version with the same hooks. (Kept here too: this file imports nothing from the app.)
ADDON_FORMAT = 2
ADDON_HOOKS = 3
# Add-ons (8.4.8 on): any number, each in its own folder %LOCALAPPDATA%\GDQuiet\addons\<id>;
# a downloaded one waits in addons.next\<id> and one being removed is listed in
# ADDONS_REMOVE_FILE, both done at the next start (never under a running GD Quiet).
ADDONS_ENV = "GDQUIET_ADDONS_DIR"   # (the release build tests add-ons from another folder)
ADDONS_NEXT = "addons.next"
ADDONS_FAILED = "addons.failed"
ADDONS_REMOVE_FILE = "addons-remove.json"
MANIFEST = "beta.json"
NEXT_DIR = "beta.next"   # a pack downloaded while GD Quiet ran: moved into place at the next start
PACK_DIR_ENV = "GDQUIET_BETA_DIR"   # (the release build tests a pack from another folder)
PATCH_DIR_ENV = "GDQUIET_PATCH_DIR"   # (the same, for an update pack)
PATCH_NEXT_DIR = "patch.next"
# A pack that stops GD Quiet starting is set aside: each start with packs is noted in
# STARTING_FILE until GD Quiet's window is up (started_ok); MAX_UNFINISHED starts in a row
# that never got there with the same packs, and they're moved to "<name>.failed" and noted
# in FAILED_FILE (GD Quiet won't download those versions again). version.txt then says the
# app's own version, so the launcher downloads the whole app again.
STARTING_FILE = "packs-starting.json"
FAILED_FILE = "packs-failed.json"
MAX_UNFINISHED = 2
# Several add-ons in a start that didn't finish: which one it was is found by leaving some
# out for the next starts ({"suspects": [ids], "skip": [ids]}), not by turning them all off.
ADDONS_CHECK_FILE = "addons-check.json"
SKIPPED_REASON = "Off for now: GD Quiet didn't finish starting, and it's checking which add-on did that."
SET_ASIDE_REASON = ("GD Quiet didn't finish starting with this version of it, so it was turned off. "
                    "A newer version will be tried when there is one.")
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
    "kind": "",           # "addon" (a beta add-on) or "beta" (an older beta pack, for one stable version)
    "id": "",             # an add-on's id ("headphones")
    "folder": "",         # where the add-on in use is
    "addons": [],         # every add-on in its folder: [{"id", "version", "active", "reason", "folder", "files", "bytes"}]
    # The stable update pack under it (same keys as above, for the "patch" layer).
    "patch": {"active": False, "present": False, "version": "", "base": "", "reason": "", "files": [], "bytes": 0},
}
_ui_root: Path | None = None


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "GDQuiet"


def pack_dir() -> Path:
    override = os.environ.get(PACK_DIR_ENV)
    return Path(override) if override else data_dir() / "beta"


def addons_dir() -> Path:
    override = os.environ.get(ADDONS_ENV)
    return Path(override) if override else data_dir() / "addons"


def addons_next_dir() -> Path:
    return data_dir() / ADDONS_NEXT


def removing() -> set[str]:
    """Add-ons to remove at the next start (Remove on the Add-ons tab)."""
    try:
        data = json.loads((data_dir() / ADDONS_REMOVE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {str(i) for i in data if isinstance(i, str)} if isinstance(data, list) else set()


def set_removing(ids: Any) -> None:
    path = data_dir() / ADDONS_REMOVE_FILE
    ids = sorted({str(i) for i in ids if isinstance(i, str) and i.isidentifier()})
    try:
        if ids:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(ids), encoding="utf-8")
        else:
            path.unlink(missing_ok=True)
    except OSError:
        pass


def _addons_upkeep() -> None:
    """At start: remove the add-ons asked to go, and put downloaded ones in place."""
    live, nxt = addons_dir(), addons_next_dir()
    for addon_id in removing():
        shutil.rmtree(live / addon_id, ignore_errors=True)
        shutil.rmtree(nxt / addon_id, ignore_errors=True)
        shutil.rmtree(data_dir() / ADDONS_FAILED / addon_id, ignore_errors=True)
    set_removing([])
    if nxt.is_dir():
        for sub in sorted(nxt.iterdir()):
            if sub.is_dir() and sub.name.isidentifier() and (sub / MANIFEST).is_file():
                live.mkdir(parents=True, exist_ok=True)
                try:
                    promote_next(root=live.parent, next_name=f"{ADDONS_NEXT}/{sub.name}", live_name=f"addons/{sub.name}")
                    shutil.rmtree(data_dir() / ADDONS_FAILED / sub.name, ignore_errors=True)
                except OSError:
                    pass   # (said when it's used)


def _activate_addons(base: str) -> list[tuple[Path, dict[str, Any]]]:
    """Every add-on in the add-ons folder that can be used on this app (each checked on its own:
    one that can't is left out and says why on the Add-ons tab)."""
    state["addons"] = []
    folder = addons_dir()
    usable = getattr(sys, "frozen", False) or bool(os.environ.get(ADDONS_ENV))
    skipping = set(addons_check().get("skip", [])) if not os.environ.get(ADDONS_ENV) else set()
    layers = []
    for sub in sorted(folder.iterdir()) if folder.is_dir() else []:
        if not sub.is_dir() or not sub.name.isidentifier() or not (sub / MANIFEST).is_file():
            continue   # (a swap's ".old" folder left behind, and the like)
        found = read_manifest(sub) or {}
        entry: dict[str, Any] = {"id": sub.name, "version": str(found.get("version") or ""), "active": False,
                                 "reason": "", "folder": str(sub), "files": [], "bytes": 0}
        state["addons"].append(entry)
        if not usable:
            entry["reason"] = "Add-ons are only used by the installed app."
            continue
        if sub.name in skipping:
            entry["reason"] = SKIPPED_REASON
            continue
        manifest, why = check_addon(sub)
        if manifest is None:
            entry["reason"] = why
        elif str(manifest.get("id") or "") != sub.name:
            entry["reason"] = "The add-on's folder doesn't match its name."
        else:
            info = _pack_info(manifest)
            entry.update(active=True, files=info["files"], bytes=info["bytes"])
            layers.append((sub, manifest))
    aside = data_dir() / ADDONS_FAILED
    if aside.is_dir() and not os.environ.get(ADDONS_ENV):   # (set aside: said on the Add-ons tab)
        here = {e["id"] for e in state["addons"]}
        for sub in sorted(aside.iterdir()):
            found = read_manifest(sub) if sub.is_dir() and sub.name.isidentifier() and sub.name not in here else None
            if found:
                state["addons"].append({"id": sub.name, "version": str(found.get("version") or ""), "active": False,
                                        "set_aside": True, "reason": SET_ASIDE_REASON, "folder": str(sub),
                                        "files": [], "bytes": 0})
    return layers


def betas_on() -> bool:
    """Settings > Beta updates is on (read from the settings file: nothing is loaded yet)."""
    try:
        path = Path(os.environ.get("APPDATA") or str(Path.home())) / "GDQuiet" / "config.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        return bool(data.get("beta_updates", False)) if isinstance(data, dict) else False
    except (OSError, ValueError):
        return False


def patch_dir() -> Path:
    override = os.environ.get(PATCH_DIR_ENV)
    return Path(override) if override else data_dir() / "patch"


def promote_next(root: Path | None = None, next_name: str = NEXT_DIR, live_name: str = "beta") -> bool:
    """A pack downloaded last time (beta.next / patch.next) becomes the pack in use. True if moved."""
    root = root or data_dir()
    nxt, live = root / next_name, root / live_name
    if not (nxt / MANIFEST).is_file():
        return False
    old = root / (live_name + ".old")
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


def built_version() -> str:
    """The installed app's own version: written in at build, else version.txt next to it."""
    if BUILD_VERSION:
        return BUILD_VERSION
    try:
        return (Path(sys.executable).resolve().parent / "version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def running_version() -> str:
    """The stable version in use: the update pack's, if one is in use, else the app's own."""
    patch = state.get("patch") or {}
    return str(patch.get("version") or "") if patch.get("active") else built_version()


def sync_version_file(version: str) -> None:
    """version.txt next to the installed app says the version in use (the launcher reads it
    to decide whether to download the whole app): the update pack's, or the app's own again
    when an update pack can't be used."""
    if not (getattr(sys, "frozen", False) and version):
        return
    path = Path(sys.executable).resolve().parent / "version.txt"
    try:
        if path.is_file() and path.read_text(encoding="utf-8").strip() != version:
            path.write_text(version, encoding="utf-8")
    except OSError:
        pass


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


def _bundled_module(name: str) -> bool:
    """A part of the installed app (or a library it has) by that name: an add-on may not
    replace one. (Asked before any pack's finder is in place.)"""
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return False
    if spec is None:
        return False
    origin = str(spec.origin or "")
    try:   # (a pack's own module, an add-on already in use: not a part of the app)
        return not (origin and Path(origin).resolve().is_relative_to(data_dir().resolve()))
    except (OSError, ValueError):
        return True


def check_addon(folder: Path) -> tuple[dict[str, Any] | None, str]:
    """(manifest, "") if the add-on in `folder` can be used on this app, else (None, why).
    Any stable version with the same hooks will do; it may only add files."""
    manifest = read_manifest(folder)
    if manifest is None:
        return None, "The add-on's list of files is missing or damaged."
    if manifest.get("format") != ADDON_FORMAT or manifest.get("kind") != "addon":
        return None, "That isn't an add-on this GD Quiet can use."
    if manifest.get("hooks") != ADDON_HOOKS:
        return None, "This add-on is made for another version of GD Quiet: update GD Quiet, or wait for a new version of the add-on."
    addon_id = str(manifest.get("id") or "")
    if not addon_id.isidentifier() or not str(manifest.get("version") or "") or not str(manifest.get("entry") or "").isidentifier():
        return None, "The add-on's list of files is damaged."
    files = manifest.get("files")
    if not isinstance(files, dict) or not files or len(files) > MAX_PACK_FILES:
        return None, "The add-on's list of files is damaged."
    ui_bundled = _bundled_ui()
    for rel, info in files.items():
        if not (isinstance(rel, str) and _safe(rel) and isinstance(info, dict)):
            return None, "The add-on's list of files is damaged."
        top = rel.split("/")[0]
        if top == "app":
            if not (rel.count("/") == 1 and rel.endswith(".py")) or _bundled_module(rel[4:-3]):
                return None, f"The beta add-on would replace a part of GD Quiet ({rel})."
        elif top == "ui":
            if not rel.startswith(f"ui/addons/{addon_id}/") or (ui_bundled and (ui_bundled / rel[3:]).exists()):
                return None, f"The beta add-on would replace a part of GD Quiet's page ({rel})."
        elif top != "site":
            return None, "The beta add-on's list of files is damaged."
        path = folder / rel
        try:
            if path.stat().st_size != int(info.get("size", -1)) or _sha256(path) != str(info.get("sha256", "")).lower():
                return None, f"A file in the beta add-on doesn't match ({rel})."
        except (OSError, ValueError, TypeError):
            return None, f"A file in the beta add-on is missing ({rel})."
    return manifest, ""


class PackFinder(importlib.abc.MetaPathFinder):
    """Imports the packs' modules ahead of the installed app's own (bundled) ones. `layers`
    are pack folders, the one on top first (the beta pack, then the update pack)."""

    def __init__(self, layers: Any, modules: Any = None) -> None:
        if isinstance(layers, Path):   # (one pack: folder, its module names)
            layers = [(layers, set(modules or ()))]
        self.modules: dict[str, Path] = {}
        self.site_dirs: list[Path] = []
        for folder, names in reversed(list(layers)):   # the top layer's copy wins
            for name in names:
                self.modules[name] = folder / "app" / f"{name}.py"
            if (folder / "site").is_dir():
                self.site_dirs.insert(0, folder / "site")

    def find_spec(self, fullname: str, path: Any = None, target: Any = None) -> Any:
        if "." not in fullname and fullname in self.modules:
            return importlib.util.spec_from_file_location(fullname, self.modules[fullname])
        for site in self.site_dirs:
            base = site.joinpath(*fullname.split("."))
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


def _page_id(src: Path) -> str:
    """The installed page as it is now: each file, its size and when it was put there. An update
    of GD Quiet brings other files, while its add-ons (one version for every GD Quiet) stay the
    same: up to 8.8.0 only those were looked at, so the page from before the update stayed."""
    files = []
    for path in sorted(p for p in src.rglob("*") if p.is_file()):
        about = path.stat()
        files.append([path.relative_to(src).as_posix(), about.st_size, about.st_mtime_ns])
    return hashlib.sha256(json.dumps([built_version(), files]).encode("utf-8")).hexdigest()


def _build_ui(folder: Any, manifest: Any = None, base: str = "") -> Path | None:
    """The installed app's page with the packs' page files over it (bottom layer first), kept
    until any of them, or the installed page, changes. `folder` is a pack folder (with its
    manifest), or a list of (folder, manifest) layers."""
    layers = [(folder, manifest)] if isinstance(folder, Path) else list(folder)
    src = _bundled_ui()
    pages = [(f, m, [rel for rel in m.get("files", {}) if rel.startswith("ui/")]) for f, m in layers]
    if src is None or not any(ui for _f, _m, ui in pages):
        return None   # the page isn't changed: the installed one is used as it is
    root = data_dir() / "beta-ui"
    stamp = json.dumps({"page": _page_id(src), "layers": [
        {"version": m.get("version"), "base": base or m.get("base"),
         "files": {rel: m["files"][rel].get("sha256") for rel in sorted(ui)},
         "removed": sorted(m.get("removed_ui") or [])} for _f, m, ui in pages]}, sort_keys=True)
    marker = root / "built.json"
    try:
        if marker.is_file() and marker.read_text(encoding="utf-8") == stamp and (root / "ui" / "index.html").is_file():
            return root / "ui"
    except OSError:
        pass
    staging = data_dir() / "beta-ui.new"
    shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(src, staging / "ui")
    for f, m, ui in pages:
        for rel in m.get("removed_ui") or []:
            if isinstance(rel, str) and rel.startswith("ui/") and _safe(rel):
                (staging / rel).unlink(missing_ok=True)
        for rel in ui:
            dest = staging / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f / rel, dest)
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


def failed_versions(kind: str) -> set[str]:
    """Versions of `kind` ("patch" or "beta") that kept GD Quiet from starting on this PC."""
    try:
        data = json.loads((data_dir() / FAILED_FILE).read_text(encoding="utf-8"))
        return {str(v) for v in data.get(kind, [])} if isinstance(data, dict) else set()
    except (OSError, ValueError, AttributeError):
        return set()


def guard_key(manifest: dict[str, Any], base: str) -> str:
    """How a pack is noted by the start guard (and in FAILED_FILE): its version, and for a
    beta add-on also the stable version it ran on ("1.0.0@8.4.6"). An add-on is made once
    for every stable version, so one that didn't start on a stable version is tried again
    on the next one (a beta pack was remade for each stable anyway)."""
    version = str(manifest.get("version") or "")
    return f"{version}@{base}" if manifest.get("kind") == "addon" and version else version


def _guarded_folders() -> list[tuple[str, Path]]:
    """(kind, folder) of every pack the start guard looks after: "patch", "beta", "addon:<id>"."""
    out = [("patch", patch_dir()), ("beta", pack_dir())]
    if addons_dir().is_dir():
        out += [(f"addon:{sub.name}", sub) for sub in sorted(addons_dir().iterdir()) if sub.is_dir()]
    return out


def _present_versions() -> dict[str, str]:
    out = {}
    patch = read_manifest(patch_dir())
    base = str((patch or {}).get("version") or "") or built_version()   # (the stable version it'll run on)
    for kind, folder in _guarded_folders():
        found = read_manifest(folder)
        if found and found.get("version"):
            out[kind] = guard_key(found, base)
    return out


def _read_json(name: str, default: Any) -> Any:
    try:
        data = json.loads((data_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def _write_json(name: str, data: Any) -> None:
    path = data_dir() / name
    try:
        if data:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data), encoding="utf-8")
        else:
            path.unlink(missing_ok=True)
    except OSError:
        pass


def addons_check() -> dict[str, list[str]]:
    """The add-on check in progress (see ADDONS_CHECK_FILE), or {}."""
    data = _read_json(ADDONS_CHECK_FILE, {})
    suspects = [str(i) for i in data.get("suspects") or [] if isinstance(i, str) and i.isidentifier()]
    skip = [i for i in (data.get("skip") or []) if i in suspects]
    return {"suspects": suspects, "skip": skip} if suspects else {}


def _set_aside(kind: str, folder: Path, version: str, failed: dict[str, list[str]]) -> None:
    """Out of use for good (this version, on this stable version), so it isn't used again."""
    if kind.startswith("addon:"):   # (to addons.failed: the Add-ons tab still says what happened)
        aside = data_dir() / ADDONS_FAILED / folder.name
        aside.parent.mkdir(parents=True, exist_ok=True)
    else:
        aside = folder.with_name(folder.name + ".failed")
    shutil.rmtree(aside, ignore_errors=True)
    try:
        folder.rename(aside)
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
    failed.setdefault(kind, [])
    if version not in failed[kind]:
        failed[kind] = (failed[kind] + [version])[-20:]
    if not kind.startswith("addon:"):
        layer = state["patch"] if kind == "patch" else state
        what = "update" if kind == "patch" else "beta"
        layer["reason"] = (f"GD Quiet didn't finish starting with {what} {version.split('@')[0]} "
                           f"{MAX_UNFINISHED} times in a row, so it was set aside.")


def _blame_addon(addon_id: str, failed: dict[str, list[str]]) -> None:
    kind, folder = f"addon:{addon_id}", addons_dir() / addon_id
    version = _present_versions().get(kind)
    if version and folder.is_dir():
        _set_aside(kind, folder, version, failed)


def _guard_starts() -> None:
    """At start, before any pack is used: GD Quiet didn't finish starting MAX_UNFINISHED times
    in a row with these packs. An update or beta pack in it is set aside. Add-ons: one alone
    is set aside; of several, the one at fault is found over the next starts (some left out
    each time: addons_check), and only it is set aside."""
    noted = _read_json(STARTING_FILE, {})
    if int(noted.get("count") or 0) < MAX_UNFINISHED:
        return
    present = _present_versions()
    failed = {k: list(v) for k, v in _read_json(FAILED_FILE, {}).items() if isinstance(v, list)}
    in_it = [(kind, folder) for kind, folder in _guarded_folders()
             if present.get(kind) and noted.get(kind) == present.get(kind)]
    others = [(k, f) for k, f in in_it if not k.startswith("addon:")]
    loaded = [k[6:] for k, _f in in_it if k.startswith("addon:")]
    if others:   # (an update or beta pack changes far more than an add-on: it goes first)
        for kind, folder in others:
            _set_aside(kind, folder, present[kind], failed)
    elif loaded:
        check = addons_check()
        suspects = [i for i in check.get("suspects", []) if i in loaded] if check else loaded
        if len(suspects) == 1:
            _blame_addon(suspects[0], failed)
            _write_json(ADDONS_CHECK_FILE, {})
        elif suspects:   # (all of them left out next time, so GD Quiet starts; then halves)
            _write_json(ADDONS_CHECK_FILE, {"suspects": suspects, "skip": suspects})
    _write_json(FAILED_FILE, failed)
    (data_dir() / STARTING_FILE).unlink(missing_ok=True)


def _check_after_start() -> None:
    """A start that worked while an add-on check was going on: the one at fault was left out."""
    check = addons_check()
    if not check:
        return
    suspects, skip = check["suspects"], check["skip"]
    if skip != suspects:
        suspects = skip                       # (the rest were in use, and it worked)
    if len(suspects) == 1:
        failed = {k: list(v) for k, v in _read_json(FAILED_FILE, {}).items() if isinstance(v, list)}
        _blame_addon(suspects[0], failed)    # (not in use this run: it can be moved)
        _write_json(FAILED_FILE, failed)
        _write_json(ADDONS_CHECK_FILE, {})
    elif suspects:
        _write_json(ADDONS_CHECK_FILE, {"suspects": suspects, "skip": suspects[: len(suspects) // 2]})
    else:
        _write_json(ADDONS_CHECK_FILE, {})


def _note_start(versions: dict[str, str]) -> None:
    """A start with these packs in use: noted until started_ok()."""
    path = data_dir() / STARTING_FILE
    count = 0
    try:
        noted = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(noted, dict) and all(noted.get(k) == v for k, v in versions.items()):
            count = int(noted.get("count") or 0)
    except (OSError, ValueError):
        pass
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"count": count + 1, **versions}), encoding="utf-8")
    except OSError:
        pass


def started_ok() -> None:
    """GD Quiet's window is up: this start with packs worked."""
    try:
        (data_dir() / STARTING_FILE).unlink(missing_ok=True)
    except OSError:
        pass
    if getattr(sys, "frozen", False) and not os.environ.get(ADDONS_ENV):
        try:
            _check_after_start()
        except Exception:
            pass


def _pack_info(manifest: dict[str, Any]) -> dict[str, Any]:
    files = manifest["files"]
    modules = {rel[4:-3] for rel in files if rel.startswith("app/")}
    modules.discard("beta_overlay")   # (this file runs before any pack could replace it)
    return {
        "active": True,
        "version": str(manifest.get("version") or ""),
        "base": str(manifest.get("base") or ""),
        "reason": "",
        "files": [{"path": rel, "size": int(info.get("size") or 0)} for rel, info in sorted(files.items())],
        "bytes": sum(int(info.get("size") or 0) for info in files.values()),
        "full_size": int(manifest.get("full_size") or 0),
        "features": [str(f) for f in manifest.get("features") or [] if isinstance(f, str)][:30],
        "modules": sorted(modules),
        "site_modules": site_modules(files),
    }


def _activate_patch(built: str) -> tuple[Path, dict[str, Any]] | None:
    """The stable update pack for this installed app, if there's a usable one."""
    patch = state["patch"]
    tested = bool(os.environ.get(PATCH_DIR_ENV))
    if not tested:
        try:
            promote_next(next_name=PATCH_NEXT_DIR, live_name="patch")
        except OSError as exc:
            patch["reason"] = f"The new update couldn't be put in place: {exc}"
    folder = patch_dir()
    if not (folder / MANIFEST).is_file():
        return None
    found = read_manifest(folder) or {}
    patch.update(present=True, version=str(found.get("version") or ""), base=str(found.get("base") or ""))
    if not (getattr(sys, "frozen", False) or tested):
        patch["reason"] = "Update packs are only used by the installed app."
        return None
    if found.get("kind") != "patch":
        patch["reason"] = "That isn't an update pack."
        return None
    if patch["base"] and built and patch["base"] != built:
        # Made for another installed version (the launcher installed a newer whole app since): unused.
        patch["reason"] = f"The update pack is for GD Quiet {patch['base']}, but {built} is installed."
        return None
    manifest, why = check_pack(folder, built)
    if manifest is None:
        patch["reason"] = why.replace("beta pack", "update pack")
        return None
    patch.update(_pack_info(manifest))
    return folder, manifest


def activate() -> bool:
    """Use the update pack and the beta pack meant for this installed app. True if the beta
    pack is in use (the update pack is in state["patch"])."""
    global _ui_root
    layers: list[tuple[Path, dict[str, Any]]] = []
    state["patch"] = {"active": False, "present": False, "version": "", "base": "", "reason": "", "files": [], "bytes": 0}
    installed = getattr(sys, "frozen", False) and not any(os.environ.get(e) for e in (PACK_DIR_ENV, PATCH_DIR_ENV, ADDONS_ENV))
    try:
        if installed:
            for next_name, live_name in ((PATCH_NEXT_DIR, "patch"), (NEXT_DIR, "beta")):
                try:
                    promote_next(next_name=next_name, live_name=live_name)
                except OSError:
                    pass   # (each layer says so below)
            try:
                _addons_upkeep()
            except Exception:
                pass
            try:
                _guard_starts()
            except Exception:
                pass
        built = built_version()
        try:
            got = _activate_patch(built)
        except Exception as exc:
            state["patch"]["reason"] = f"The update pack couldn't be used: {exc}"
            got = None
        if got:
            layers.append(got)
        base = state["patch"]["version"] if got else built
        state["running_base"] = base
        if not any(os.environ.get(e) for e in (PACK_DIR_ENV, PATCH_DIR_ENV, ADDONS_ENV)):
            sync_version_file(base)
        beta = _activate_beta(base)
        if beta:
            layers.append(beta)
        try:
            layers += _activate_addons(base)
        except Exception as exc:
            state["reason"] = f"The add-ons couldn't be used: {exc}"
        return bool(beta)
    except Exception as exc:   # never stop GD Quiet starting
        state["reason"] = f"The beta pack couldn't be used: {exc}"
        return False
    finally:
        if layers and installed:
            base_now = str(state.get("running_base") or "")
            _note_start({("patch" if m.get("kind") == "patch" else f"addon:{m.get('id')}" if f.parent == addons_dir() else "beta"):
                         guard_key(m, base_now) for f, m in layers})
        if layers:
            try:
                ui = _build_ui(layers)
                sys.meta_path.insert(0, PackFinder([(f, set(_pack_info(m)["modules"])) for f, m in reversed(layers)]))
                _ui_root = ui
            except Exception as exc:
                state["reason"] = f"The packs couldn't be used: {exc}"


def follow_patch() -> str:
    """For GD Quiet Watcher (gdquiet_background.py), which shares the app's files: use the
    update pack GD Quiet uses, so both read the game the same way. Only that: nothing is moved,
    noted or written (all of that is GD Quiet's own start). Its version, or "" without one."""
    if not getattr(sys, "frozen", False) and not os.environ.get(PATCH_DIR_ENV):
        return ""
    try:
        folder = patch_dir()
        if (read_manifest(folder) or {}).get("kind") != "patch":
            return ""
        manifest, _why = check_pack(folder, built_version())
        if manifest is None:
            return ""
        sys.meta_path.insert(0, PackFinder([(folder, set(_pack_info(manifest)["modules"]))]))
        return str(manifest.get("version") or "")
    except Exception:
        return ""


def _activate_beta(base: str) -> tuple[Path, dict[str, Any]] | None:
    if not os.environ.get(PACK_DIR_ENV):
        try:
            promote_next()
        except OSError as exc:
            state["reason"] = f"The new beta pack couldn't be put in place: {exc}"
    folder = pack_dir()
    if not (folder / MANIFEST).is_file():
        return None
    state["present"] = True
    found = read_manifest(folder) or {}
    state["version"], state["base"] = str(found.get("version") or ""), str(found.get("base") or "")
    if not (getattr(sys, "frozen", False) or os.environ.get(PACK_DIR_ENV)):
        state["reason"] = "Beta packs are only used by the installed app."
        return None
    if not os.environ.get(PACK_DIR_ENV) and not betas_on():
        state["reason"] = "Beta updates are off, so GD Quiet runs as the stable version."
        return None
    kind = found.get("kind", "beta")
    state["kind"] = kind
    if kind == "addon":   # (the one beta add-on from before add-ons were each their own: replaced by them)
        state["reason"] = "Beta add-ons are now separate add-ons, on the Add-ons tab."
        if not os.environ.get(PACK_DIR_ENV):
            shutil.rmtree(folder, ignore_errors=True)
            state["present"] = False
        return None
    if kind != "beta":
        state["reason"] = "That isn't a beta pack."
        return None
    manifest, why = check_pack(folder, base)
    if manifest is None:
        state["reason"] = why
        return None
    state.update(_pack_info(manifest))
    state["base"] = base
    return folder, manifest


def ui_root() -> Path | None:
    """The page folder to use instead of the bundled one, while a pack changes the page."""
    return _ui_root
