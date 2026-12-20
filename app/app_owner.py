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
    try:
        return "".join(admin_key_file().read_text(encoding="utf-8").split())
    except OSError:
        return ""


def get_json(url: str, headers: dict[str, str] | None = None, timeout: float = OWNER_TIMEOUT_S) -> Any:
    """GET `url` as JSON. A non-200 answer with a JSON body (the helper's /health says 503
    with its checks) is returned too; anything else raises."""
    request = urllib.request.Request(url, headers={"User-Agent": "GDQuiet (creator tools)", "Accept": "application/json",
                                                   **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode("utf-8"))
        except Exception:
            raise RuntimeError(f"HTTP {exc.code}") from exc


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
            "health": lambda: get_json(f"{API_BASE}/health"),
            "status": lambda: get_json(f"{API_BASE}/v1/status"),
            "releases": lambda: [release_row(r) for r in get_json(f"{API_BASE}/v1/releases?per_page=12&lite=1&links=2")
                                 if isinstance(r, dict)],
            "runs": lambda: [{
                "name": run.get("name"), "title": run.get("display_title"), "branch": run.get("head_branch"),
                "status": run.get("status"), "conclusion": run.get("conclusion"),
                "at": run.get("created_at"), "url": run.get("html_url"),
            } for run in (get_json(f"{GITHUB_API}/actions/runs?per_page=8") or {}).get("workflow_runs", [])],
            "pulls": lambda: [{
                "number": p.get("number"), "title": p.get("title"), "by": (p.get("user") or {}).get("login"),
                "url": p.get("html_url"),
            } for p in get_json(f"{GITHUB_API}/pulls?state=open&per_page=10") or []],
            "repo": lambda: (lambda repo: {k: repo.get(k) for k in ("open_issues_count", "stargazers_count", "forks_count")})(
                get_json(GITHUB_API) or {}),
        }
        if key:
            jobs["admin"] = lambda: get_json(f"{API_BASE}/v1/admin/summary", headers={"Authorization": f"Bearer {key}"})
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
        releases = ((self._owner_cache or (0.0, {}))[1]).get("releases")
        row = next((r for r in releases if r.get("tag") == tag), None) if isinstance(releases, list) else None
        if row is None or not row.get("has_app"):
            self._footer_message = f"{tag} can't be installed from here (it has no whole app: a beta pack goes through Beta updates)."
            return self.get_state()
        if launcher_path() is None:
            self._footer_message = "Installing a version needs GD Quiet installed with its launcher (not run from the code)."
            return self.get_state()
        log().info("Creator tools: installing %s", tag)
        self._restart_for_packs(tag.lstrip("vV"), self._update_btn_text, target_tag=tag)
        return self.get_state()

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
