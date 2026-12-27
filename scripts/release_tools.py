"""Helpers for the release workflow.

  python scripts/release_tools.py fingerprint
      Prints a fingerprint of everything that goes into the permanent installer
      except the bundled app (launcher, installer script, terms, icons). When it
      changes, the workflow builds a new permanent GDQuiet-Setup.exe.

  python scripts/release_tools.py package VERSION
      From dist/GDQuietApp/ (the app's folder, app.spec), makes dist/GDQuiet-App.zip
      (what the launcher downloads) and dist/bundled/ (the app copy inside the
      installer), each with a version.txt.

  python scripts/release_tools.py patch-pack VERSION BASE_TAG OUT_DIR
      A stable update pack: what changed since the stable release BASE_TAG, for
      people with that version installed (OUT_DIR/GDQuiet-Patch-<base>.zip). Exits 3
      if it can't be one (the launcher or the start-up file changed).

  python scripts/release_tools.py more-info true|false OUT_FILE [TAG_MESSAGE_FILE]
      What goes under "Additional information" at the bottom of a stable release (addinfo.md,
      scripts/addinfo.py). true: the permanent installer is built again.

  python scripts/release_tools.py bake-version TAG
      Writes the release's version into app/updater.py (APP_VERSION) and
      app/beta_overlay.py (BUILD_VERSION) before the build.

  python scripts/release_tools.py beta-pack VERSION BASE_TAG OUT_DIR
      A beta pack (see app/beta_overlay.py): only what this beta changes compared
      with the stable release BASE_TAG. Makes OUT_DIR/pack/ (to test) and
      OUT_DIR/GDQuiet-Beta-<base>.zip. Exits 3 if this beta can't be a pack (the
      start-up file or the app's assets changed): it's then released whole.

  python scripts/release_tools.py addon-pack addons/<id> VERSION OUT_DIR
      An add-on (app/addons.py): OUT_DIR/pack/ (to test) and
      OUT_DIR/GDQuiet-Addon-<id>-<version>.zip.

  python scripts/release_tools.py addon-notes addons/<id> OUT_DIR [TAG_MESSAGE_FILE]
      Its release notes (notes.txt) and the line the Add-ons tab reads (marker.txt).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import addinfo

ROOT = Path(__file__).resolve().parent.parent
INSTALLER_INPUTS = (
    "app/launcher.py",
    "installer/gdquiet.iss",
    "installer/TERMS.txt",
    "app/assets/gdquiet.ico",
    "app/assets/launcher_logo.png",
    "app/assets/wizard_side.bmp",
    "app/assets/wizard_small.bmp",
)
TEXT_SUFFIXES = {".py", ".iss", ".txt"}
APP_EXES = ("GDQuietApp.exe", "GDQuietWatcher.exe")   # what app.spec builds, sharing one _internal folder


def fingerprint() -> str:
    h = hashlib.sha256()
    for rel in INSTALLER_INPUTS:
        data = (ROOT / rel).read_bytes()
        if Path(rel).suffix in TEXT_SUFFIXES:
            data = data.replace(b"\r\n", b"\n")   # same result whatever git did to line endings
        h.update(rel.encode() + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()[:20]


def launcher_version() -> int:
    """LAUNCHER_VERSION from app/launcher.py."""
    import re

    match = re.search(r"^LAUNCHER_VERSION = (\d+)", (ROOT / "app" / "launcher.py").read_text(encoding="utf-8"), re.M)
    if not match:
        raise SystemExit("app/launcher.py has no LAUNCHER_VERSION")
    return int(match.group(1))


def package(version: str) -> None:
    """dist/GDQuiet-App.zip and dist/bundled/: the app, its version, and (so GD
    Quiet can update the launcher itself) launcher/GDQuiet.exe with its version."""
    dist = ROOT / "dist"
    folder = dist / "GDQuietApp"
    launcher = dist / "launcher" / "GDQuiet.exe"
    for exe in APP_EXES:
        if not (folder / exe).is_file():
            raise SystemExit(f"dist/GDQuietApp/{exe} is missing")
    if not launcher.is_file():
        raise SystemExit("dist/launcher/GDQuiet.exe is missing (build the launcher first)")
    lver = str(launcher_version())
    files = sorted(path for path in folder.rglob("*") if path.is_file())
    with zipfile.ZipFile(dist / "GDQuiet-App.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in files:
            zf.write(path, path.relative_to(folder).as_posix())
        zf.writestr("version.txt", version)
        zf.write(launcher, "launcher/GDQuiet.exe")
        zf.writestr("launcher/version.txt", lver)
    bundled = dist / "bundled"
    shutil.rmtree(bundled, ignore_errors=True)
    shutil.copytree(folder, bundled)
    (bundled / "launcher").mkdir()
    (bundled / "version.txt").write_text(version, encoding="utf-8")
    shutil.copy2(launcher, bundled / "launcher" / "GDQuiet.exe")
    (bundled / "launcher" / "version.txt").write_text(lver, encoding="utf-8")
    print(f"Packaged GD Quiet {version} (launcher {lver})")


def bake_version(tag: str) -> str:
    """APP_VERSION in app/updater.py and BUILD_VERSION in app/beta_overlay.py = the tag's version."""
    ver = tag.strip().lstrip("vV")
    if not re.fullmatch(r"\d+(\.\d+)*(-[0-9A-Za-z.-]+)?", ver):
        raise SystemExit(f"not a version tag: {tag!r}")
    for rel, pattern in (("app/updater.py", r"^APP_VERSION = .*$"), ("app/beta_overlay.py", r"^BUILD_VERSION = [^#\n]*")):
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")
        name = pattern[1:].split(" ")[0]
        new, n = re.subn(pattern, lambda m, name=name: f"{name} = {json.dumps(ver)}" + ("  " if rel.endswith("beta_overlay.py") else ""),
                         text, count=1, flags=re.M)
        if n != 1:
            raise SystemExit(f"{rel}: no {name} line")
        path.write_text(new, encoding="utf-8")
    print(f"Version {ver}")
    return ver


