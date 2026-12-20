"""Settings > Creator tools: only for GD Quiet's developer (the Discord account in
OWNER_USERNAMES, signed in through Settings > Discord account). Everything about releases,
GitHub and GD Quiet's online services in one place, plus installing any released version
to test it.

The sign-in only decides whether the tab shows. Nothing in it is secret or can change
anything for players: the read-only parts use public APIs (GitHub's, GD Quiet's helper),
and the players' reports and stats need the helper's admin key, read from the developer's
own %USERPROFILE%\\.gdquiet-admin-key on this PC (never in GD Quiet, the repo or its
settings; only ever sent to GD Quiet's helper, over HTTPS). A PC without that file just
doesn't show them. Links and folders it opens are a fixed list.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import concurrent.futures
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

import beta_overlay
from app_helpers import AppPart
from config import app_data_dir
from diagnostics import log
from online_api import API_BASE
from updater import APP_VERSION, GITHUB_REPO, is_prerelease_version, launcher_path

OWNER_USERNAMES = ("couskody",)
GITHUB_API = f"https://api.github.com/repos/{GITHUB_REPO}"
GITHUB_WEB = f"https://github.com/{GITHUB_REPO}"
OWNER_CACHE_S = 90.0
OWNER_TIMEOUT_S = 8.0
OWNER_LINKS: dict[str, str] = {
    "repo": GITHUB_WEB,
    "actions": f"{GITHUB_WEB}/actions",
    "releases": f"{GITHUB_WEB}/releases",
    "issues": f"{GITHUB_WEB}/issues",
    "pulls": f"{GITHUB_WEB}/pulls",
    "installer": f"{GITHUB_WEB}/releases/tag/installer",
    "website": "https://plugtopower.com/gdquiet",
    "status": "https://gd-quiet-status.instatus.com",
    "admin": f"{API_BASE}/admin",
    "instatus": "https://dashboard.instatus.com",
    "cloudflare": "https://dash.cloudflare.com",
    "supabase": "https://supabase.com/dashboard",
    "defender": "https://www.microsoft.com/en-us/wdsi/filesubmission",
}


def admin_key_file() -> Path:
    return Path(os.environ.get("USERPROFILE") or str(Path.home())) / ".gdquiet-admin-key"


def read_admin_key() -> str:
    """The key in the developer's file, or "". Windows PowerShell's `>` and Out-File save
    UTF-16 with a byte-order mark, Notepad can add a UTF-8 one: both are read. Anything
    that isn't plain printable text (it goes in an HTTP header) counts as no key."""
    try:
        raw = admin_key_file().read_bytes()
    except OSError:
        return ""
    try:
        text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
    except (UnicodeError, ValueError):
        return ""
    key = "".join(text.replace("\ufeff", "").split())
    return key if key and all(33 <= ord(c) < 127 for c in key) else ""


