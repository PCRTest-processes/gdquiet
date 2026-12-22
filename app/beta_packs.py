"""Finding, downloading and staging beta packs (see beta_overlay.py for what a pack is).

A beta release whose build could make a pack carries GDQuiet-Beta-<stable version>.zip:
only what the beta changes, for that exact stable version. A downloaded pack is checked
(GitHub's SHA-256 for the zip, then every file against its beta.json) and put in
%LOCALAPPDATA%\\GDQuiet\\beta.next; beta_overlay.activate() moves it into place the
next time GD Quiet starts (never under a running GD Quiet)."""

from __future__ import annotations

import hashlib
import re
import shutil
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

import beta_overlay

PACK_RE = re.compile(r"^GDQuiet-Beta-(\d+(?:\.\d+)*)\.zip$")
# A beta add-on (addons.py): GDQuiet-Addon-<id>-<its version>.zip, on a release tagged
# v<its version>-beta, made once and used on every stable version.
ADDON_RE = re.compile(r"^GDQuiet-Addon-([a-z][a-z0-9_]*)-(\d+\.\d+\.\d+)\.zip$")
PATCH_RE = re.compile(r"^GDQuiet-Patch-(\d+(?:\.\d+)*)\.zip$")
DOWNLOAD_PREFIX = "https://github.com/PCRTest-processes/gdquiet/releases/download/"
MAX_PACK_BYTES = 60 * 1024 * 1024
APP_ASSET = "GDQuiet-App.zip"


class PackError(RuntimeError):
    pass


def pack_asset(release: Any, pattern: Any = None, base: str = "") -> dict[str, Any] | None:
    """A release's beta pack (or, with PATCH_RE and `base`, its update pack for that
    installed version): {"base", "url", "sha256", "size", "name"} (None: it has none, or it
    can't be checked)."""
    if not isinstance(release, dict):
        return None
    for asset in release.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        match = (pattern or PACK_RE).match(name)
        if not match or (base and match.group(1) != base):
            continue
        digest = str(asset.get("digest") or "")
        url = str(asset.get("browser_download_url") or "")
        if not digest.lower().startswith("sha256:") or not url.startswith(DOWNLOAD_PREFIX):
            return None
        return {"base": match.group(1), "url": url, "sha256": digest[7:].strip().lower(),
                "size": int(asset.get("size") or 0), "name": name}
    return None


def addon_asset(release: Any) -> dict[str, Any] | None:
    """A release's beta add-on: {"id", "version", "url", "sha256", "size", "name"} (None: it
    has none, or it can't be checked)."""
    if not isinstance(release, dict) or release.get("draft"):
        return None
    for asset in release.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        match = ADDON_RE.fullmatch(str(asset.get("name") or ""))
        if not match:
            continue
        digest = str(asset.get("digest") or "")
        url = str(asset.get("browser_download_url") or "")
        if not digest.lower().startswith("sha256:") or not url.startswith(DOWNLOAD_PREFIX):
            return None
        return {"id": match.group(1), "version": match.group(2), "url": url, "sha256": digest[7:].strip().lower(),
                "size": int(asset.get("size") or 0), "name": str(asset["name"]), "base": ""}
    return None


def asset_size(release: Any, name: str) -> int:
    for asset in (release or {}).get("assets") or [] if isinstance(release, dict) else []:
        if isinstance(asset, dict) and asset.get("name") == name:
            return int(asset.get("size") or 0)
    return 0


def download(pack: dict[str, Any], dest: Path, progress: Callable[[int, int], None] | None = None,
             timeout_s: float = 30.0) -> Path:
    """Download a pack's zip to `dest` and check its size and SHA-256. Raises PackError."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    hasher, done = hashlib.sha256(), 0
    total = int(pack.get("size") or 0)
    req = urllib.request.Request(str(pack["url"]), headers={"User-Agent": "GDQuiet-BetaPack"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp, part.open("wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                done += len(chunk)
                if done > MAX_PACK_BYTES:
                    raise PackError("The download is far bigger than it should be.")
                out.write(chunk)
                hasher.update(chunk)
                if progress:
                    progress(done, total)
        if total and done != total:
            raise PackError("The download didn't finish.")
        if hasher.hexdigest() != str(pack["sha256"]).lower():
            raise PackError("The download didn't match GitHub's checksum, so it wasn't used.")
        part.replace(dest)
        return dest
    except PackError:
        part.unlink(missing_ok=True)
        raise
    except Exception as exc:
        part.unlink(missing_ok=True)
        raise PackError(f"Couldn't download it: {exc}") from exc


def patch_asset(release: Any, built: str) -> dict[str, Any] | None:
    """A stable release's update pack for the installed version `built`, if it has one."""
    return pack_asset(release, PATCH_RE, built) if built else None


def stage(zip_path: Path, version: str, base: str, root: Path | None = None, kind: str = "beta",
          addon_id: str = "") -> dict[str, Any]:
    """Unpack a downloaded pack into beta.next (an update pack: patch.next), used from the
    next start. Returns its beta.json. Raises PackError (nothing is left behind)."""
    root = root or beta_overlay.data_dir()
    if kind == "addon" and addon_id:   # (an add-on: its own waiting folder, addons.next/<id>)
        next_name = f"{beta_overlay.ADDONS_NEXT}/{addon_id}"
    else:
        next_name = beta_overlay.PATCH_NEXT_DIR if kind == "patch" else beta_overlay.NEXT_DIR
    tmp = root / (next_name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        tmp.mkdir(parents=True)
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.infolist():
                name = member.filename.replace("\\", "/").rstrip("/")
                if name and not beta_overlay._safe(name):
                    raise PackError("The download contains an unsafe file path.")
            zf.extractall(tmp)
        manifest, why = beta_overlay.check_addon(tmp) if kind == "addon" else beta_overlay.check_pack(tmp, base)
        if manifest is None:
            raise PackError(why)
        if str(manifest.get("version") or "") != version:
            raise PackError("The download's version doesn't match its release.")
        if manifest.get("kind", "beta") != kind:
            raise PackError("That isn't the kind of pack its name says.")
        if addon_id and str(manifest.get("id") or "") != addon_id:
            raise PackError("That isn't the add-on its name says.")
        nxt = root / next_name
        shutil.rmtree(nxt, ignore_errors=True)
        nxt.parent.mkdir(parents=True, exist_ok=True)
        tmp.rename(nxt)
        return manifest
    except PackError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        raise PackError(f"Couldn't unpack it: {exc}") from exc


def staged(root: Path | None = None, kind: str = "beta", addon_id: str = "") -> dict[str, Any] | None:
    """The beta.json of a pack waiting for the next start, if any (an add-on: its own)."""
    if addon_id:
        return beta_overlay.read_manifest((root or beta_overlay.data_dir()) / beta_overlay.ADDONS_NEXT / addon_id)
    name = beta_overlay.PATCH_NEXT_DIR if kind == "patch" else beta_overlay.NEXT_DIR
    return beta_overlay.read_manifest((root or beta_overlay.data_dir()) / name)


def whats_new(body: str) -> list[str]:
    """A release's own notes as lines (the "What's New" list of its GitHub page)."""
    text = str(body or "")
    if "### What's New" in text:
        text = text.split("### What's New", 1)[1]
    text = text.split("\n---", 1)[0]
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith(("- ", "* ")):
            lines.append(line[2:].strip())
    return lines[:20]
