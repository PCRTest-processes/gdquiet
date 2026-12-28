"""Settings > Creator tools: only for GD Quiet's developer (the Discord account in
OWNER_USERNAMES, signed in through Settings > Discord account). Everything about releases,
GitHub and GD Quiet's online services in one place, plus installing any released version
to test it.

The sign-in only decides whether the tab shows. Nothing in it is secret, and only Going back
(below) changes anything for players, which needs the admin key too: the read-only parts use public APIs (GitHub's, GD Quiet's helper),
and the players' reports and stats need the helper's admin key, read from the developer's
own %USERPROFILE%\\.gdquiet-admin-key on this PC (never in GD Quiet, the repo or its
settings; only ever sent to GD Quiet's helper, over HTTPS). A PC without that file just
doesn't show them. Links and folders it opens are a fixed list.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import shutil
import subprocess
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
from updater import APP_VERSION, GITHUB_REPO, is_newer_version, is_prerelease_version, launcher_path

OWNER_USERNAMES = ("couskody",)
GITHUB_API = f"https://api.github.com/repos/{GITHUB_REPO}"
GITHUB_WEB = f"https://github.com/{GITHUB_REPO}"
OWNER_CACHE_S = 90.0
GO_BACK_URL = f"{API_BASE}/v1/admin/go-back"
OWNER_TIMEOUT_S = 8.0
LAUNCHER_API_DOWN, LAUNCHER_API_SKIP_S = "helper-down.txt", 12 * 3600   # (as in launcher.py)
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
             error_body_is_data: bool = False, send: dict[str, Any] | None = None) -> Any:
    """GET `url` as JSON (with `send`: POST that). An error answer raises, saying what the server said (GitHub's
    "API rate limit exceeded" was shown as no builds and no pull requests). Only where an
    error answer IS the data (the helper's /health: 503 with its checks) is it returned."""
    request = urllib.request.Request(url, data=None if send is None else json.dumps(send).encode("utf-8"),
                                     headers={"User-Agent": "GDQuiet (creator tools)", "Accept": "application/json",
                                              **({} if send is None else {"Content-Type": "application/json"}), **(headers or {})})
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


def held_back(releases: Any, good: str, bad: str) -> list[dict[str, Any]]:
    """The versions after `good` up to `bad`, out of GitHub's list."""
    return [r for r in releases if isinstance(r, dict) and re.fullmatch(r"v\d+\.\d+\.\d+", str(r.get("tag_name") or ""))
            and is_newer_version(r["tag_name"], good) and not is_newer_version(r["tag_name"], bad)]


def mark_on_github(good: str, bad: str, held: bool, newest: str = "") -> str:
    """Mark the versions held back as pre-releases on GitHub (or as normal ones again), with the GitHub program
    signed in on this PC: the app and the launcher ask GitHub while GD Quiet's server is down, and never take a
    pre-release. What went wrong, or ""."""
    try:
        found: list[dict[str, Any]] = []
        for page in range(1, 11):   # (every add-on version is a release too: a round of them is a page)
            got = expect(get_json(f"{GITHUB_API}/releases?per_page=100&page={page}"), list, "GitHub's releases")
            found += held_back(got, good, bad)
            if len(got) < 100 or any(isinstance(r, dict) and r.get("tag_name") == good for r in got):
                break
        tags = [str(r["tag_name"]) for r in found if bool(r.get("prerelease")) != held]
        if not tags:
            return f"{bad} isn't on GitHub" if held and not found else ""
        gh = shutil.which("gh") or str(Path(os.environ.get("ProgramFiles") or r"C:\Program Files") / "GitHub CLI" / "gh.exe")
        edits = [[tag, f"--prerelease={'true' if held else 'false'}"] for tag in tags]
        latest = good if held else newest if newest in tags else ""
        if latest:
            edits.append([latest, "--latest"])
        for what in edits:
            done = subprocess.run([gh, "release", "edit", *what, "--repo", GITHUB_REPO], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", stdin=subprocess.DEVNULL, timeout=40, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if done.returncode:
                return f"{what[0]}: " + (" ".join((done.stderr or "").split())[:200] or f"gh said {done.returncode}")
    except FileNotFoundError:
        return "the GitHub program (gh) isn't on this PC"
    except Exception as exc:
        return str(exc) or exc.__class__.__name__
    return ""


def expect(value: Any, kind: type, what: str) -> Any:
    """`value` if it's the kind of answer expected, else an error saying so."""
    if not isinstance(value, kind):
        raise RuntimeError(f"unexpected answer for {what}")
    return value


def ask_github_next() -> None:
    """The launcher's next start asks GitHub for the versions, not GD Quiet's server, which leaves out the ones held
    back: its own note that the server didn't answer (launcher.py), good for a few minutes."""
    path = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "GDQuiet" / LAUNCHER_API_DOWN
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(time.time() - LAUNCHER_API_SKIP_S + 300), encoding="utf-8")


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
            jobs["go_back"] = lambda: expect(get_json(GO_BACK_URL, headers={"Authorization": f"Bearer {key}"}), dict, "going back")
        out: dict[str, Any] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futures = {name: pool.submit(job) for name, job in jobs.items()}
            for name, future in futures.items():
                try:
                    out[name] = future.result(timeout=OWNER_TIMEOUT_S + 4)
                except Exception as exc:
                    out[name] = {"error": str(exc) or exc.__class__.__name__}
        rows, held = out.get("releases"), (out.get("go_back") or {}).pop("held", None)
        if isinstance(rows, list) and isinstance(held, list):   # (not in what's offered: still here, to install and find the bug)
            have = {r["tag"] for r in rows}
            rows += [{**release_row(r), "held": True} for r in held if isinstance(r, dict) and str(r.get("tag_name") or "") not in have]
            if len(rows) > len(have):
                rows.sort(key=lambda r: r["published_at"], reverse=True)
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

    def owner_go_back(self, tag: Any = "", broken: Any = "", message: Any = "") -> dict[str, Any]:
        """Let players go back to `tag` from `broken`, the newest version, which stops being offered (the server says no
        if a newer one came out meanwhile). It never moves anyone: whoever has the broken version gets a button
        (app_updates.py)."""
        if not tag or not broken:
            return {"ok": False, "error": "say which version to go back to, and which one is broken"}
        return self._owner_back(str(tag), str(broken), str(message or ""))

    def owner_go_back_off(self) -> dict[str, Any]:
        """The version held back is offered to everyone again."""
        return self._owner_back("", "", "")

    def _owner_back(self, tag: str, broken: str, message: str) -> dict[str, Any]:
        key = read_admin_key()
        if not self._is_owner() or not key:
            return {"ok": False, "error": "This needs the admin key file on this PC."}
        ask = lambda send=None: expect(get_json(GO_BACK_URL, headers={"Authorization": f"Bearer {key}"}, send=send), dict, "going back")
        note = ""
        try:
            if tag:
                got = ask({"from": broken, "to": tag, "message": message})
                on = got.get("on") or {}
                wrong = mark_on_github(str(on.get("good") or tag), str(on.get("bad") or ""), True)
                if wrong:
                    note = f"It's on, but GitHub still offers the broken version, for whenever GD Quiet's server is down: {wrong}"
            else:   # (GitHub first: once it's off here, nothing says which versions were marked there)
                was = ask()
                on = was.get("on") or {}
                wrong = mark_on_github(on["good"], on["bad"], False, str(was.get("newest") or "")) if on else ""
                if wrong:
                    return {"ok": False, "error": f"it's still marked as a pre-release on GitHub: {wrong}"}
                got = ask({"off": True})
        except Exception as exc:
            return {"ok": False, "error": str(exc) or exc.__class__.__name__}
        log().info("Creator tools: %s", f"players can go back to {tag}" if tag else "going back is off")
        with self._owner_lock:
            self._owner_cache = None   # (the releases offered changed too)
        return {"ok": True, "note": note, **got}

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
        if row.get("held"):
            try:
                ask_github_next()
            except OSError as exc:
                self._footer_message = f"{tag} is held back, and the launcher couldn't be told to get it from GitHub: {exc}"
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