# Files a pack can't replace: the start-up file and the pack loader run before any pack
# could, and the launcher isn't part of the app.
PACK_NEVER = {"app/gdquiet.py", "app/gdquiet_background.py", "app/beta_overlay.py"}
PACK_SKIP = {"app/launcher.py"}
PACK_ALWAYS = ("app/updater.py",)   # (its version is the beta's)


class CantPack(Exception):
    pass


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout


def _requirements(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            name = re.split(r"[=<>!~;\[ ]", line, maxsplit=1)[0].strip().lower()
            out[name] = line
    return out


def _package_files(name: str) -> list[tuple[Path, str]]:
    """(installed file, path inside site/) for an installed package, without its
    metadata, caches and type stubs."""
    from importlib import metadata

    dist = metadata.distribution(name)
    found = []
    for f in dist.files or []:
        rel = str(f).replace("\\", "/")
        if rel.startswith("..") or ".dist-info/" in rel or "__pycache__" in rel or rel.endswith((".pyi", "py.typed")):
            continue
        path = Path(dist.locate_file(f))
        if path.is_file():
            found.append((path, rel))
    if not found:
        raise CantPack(f"package {name} has no files to send")
    return found


def _features(updater_text: str) -> list[str]:
    match = re.search(r'PATCH_NOTES = """(.*?)"""', updater_text, re.S)
    lines = (match.group(1) if match else "").splitlines()
    return [line.strip()[2:].strip()[len("Beta:"):].strip() for line in lines
            if line.strip().startswith("- Beta:")]


def _notes(updater_text: str) -> list[str]:
    match = re.search(r'PATCH_NOTES = """(.*?)"""', updater_text, re.S)
    return [line.strip()[2:].strip() for line in (match.group(1) if match else "").splitlines()
            if line.strip().startswith("- ")][:20]


def more_info(new_installer: bool, tag_message: str = "") -> str:
    """"Additional information", at the bottom of a release: the options of addinfo.md that fit this version,
    and its MORE_INFO ("None": nothing). The Discord bot's post has it from there (moreInfo in
    cloudflare/src/bot.js). Under it, not shown: what the next version compares with."""
    version = re.search(r'^APP_VERSION = "([^"]+)"', (ROOT / "app" / "updater.py").read_text(encoding="utf-8"), re.M)
    before = addinfo.stable_before(version[1] if version else "")
    versions = addinfo.Versions(before, new_installer=new_installer, message=tag_message) if before else None
    lines = addinfo.additional_information(versions)
    return "\n\n".join(filter(None, ["\n".join(lines) or "None", versions.site_mark() if versions else ""]))


def beta_pack(version: str, base_tag: str, out: Path, kind: str = "beta") -> Path:
    """A beta pack (kind "beta"), or a stable update pack (kind "patch": the newest stable
    for people who have BASE_TAG installed)."""
    base = base_tag.lstrip("vV")
    pack = out / "pack"
    shutil.rmtree(out, ignore_errors=True)
    pack.mkdir(parents=True)
    changes = []
    for line in _git("diff", "--no-renames", "--name-status", base_tag, "HEAD", "--", "app/").splitlines():
        status, _, path = line.partition("\t")
        changes.append((status.strip()[:1], path.strip()))
    removed_ui: list[str] = []
    wanted: dict[str, Path] = {}
    for status, path in changes:
        if path in PACK_SKIP and kind == "patch":
            raise CantPack(f"{path} changed (the launcher only updates with the whole app)")
        if path in PACK_SKIP or path.startswith("app/__pycache__/"):
            continue
        if path in PACK_NEVER:
            raise CantPack(f"{path} changed")
        if path == "app/requirements.txt":
            continue
        if path.startswith("app/ui/"):
            rel = "ui/" + path[len("app/ui/"):]
            if status == "D":
                removed_ui.append(rel)
            else:
                wanted[rel] = ROOT / path
        elif re.fullmatch(r"app/[A-Za-z0-9_]+\.py", path):
            if status != "D":
                wanted["app/" + path[len("app/"):]] = ROOT / path
        else:
            raise CantPack(f"{path} changed (only GD Quiet's code, the page and libraries can be sent)")
    for path in PACK_ALWAYS:
        wanted["app/" + path[len("app/"):]] = ROOT / path
    old_req = _requirements(_git("show", f"{base_tag}:app/requirements.txt"))
    new_req = _requirements((ROOT / "app" / "requirements.txt").read_text(encoding="utf-8"))
    for name, spec in sorted(new_req.items()):
        if old_req.get(name) != spec:
            for src, rel in _package_files(name):
                wanted["site/" + rel] = src
    for rel, src in sorted(wanted.items()):
        dest = pack / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    files = {}
    for rel in sorted(wanted):
        data = (pack / rel).read_bytes()
        files[rel] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    full = ROOT / "dist" / "GDQuiet-App.zip"
    notes = (ROOT / "app" / "updater.py").read_text(encoding="utf-8")
    manifest = {
        "format": 1,
        "kind": kind,
        "version": version,
        "base": base,
        "features": _features(notes) if kind == "beta" else _notes(notes),
        "files": files,
        "removed_ui": sorted(removed_ui),
        "full_size": full.stat().st_size if full.is_file() else 0,
    }
    (pack / "beta.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    zip_path = out / (f"GDQuiet-Beta-{base}.zip" if kind == "beta" else f"GDQuiet-Patch-{base}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(pack.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(pack).as_posix())
    total = sum(f["size"] for f in files.values())
    print(f"{'Beta pack' if kind == 'beta' else 'Update pack'} {version} on {base}: {len(files)} files, {total // 1024} KB "
          f"({zip_path.stat().st_size // 1024} KB zipped)")
    return zip_path


def addon_pack(source: Path, version: str, out: Path) -> Path:
    """The add-on in `source` (addons/<id>: addon.json, app/*.py, ui/...) as a pack:
    GDQuiet-Addon-<id>-<version>.zip, with its beta.json (kind "addon", app/addons.py).
    Its page files go in ui/addons/<id>/; it never replaces a file of the app."""
    meta = json.loads((source / "addon.json").read_text(encoding="utf-8"))
    addon_id = str(meta.get("id") or "")
    if addon_id != source.name:
        raise CantPack(f"addon.json says id {addon_id!r}, but its folder is {source.name!r}")
    if str(meta.get("version") or "") != version:
        raise CantPack(f"addon.json says version {meta.get('version')}, not {version}")
    pack = out / "pack"
    shutil.rmtree(out, ignore_errors=True)
    pack.mkdir(parents=True)
    wanted: dict[str, Path] = {}
    for path in sorted((source / "app").glob("*.py")):
        if (ROOT / "app" / path.name).exists():
            raise CantPack(f"app/{path.name} is a part of the app: an add-on can't replace it")
        wanted[f"app/{path.name}"] = path
    for path in sorted((source / "ui").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            wanted[f"ui/addons/{addon_id}/" + path.relative_to(source / "ui").as_posix()] = path
    files = {}
    for rel, src in sorted(wanted.items()):
        dest = pack / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        data = dest.read_bytes()
        files[rel] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    manifest = {k: v for k, v in meta.items() if k != "files"}   # (all of it: its tabs, scripts, notes...)
    manifest["files"] = files
    (pack / "beta.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    zip_path = out / f"GDQuiet-Addon-{addon_id}-{version}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(pack.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(pack).as_posix())
    total = sum(f["size"] for f in files.values())
    print(f"Add-on {addon_id} {version}: {len(files)} files, {total // 1024} KB ({zip_path.stat().st_size // 1024} KB zipped)")
    return zip_path


def released_together(tag_message: str) -> list[str]:
    """The tags in the "Released together:" line release.py puts in an add-on tag's message."""
    found = re.search(r"^Released together:(.*)$", tag_message, re.M)
    tags = found.group(1).split() if found else []
    if not all(re.fullmatch(r"v\d+\.\d+\.\d+-[a-z][a-z0-9]*", t) for t in tags):
        raise CantPack("the tag's Released together line has something that isn't an add-on's tag")
    return tags


def addon_notes(source: Path, out: Path, tag_message: str = "") -> None:
    """For an add-on's release: notes.txt (its "What's New") and marker.txt, the line in its
    release notes the Add-ons tab reads (app_addons.MARKER): its id, name, description,
    icon and hooks. Released with others: a second line naming them all, so the Discord bot
    makes one post and one ping (cloudflare/src/bot.js, releasedTogether)."""
    meta = json.loads((source / "addon.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    (out / "notes.txt").write_text("".join(f"- {n}\n" for n in meta.get("notes") or []) or "- First version\n", encoding="utf-8")
    tab = meta.get("tab") if isinstance(meta.get("tab"), dict) else {}
    marker = {"id": meta.get("id"), "name": meta.get("name"), "description": meta.get("description") or "",
              "icon": tab.get("icon") or "", "hooks": meta.get("hooks"), "beta": meta.get("beta") is True,
              "beta_reason": meta.get("beta_reason") or "", "requires": [str(r) for r in meta.get("requires") or []][:8],
              "progress": {k: (meta.get("progress") or {}).get(k) is True for k in ("reviewed", "tested")}}
    text = json.dumps(marker, ensure_ascii=False, separators=(",", ":"))
    if "-->" in text:
        raise CantPack("the add-on's details can't have --> in them")
    together = released_together(tag_message)
    more = f"<!-- gdquiet-together {json.dumps(together)} -->\n" if len(together) > 1 else ""
    (out / "marker.txt").write_text(f"<!-- gdquiet-addon {text} -->\n{more}", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:2] == ["fingerprint"]:
        print(fingerprint())
    elif sys.argv[1:2] == ["package"] and len(sys.argv) == 3:
        package(sys.argv[2].lstrip("vV"))
    elif sys.argv[1:2] == ["bake-version"] and len(sys.argv) == 3:
        bake_version(sys.argv[2])
    elif sys.argv[1:2] == ["more-info"] and len(sys.argv) in (4, 5):
        message = Path(sys.argv[4]).read_text(encoding="utf-8") if len(sys.argv) == 5 else ""
        Path(sys.argv[3]).write_text(more_info(sys.argv[2] == "true", message) + "\n", encoding="utf-8")
    elif sys.argv[1:2] == ["addon-pack"] and len(sys.argv) == 5:
        try:
            addon_pack(Path(sys.argv[2]), sys.argv[3].lstrip("vV").split("-")[0], Path(sys.argv[4]))
        except CantPack as exc:
            print(f"No add-on: {exc}")
            sys.exit(2)
    elif sys.argv[1:2] == ["addon-notes"] and len(sys.argv) in (4, 5):
        try:
            message = Path(sys.argv[4]).read_text(encoding="utf-8") if len(sys.argv) == 5 else ""
            addon_notes(Path(sys.argv[2]), Path(sys.argv[3]), message)
        except CantPack as exc:
            print(f"No add-on: {exc}")
            sys.exit(2)
    elif sys.argv[1:2] in (["beta-pack"], ["patch-pack"]) and len(sys.argv) == 5:
        kind = "beta" if sys.argv[1] == "beta-pack" else "patch"
        try:
            beta_pack(sys.argv[2].lstrip("vV"), sys.argv[3], Path(sys.argv[4]), kind=kind)
        except CantPack as exc:
            print(f"No {'beta' if kind == 'beta' else 'update'} pack: {exc}")
            raise SystemExit(3)
    else:
        raise SystemExit(__doc__)
