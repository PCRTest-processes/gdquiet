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
ADDON_HOOKS = 2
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
    """(manifest, "") if the beta add-on in `folder` can be used on this app, else (None, why).
    Any stable version with the same hooks will do; it may only add files."""
    manifest = read_manifest(folder)
    if manifest is None:
        return None, "The beta add-on's list of files is missing or damaged."
    if manifest.get("format") != ADDON_FORMAT or manifest.get("kind") != "addon":
        return None, "That isn't a beta add-on this GD Quiet can use."
    if manifest.get("hooks") != ADDON_HOOKS:
        return None, "The beta add-on is for another version of GD Quiet's add-on support: update GD Quiet."
    addon_id = str(manifest.get("id") or "")
    if not addon_id.isidentifier() or not str(manifest.get("version") or "") or not str(manifest.get("entry") or "").isidentifier():
        return None, "The beta add-on's list of files is damaged."
    files = manifest.get("files")
    if not isinstance(files, dict) or not files or len(files) > MAX_PACK_FILES:
        return None, "The beta add-on's list of files is damaged."
    ui_bundled = _bundled_ui()
    for rel, info in files.items():
        if not (isinstance(rel, str) and _safe(rel) and isinstance(info, dict)):
            return None, "The beta add-on's list of files is damaged."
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


def _build_ui(folder: Any, manifest: Any = None, base: str = "") -> Path | None:
    """The installed app's page with the packs' page files over it (bottom layer first),
    kept until any of them changes. `folder` is a pack folder (with its manifest), or a
    list of (folder, manifest) layers."""
    layers = [(folder, manifest)] if isinstance(folder, Path) else list(folder)
    src = _bundled_ui()
    pages = [(f, m, [rel for rel in m.get("files", {}) if rel.startswith("ui/")]) for f, m in layers]
    if src is None or not any(ui for _f, _m, ui in pages):
        return None   # the page isn't changed: the installed one is used as it is
    root = data_dir() / "beta-ui"
    stamp = json.dumps([{"version": m.get("version"), "base": base or m.get("base"),
                         "files": {rel: m["files"][rel].get("sha256") for rel in sorted(ui)},
                         "removed": sorted(m.get("removed_ui") or [])} for _f, m, ui in pages], sort_keys=True)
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


def _present_versions() -> dict[str, str]:
    out = {}
    patch = read_manifest(patch_dir())
    base = str((patch or {}).get("version") or "") or built_version()   # (the stable version it'll run on)
    for kind, folder in (("patch", patch_dir()), ("beta", pack_dir())):
        found = read_manifest(folder)
        if found and found.get("version"):
            out[kind] = guard_key(found, base)
    return out


def _guard_starts() -> None:
    """At start, before any pack is used: set aside packs GD Quiet didn't start with, twice."""
    path = data_dir() / STARTING_FILE
    try:
        noted = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(noted, dict) or int(noted.get("count") or 0) < MAX_UNFINISHED:
        return
    present = _present_versions()
    failed: dict[str, list[str]] = {}
    try:
        old = json.loads((data_dir() / FAILED_FILE).read_text(encoding="utf-8"))
        failed = {k: list(v) for k, v in old.items() if isinstance(v, list)} if isinstance(old, dict) else {}
    except (OSError, ValueError):
        pass
    for kind, folder in (("patch", patch_dir()), ("beta", pack_dir())):
        version = present.get(kind)
        if not version or noted.get(kind) != version:
            continue
        aside = folder.with_name(folder.name + ".failed")
        shutil.rmtree(aside, ignore_errors=True)
        try:
            folder.rename(aside)
        except OSError:
            shutil.rmtree(folder, ignore_errors=True)
        failed.setdefault(kind, [])
        if version not in failed[kind]:
            failed[kind] = (failed[kind] + [version])[-20:]
        layer = state["patch"] if kind == "patch" else state
        layer["reason"] = (f"GD Quiet didn't finish starting with {'update' if kind == 'patch' else 'beta'} {version.split('@')[0]} "
                           f"{MAX_UNFINISHED} times in a row, so it was set aside.")
    try:
        (data_dir() / FAILED_FILE).write_text(json.dumps(failed), encoding="utf-8")
    except OSError:
        pass
    path.unlink(missing_ok=True)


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
    installed = getattr(sys, "frozen", False) and not os.environ.get(PACK_DIR_ENV) and not os.environ.get(PATCH_DIR_ENV)
    try:
        if installed:
            for next_name, live_name in ((PATCH_NEXT_DIR, "patch"), (NEXT_DIR, "beta")):
                try:
                    promote_next(next_name=next_name, live_name=live_name)
                except OSError:
                    pass   # (each layer says so below)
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
        if not os.environ.get(PACK_DIR_ENV) and not os.environ.get(PATCH_DIR_ENV):
            sync_version_file(base)
        beta = _activate_beta(base)
        if beta:
            layers.append(beta)
        return bool(beta)
    except Exception as exc:   # never stop GD Quiet starting
        state["reason"] = f"The beta pack couldn't be used: {exc}"
        return False
    finally:
        if layers and installed:
            _note_start({("patch" if m.get("kind") == "patch" else "beta"): guard_key(m, str(state.get("running_base") or ""))
                         for _f, m in layers})
        if layers:
            try:
                ui = _build_ui(layers)
                sys.meta_path.insert(0, PackFinder([(f, set(_pack_info(m)["modules"])) for f, m in reversed(layers)]))
                _ui_root = ui
            except Exception as exc:
                state["reason"] = f"The packs couldn't be used: {exc}"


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
    if kind == "addon":
        manifest, why = check_addon(folder)
        if manifest is None:
            state["reason"] = why
            return None
        state.update(_pack_info(manifest))
        state.update(id=str(manifest.get("id") or ""), folder=str(folder), base=base)
        return folder, manifest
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