def get_json(url: str, headers: dict[str, str] | None = None, timeout: float = OWNER_TIMEOUT_S,
             error_body_is_data: bool = False) -> Any:
    """GET `url` as JSON. An error answer raises, saying what the server said (GitHub's
    "API rate limit exceeded" was shown as no builds and no pull requests). Only where an
    error answer IS the data (the helper's /health: 503 with its checks) is it returned."""
    request = urllib.request.Request(url, headers={"User-Agent": "GDQuiet (creator tools)", "Accept": "application/json",
                                                   **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except Exception:
            body = None
        if error_body_is_data and isinstance(body, dict):
            return body
        said = body.get("message") or body.get("error") if isinstance(body, dict) else ""
        raise RuntimeError(f"HTTP {exc.code}" + (f": {str(said)[:120]}" if said else "")) from exc


def expect(value: Any, kind: type, what: str) -> Any:
    """`value` if it's the kind of answer expected, else an error saying so."""
    if not isinstance(value, kind):
        raise RuntimeError(f"unexpected answer for {what}")
    return value


def release_row(r: dict[str, Any]) -> dict[str, Any]:
    names = [str(a.get("name") or "") for a in r.get("assets") or [] if isinstance(a, dict)]
    setup = next((a for a in r.get("assets") or [] if isinstance(a, dict) and a.get("name") == "GDQuiet-Setup.exe"), {})
    return {
        "tag": str(r.get("tag_name") or ""),
        "prerelease": bool(r.get("prerelease")),
        "published_at": str(r.get("published_at") or ""),
        "has_app": "GDQuiet-App.zip" in names,
        "beta_pack": next((n for n in names if n.startswith("GDQuiet-Beta-")), ""),
        "patches": sorted(n for n in names if n.startswith("GDQuiet-Patch-")),
        "setup": str(setup.get("digest") or "").replace("sha256:", "")[:12],
        "url": f"{GITHUB_WEB}/releases/tag/{r.get('tag_name')}",
    }


class OwnerMixin(AppPart):
    _owner_lock = threading.Lock()
    _owner_cache: tuple[float, dict[str, Any]] | None = None

    def _is_owner(self) -> bool:
        """The developer's Discord account is signed in (Settings > Discord account)."""
        try:
            user = (self.auth.to_state() or {}).get("user") or {}
        except Exception:
            return False
        return str(user.get("username") or "").strip().lower() in OWNER_USERNAMES

    def _owner_local(self) -> dict[str, Any]:
        patch = beta_overlay.state.get("patch") or {}
        launcher = launcher_path()
        launcher_version = ""
        if launcher is not None:
            try:
                launcher_version = (launcher.parent / "launcher_version.txt").read_text(encoding="utf-8").strip()
            except OSError:
                launcher_version = "1 (or not updated yet)"
        local = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "GDQuiet"
        return {
            "version": APP_VERSION,
            "kind": "beta" if is_prerelease_version(APP_VERSION) else "stable",
            "beta_pack": beta_overlay.state.get("version") if beta_overlay.state.get("active") else "",
            "update_pack": patch.get("version") if patch.get("active") else "",
            "base": beta_overlay.state.get("running_base") or "",
            "under_pack": self._owner_under_pack(),   # (its Install would bring the pack back: hidden)
            "launcher": launcher_version,
            "launcher_path": str(launcher) if launcher else "",
            "packaged": launcher is not None,
            "python": sys.version.split()[0],
            "data_dir": str(app_data_dir()),
            "local_dir": str(local),
            "admin_key": bool(read_admin_key()),
        }

    def _owner_fetch(self) -> dict[str, Any]:
        """Everything the tab shows from the internet, asked for at the same time."""
        key = read_admin_key()
        jobs = {
            "health": lambda: expect(get_json(f"{API_BASE}/health", error_body_is_data=True), dict, "the helper's health"),
            "status": lambda: expect(get_json(f"{API_BASE}/v1/status"), dict, "the status"),
            "releases": lambda: [release_row(r) for r in expect(
                get_json(f"{API_BASE}/v1/releases?per_page=12&lite=1&links=2"), list, "the releases") if isinstance(r, dict)],
            "runs": lambda: [{
                "name": run.get("name"), "title": run.get("display_title"), "branch": run.get("head_branch"),
                "status": run.get("status"), "conclusion": run.get("conclusion"),
                "at": run.get("created_at"), "url": run.get("html_url"),
            } for run in expect(expect(get_json(f"{GITHUB_API}/actions/runs?per_page=8"), dict, "the builds")
                                .get("workflow_runs"), list, "the builds") if isinstance(run, dict)],
            "pulls": lambda: [{
                "number": p.get("number"), "title": p.get("title"), "by": (p.get("user") or {}).get("login"),
                "url": p.get("html_url"),
            } for p in expect(get_json(f"{GITHUB_API}/pulls?state=open&per_page=10"), list, "the pull requests")
                if isinstance(p, dict)],
            "repo": lambda: (lambda repo: {k: repo.get(k) for k in ("open_issues_count", "stargazers_count", "forks_count")})(
                expect(get_json(GITHUB_API), dict, "the repo")),
        }
        if key:
            jobs["admin"] = lambda: expect(get_json(f"{API_BASE}/v1/admin/summary", headers={"Authorization": f"Bearer {key}"}),
                                           dict, "the reports")
        out: dict[str, Any] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futures = {name: pool.submit(job) for name, job in jobs.items()}
            for name, future in futures.items():
                try:
                    out[name] = future.result(timeout=OWNER_TIMEOUT_S + 4)
                except Exception as exc:
                    out[name] = {"error": str(exc) or exc.__class__.__name__}
        admin = out.get("admin")
        if isinstance(admin, dict) and "error" not in admin:
            # Only what the tab shows (the totals and the newest reports).
            out["admin"] = {"totals": admin.get("totals") or {}, "reports": (admin.get("reports") or [])[:10],
                            "versions": (admin.get("versions") or [])[:6]}
        return out

    def get_owner_info(self, refresh: Any = False) -> dict[str, Any]:
        if not self._is_owner():
            return {"owner": False}
        with self._owner_lock:
            cached = self._owner_cache
            if refresh or cached is None or time.monotonic() - cached[0] > OWNER_CACHE_S:
                cached = (time.monotonic(), self._owner_fetch())
                self._owner_cache = cached
        return {"owner": True, "local": self._owner_local(), "links": sorted(OWNER_LINKS),
                "fetched_at": time.time() - (time.monotonic() - cached[0]), **cached[1]}

    def owner_install(self, tag: Any) -> dict[str, Any]:
        """Install exactly this released version (the whole app, through the launcher), to
        test it. Only versions whose release has the whole app."""
        if not self._is_owner() or not isinstance(tag, str):
            return self.get_state()
        if self._updating or self._checking_updates:
            self._footer_message = "An update is already running: install from here once it's done."
            return self.get_state()
        under = self._owner_under_pack()
        if under and tag.lstrip("vV") == under:
            self._footer_message = (f"v{under} is already under this copy, with a pack on top: installing it would bring the pack "
                                    "straight back. To test plain stable, use Settings > Beta updates > Go back to stable.")
            return self.get_state()
        releases = ((self._owner_cache or (0.0, {}))[1]).get("releases")
        row = next((r for r in releases if r.get("tag") == tag), None) if isinstance(releases, list) else None
        if row is None or not row.get("has_app"):
            self._footer_message = f"{tag} can't be installed from here (it has no whole app: a beta pack goes through Beta updates)."
            return self.get_state()
        if launcher_path() is None:
            self._footer_message = "Installing a version needs GD Quiet installed with its launcher (not run from the code)."
            return self.get_state()
        log().info("Creator tools: installing %s", tag)
        self._updating = True   # (like every update: no second one starts meanwhile)
        self._restart_for_packs(tag.lstrip("vV"), self._update_btn_text, target_tag=tag)
        return self.get_state()

    @staticmethod
    def _owner_under_pack() -> str:
        """The installed app's version while a beta or update pack runs on top of it, else ""
        (reinstalling that version puts the same pack back: beta_overlay.activate())."""
        patch = beta_overlay.state.get("patch") or {}
        if beta_overlay.state.get("active") or patch.get("active"):
            return str(beta_overlay.state.get("running_base") or patch.get("base") or "")
        return ""

    def owner_open(self, what: Any) -> bool:
        """Open one of the tab's links or folders (a fixed list), or a page of GD Quiet's own
        GitHub repo (a release, a build, a pull request)."""
        if not self._is_owner() or not isinstance(what, str):
            return False
        if what in OWNER_LINKS:
            webbrowser.open(OWNER_LINKS[what])
            return True
        if what.startswith(GITHUB_WEB + "/") and len(what) < 300 and not any(c in what for c in ' "<>\\\n'):
            webbrowser.open(what)
            return True
        local = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "GDQuiet"
        places = {"data": app_data_dir(), "local": local, "launcher_log": local / "launcher.log",
                  "app_log": app_data_dir() / "gdquiet.log"}
        target = places.get(what)
        if target is None or not target.exists():
            return False
        try:
            os.startfile(str(target))   # (Windows: the folder in Explorer, a log in its editor)
            return True
        except OSError:
            return False
