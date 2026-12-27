"""The app's side of add-ons (addons.py): the Add-ons tab (what's out there, installing,
updating, removing), starting the add-ons in use, and the hooks they plug into (their tabs
on the page, calls from their pages, muting, events, rules, tick).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any

import addons
import beta_overlay
import beta_packs
import online_api
from app_helpers import AppPart
from diagnostics import log
from updater import RELEASES_LIST_API_URL, is_newer_version, launcher_path, restart_through_launcher

MAX_CALL_ARGS = 8
TICK_S = 2.0
LOOK_BACK_S = 12 * 3600   # past the newest releases for add-ons: at most this often
LOOK_BACK_PAGES = 9
# The newest releases come 30 at a time from GD Quiet's helper (100 from GitHub): a list that
# long may have more behind it.
FULL_PAGE = 30
GITHUB_PAGE = 100
OLDER_FILE = "addon-releases-older.json"   # (in GD Quiet's settings folder)
HELPER_MORE_URL = f"{online_api.API_BASE}/v1/releases?per_page=100&links=2"
# A release's add-on details, written into its notes by the release build:
#   <!-- gdquiet-addon {"id": "...", "name": "...", "description": "...", "hooks": 3} -->
MARKER = re.compile(r"<!--\s*gdquiet-addon\s+(\{.*?\})\s*-->", re.S)
# Before add-ons were their own downloads, beta updates gave one beta add-on: whoever had it
# on gets these (and the Beta lab features they had turned on) at the first start of 8.4.8.
OLD_BETA_FEATURES = {"lab_lights_on": "lights", "lab_focus_on": "focus", "lab_mic_on": "mic", "lab_twitch_on": "twitch",
                     "lab_callouts_on": "callouts", "lab_voice_on": "voice", "lab_mini_on": "mini",
                     "lab_levelinfo_on": "levelinfo"}


def slim_release(r: dict[str, Any]) -> dict[str, Any]:
    """What the Add-ons tab needs of a release (kept in OLDER_FILE)."""
    assets = [{k: a.get(k) for k in ("name", "size", "digest", "browser_download_url")} for a in r.get("assets") or [] if isinstance(a, dict)]
    return {"tag_name": r.get("tag_name"), "published_at": r.get("published_at"), "body": r.get("body"), "assets": assets}


def older_than(older: list[Any], fresh: list[Any]) -> list[Any]:
    """The releases in `older` that come before every one in `fresh` (the newest list): one
    newer than those, missing from it, was taken down since, and isn't offered again."""
    tags = {r.get("tag_name") for r in fresh if isinstance(r, dict)}
    dates = [str(r.get("published_at")) for r in fresh if isinstance(r, dict) and r.get("published_at")]
    oldest = min(dates) if dates else ""
    return [r for r in older if isinstance(r, dict) and r.get("tag_name") not in tags
            and (not oldest or str(r.get("published_at") or "") < oldest)]


# A beta add-on's way to losing its Beta tag (the Add-ons tab shows which step it's on).
STEPS = (("made", "Code made"), ("published", "Code published"), ("reviewed", "Code reviewed"), ("tested", "Tested"),
         ("staff", "Staff confidence"), ("removed", "Beta removed"))
CONFIDENCE_FRESH_S = 300
CONFIDENCE_URL = f"{online_api.API_BASE}/v1/addons/confidence"
CONFIDENCE_SET_URL = f"{online_api.API_BASE}/v1/admin/addons/confidence"
# Staff: the Staff (or Developer) role in the GD Quiet Discord, checked by GD Quiet's helper from
# the Discord sign-in (cloudflare/src/staff.js). Staff give confidence too, counting 1 each.
STAFF_URL = f"{online_api.API_BASE}/v1/staff/me"
STAFF_SET_URL = f"{online_api.API_BASE}/v1/addons/confidence/staff"
STAFF_FRESH_S = 300


def beta_steps(beta: bool, published: bool, progress: dict[str, Any], confidence: int, needed: int) -> tuple[list[dict[str, Any]], int]:
    """([{"id", "label", "done"}], the step it's on: the first not done, or len when all are)."""
    done = {"made": True, "published": published, "reviewed": progress.get("reviewed") is True,
            "tested": progress.get("tested") is True, "staff": confidence >= needed, "removed": not beta}
    if not beta:
        done = {k: True for k in done}
    steps = [{"id": sid, "label": label, "done": bool(done[sid])} for sid, label in STEPS]
    return steps, next((i for i, st in enumerate(steps) if not st["done"]), len(steps))


def catalog(releases: list[Any]) -> dict[str, dict[str, Any]]:
    """{id: the newest release of each add-on made for these hooks}, with its details."""
    out: dict[str, dict[str, Any]] = {}
    for r in releases if isinstance(releases, list) else []:
        asset = beta_packs.addon_asset(r)
        if asset is None:
            continue
        found = MARKER.search(str(r.get("body") or ""))
        try:
            meta = json.loads(found.group(1)) if found else {}
        except ValueError:
            meta = {}
        if meta.get("hooks") != addons.HOOKS or meta.get("id") != asset["id"]:
            continue   # (made for other hooks: not for this GD Quiet)
        have = out.get(asset["id"])
        if have is not None and not is_newer_version(asset["version"], have["version"]):
            continue
        out[asset["id"]] = asset | {"name": str(meta.get("name") or asset["id"])[:60],
                                    "description": str(meta.get("description") or "")[:300],
                                    "icon": addons.safe_svg(meta.get("icon")),
                                    "beta": meta.get("beta") is True,
                                    "beta_reason": str(meta.get("beta_reason") or "")[:400],
                                    "requires": [str(r)[:300] for r in meta.get("requires") or [] if isinstance(r, str)][:8],
                                    "progress": {k: (meta.get("progress") or {}).get(k) is True for k in ("reviewed", "tested")}
                                    if isinstance(meta.get("progress"), dict) else {},
                                    "notes": beta_packs.whats_new(str(r.get("body") or "")),
                                    "date": str(r.get("published_at") or "")[:10], "tag": str(r.get("tag_name") or "")}
    return out


class AddonsMixin(AppPart):
    _addon_parts: dict[str, Any] = {}
    _addon_refused: frozenset[str] | set[str] = frozenset()   # versions turned down after downloading, this run
    _addon_older: list[Any] = []     # releases past the newest ones (see _addon_releases)
    _addon_older_at = 0.0          # (wall-clock time: kept with them in OLDER_FILE)
    _addon_older_busy = False
    _addon_older_loaded = False
    _addon_checking = False
    _addon_confidence: dict[str, Any] | None = None
    _addon_confidence_at = 0.0
    _addon_confidence_busy = False
    _addon_staff: tuple[str, dict[str, Any]] | None = None   # (the signed-in account, its roles in the GD Quiet Discord)
    _addon_staff_at = float("-inf")   # (never: 0.0 is the PC's boot to time.monotonic())
    _addon_staff_busy = False
    _addon_busy = ""
    _addon_message = ""

    def _addons_init(self) -> None:
        """Called once from GDQuietWebApp.__init__ (after addons.prepare and the settings)."""
        self._addons_move_old_beta()
        self._addon_parts = {}
        for entry in addons.loaded:
            with self.cfg_lock:   # (its settings, with their defaults where they're missing)
                for key, value in (getattr(entry["module"], "DEFAULTS", None) or {}).items():
                    self.cfg.setdefault(key, value)
            make = getattr(entry["module"], "make", None)
            try:
                self._addon_parts[entry["id"]] = make(self) if callable(make) else None
                log().info("Add-on %s %s in use", entry["id"], entry["version"])
            except Exception as exc:   # never stop GD Quiet starting
                log().exception("Add-on %s couldn't start", entry["id"])
                name = (entry.get("manifest") or {}).get("name") or entry["id"]
                addons.problem = addons.problems[entry["id"]] = f"The {name} add-on couldn't start: {exc}"
        if self._addon_parts.get("tracker") is not None:
            with self.cfg_lock:
                self.cfg["tracker_note"] = False   # (the Tracker tab is an add-on now, and here it is: see config.load_config)
        if any(callable(getattr(p, "tick", None)) for p in self._addon_parts.values()):
            self._start_addon_tick()

    def _start_addon_tick(self) -> None:
        threading.Thread(target=self._addons_tick, daemon=True, name="GDQuiet-AddonTick").start()

    def _addons_tick(self) -> None:
        # (Started from __init__ before _closing is set: read it as "not closing" until then.)
        while not getattr(self, "_closing", False):
            time.sleep(TICK_S)
            if getattr(self, "_closing", False):
                return
            for addon_id, part in list(self._addon_parts.items()):
                hook = getattr(part, "tick", None)
                if callable(hook):
                    try:
                        hook()
                    except Exception:
                        log().exception("Add-on %s: tick failed", addon_id)

    def _addons_move_old_beta(self) -> None:
        """Once: beta updates (one beta add-on) became add-ons you pick. Whoever had beta
        updates on gets the Headphones add-on and the Beta lab features they had turned on."""
        with self.cfg_lock:
            if self.cfg.get("addons_moved", False):
                return
            self.cfg["addons_moved"] = True   # (saved with the next change, or now if anything moved)
            if not self.cfg.get("beta_updates", False):
                return
            wanted = ["headphones"] + [a for k, a in OLD_BETA_FEATURES.items() if self.cfg.get(k)]
            self.cfg["addons_wanted"] = sorted(set(list(self.cfg.get("addons_wanted") or []) + wanted))
            self.cfg["beta_updates"] = False
        log().info("Add-ons: beta updates moved to add-ons (%s)", ", ".join(wanted))
        self._save_cfg()

    # ---- the Add-ons tab ----

    def _wanted_addons(self) -> list[str]:
        with self.cfg_lock:
            raw = self.cfg.get("addons_wanted") or []
        return [a for a in raw if isinstance(a, str) and a.isidentifier()]

    def _set_wanted(self, ids: list[str]) -> None:
        with self.cfg_lock:
            self.cfg["addons_wanted"] = sorted(set(ids))
        self._save_cfg()

    def _installed_addons(self) -> dict[str, str]:
        """{id: version} of the add-ons on this PC (in use or not)."""
        out = {str(e["id"]): str(e.get("version") or "") for e in beta_overlay.state.get("addons") or []}
        for entry in addons.loaded:   # (from source)
            out.setdefault(entry["id"], entry["version"])
        return out

    def _addon_releases(self, wait: bool = False) -> list[Any]:
        """The releases to find add-ons in: the newest ones (30 from the helper, 100 from
        GitHub), and when that list is full, the older add-on releases too (an add-on that
        isn't updated often is pushed off it). Those are looked up at most every LOOK_BACK_S
        (kept in a file, so a restart doesn't ask again): in the background (never on a call
        from the page), or now with `wait` (the update checker's own thread)."""
        releases = self._beta_release_list(force=False)
        if len(releases) < FULL_PAGE:
            return releases
        if not self._addon_older_loaded:
            self._load_older_releases()
        stale = time.time() - self._addon_older_at >= LOOK_BACK_S
        if stale and wait:
            self._refresh_older_releases()
        elif stale and not self._addon_older_busy:
            self._addon_older_busy = True
            threading.Thread(target=self._refresh_older_releases, daemon=True, name="GDQuiet-AddonList").start()
        return releases + older_than(self._addon_older, releases)

    def _load_older_releases(self) -> None:
        self._addon_older_loaded = True
        from config import app_data_dir

        try:
            data = json.loads((app_data_dir() / OLDER_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict) and isinstance(data.get("releases"), list):
            self._addon_older = [r for r in data["releases"] if isinstance(r, dict)]
            at = data.get("at")
            self._addon_older_at = float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else 0.0

    def _refresh_older_releases(self) -> None:
        from config import app_data_dir

        try:
            got, complete = self._older_release_pages()
            found = [slim_release(r) for r in got if beta_packs.addon_asset(r)]
            # (A lookup cut short keeps what was found before: it may only have the newest ones.)
            if complete or not self._addon_older:
                self._addon_older = found
            # (When it was cut short, it's tried again in an hour, not twelve.)
            self._addon_older_at = time.time() - (0 if complete else LOOK_BACK_S - 3600)
            try:
                (app_data_dir() / OLDER_FILE).write_text(json.dumps({"at": self._addon_older_at, "releases": self._addon_older}),
                                                         encoding="utf-8")
            except OSError:
                pass
        except Exception as exc:
            log().info("Add-ons: couldn't look through older releases: %s", exc)
        finally:
            self._addon_older_busy = False

    def _older_release_pages(self) -> tuple[list[Any], bool]:
        """(the newest 100 releases and the ones before them, whether every page came). The
        helper's newest 100 first (no GitHub request); GitHub's later pages only if that list
        is full, 100 at a time, stopping at the first page that isn't."""
        if os.environ.get("GDQUIET_NO_DOWNLOADS"):
            return [], False
        out: list[Any] = []
        first = 1
        if online_api.enabled():
            try:
                data = online_api.get_json(HELPER_MORE_URL, "GDQuiet-Addons")
            except Exception:
                data = None
            if isinstance(data, list):
                out += data
                if len(data) < GITHUB_PAGE:
                    return out, True
                first = 2   # (the helper's 100 are GitHub's first page)
        for page in range(first, LOOK_BACK_PAGES + 2):
            try:
                req = urllib.request.Request(f"{RELEASES_LIST_API_URL}&page={page}", headers={
                    "User-Agent": "GDQuiet-Addons", "Accept": "application/vnd.github+json"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except Exception:
                return out, False
            if not isinstance(data, list):
                return out, False
            out += data
            if len(data) < GITHUB_PAGE:
                break
        return out, True

    def get_addon_store(self) -> dict[str, Any]:
        """The Add-ons tab: every add-on there is for this GD Quiet, and what this PC has."""
        cached = getattr(self, "_beta_releases", None)
        if cached is None and not getattr(self, "_beta_loading", False):
            self._beta_loading = True
            threading.Thread(target=self._beta_list_refresh, daemon=True).start()
        found = catalog(self._addon_releases() if cached is not None else [])
        installed = self._installed_addons()
        states = {str(e["id"]): e for e in beta_overlay.state.get("addons") or []}
        going = beta_overlay.removing()
        beta_on = self._addons_beta_on()
        confidence = self._addons_confidence()
        needed = int(confidence.get("needed") or 3)
        rows = []
        for addon_id in sorted(set(found) | set(installed)):
            latest = found.get(addon_id) or {}
            have = installed.get(addon_id, "")
            waiting = str((beta_packs.staged(kind="addon", addon_id=addon_id) or {}).get("version") or "")
            entry = states.get(addon_id) or {}
            if addon_id in going:
                status = "removing"
            elif waiting:
                status = "restart"
            elif have and latest and is_newer_version(latest["version"], have):
                status = "update"
            elif have:
                status = "installed"
            else:
                status = "available"
            here = next((e for e in addons.loaded if e["id"] == addon_id), None)
            man = (here or {}).get("manifest") or {}
            beta = bool(latest.get("beta")) if latest else man.get("beta") is True
            if beta and not beta_on and status == "available":
                continue   # (beta add-ons: only once they're turned on, above the list; one on this PC always shows)
            # (Field by field: a release from before these fields existed has none of them, and the
            # manifest on this PC, or in the source, may.)
            info = {"beta_reason": latest.get("beta_reason") or str(man.get("beta_reason") or ""),
                    "requires": latest.get("requires") or [str(r) for r in man.get("requires") or [] if isinstance(r, str)][:8],
                    "progress": latest.get("progress") or (man.get("progress") if isinstance(man.get("progress"), dict) else {})}
            votes = (confidence.get("addons") or {}).get(addon_id) or {}
            mine = f"discord:{self._addons_discord_id()}"
            tested = (confidence.get("tests") or {}).get(addon_id) or {}
            my_test = next((t for t in tested.get("votes") or [] if t.get("tester") == self._addons_discord_id()), None)
            if int(tested.get("works") or 0) >= int(tested.get("needed") or 3):
                info["progress"] = {**(info.get("progress") or {}), "tested": True}   # (enough Beta Testers said it works)
            total = int(votes.get("total") or 0)
            steps, step = beta_steps(beta, bool(latest), info.get("progress") or {}, total, needed)
            rows.append({"id": addon_id, "name": latest.get("name") or man.get("name") or addon_id,
                         "description": latest.get("description") or man.get("description") or "",
                         "icon": latest.get("icon") or addons.safe_svg((man.get("tab") if isinstance(man.get("tab"), dict) else {}).get("icon")),
                         "latest": latest.get("version") or "", "installed": have, "waiting": waiting, "status": status,
                         "size": int(latest.get("size") or 0), "notes": latest.get("notes") or [], "beta": beta,
                         "beta_reason": info.get("beta_reason") or "", "requires": info.get("requires") or [],
                         "steps": steps, "step": step, "confidence": {"total": total, "needed": needed,
                                                                      "owner": any(v.get("staff") == "owner" for v in votes.get("votes") or []),
                                                                      "mine": any(v.get("staff") == mine for v in votes.get("votes") or [])},
                         "tests": {"works": int(tested.get("works") or 0), "broken": int(tested.get("broken") or 0),
                                   "needed": int(tested.get("needed") or 3),
                                   "mine": None if my_test is None else bool(my_test.get("works"))},
                         "reason": addons.problems.get(addon_id, "") if entry.get("active", True) else str(entry.get("reason") or "")})
        rows.sort(key=lambda r: (r["status"] == "available", r["name"].lower()))
        hidden = sum(1 for k, v in found.items() if v.get("beta") and k not in installed) if not beta_on else 0
        return {"addons": rows, "busy": self._addon_busy, "message": self._addon_message, "beta_on": beta_on, "beta_hidden": hidden,
                "owner": self._addons_owner_can_vote(),
                "staff": self._addons_staff(),
                "beta_tester": bool(self._discord_status().get("beta_tester")),
                "restart": any(r["status"] in ("restart", "removing") for r in rows),
                "loading": cached is None}

    def addon_install(self, addon_id: Any) -> dict[str, Any]:
        """Install (or update) an add-on: downloaded now, used from the next start."""
        if not isinstance(addon_id, str) or not addon_id.isidentifier():
            return self.get_addon_store()
        going = beta_overlay.removing()
        if addon_id in going:   # (asked to go, then asked back: it stays)
            beta_overlay.set_removing(going - {addon_id})
        self._set_wanted(self._wanted_addons() + [addon_id])
        latest = catalog(self._addon_releases()).get(addon_id)
        if latest is not None and latest.get("beta") and not self._addons_beta_on() and addon_id not in self._installed_addons():
            self._addon_message = "Turn on beta add-ons first (above the list)."
            return self.get_addon_store()
        if latest is None:
            if addon_id in self._installed_addons():
                return self.get_addon_store()
            self._addon_message = "That add-on isn't available right now."
            return self.get_addon_store()
        self._start_addon_download(latest)
        return self.get_addon_store()

    def _start_addon_download(self, addon: dict[str, Any]) -> None:
        threading.Thread(target=self._stage_addon, args=(addon,), daemon=True, name="GDQuiet-AddonGet").start()

    def _addons_confidence(self) -> dict[str, Any]:
        """The staff's confidence in each beta add-on (from GD Quiet's helper), kept a few
        minutes; looked up in the background, never on a call from the page."""
        cached = self._addon_confidence
        stale = time.monotonic() - self._addon_confidence_at >= CONFIDENCE_FRESH_S
        if (stale or cached is None) and not self._addon_confidence_busy and online_api.enabled() \
                and not os.environ.get("GDQUIET_NO_DOWNLOADS"):
            self._addon_confidence_busy = True

            def fetch() -> None:
                # (A plain request, not online_api.get_json: a failure there turns the helper off for
                # an hour for everything, and this is only the confidence shown on the Add-ons tab.)
                try:
                    headers = {"User-Agent": "GDQuiet-Addons"}
                    if self.auth.user_id() and online_api.allowed():
                        # (Signed in: with your own earlier vote and test, which nobody else gets.)
                        token = self.auth.access_token()
                        if token:
                            headers["Authorization"] = f"Bearer {token}"
                    req = urllib.request.Request(CONFIDENCE_URL, headers=headers)
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    if isinstance(data, dict) and isinstance(data.get("addons"), dict):
                        self._addon_confidence = data
                except Exception as exc:
                    log().info("Add-ons: couldn't read staff confidence: %s", exc)
                finally:
                    self._addon_confidence_at = time.monotonic()
                    self._addon_confidence_busy = False

            threading.Thread(target=fetch, daemon=True, name="GDQuiet-AddonConfidence").start()
        return cached or {"needed": 3, "addons": {}}

    def _addons_discord_id(self) -> str:
        try:
            return str(((self.auth.to_state() or {}).get("user") or {}).get("discord_id") or "")
        except Exception:
            return ""

    def _discord_status(self) -> dict[str, Any]:
        """The signed-in account in the GD Quiet Discord: {staff, developer, beta_tester, member},
        asked from GD Quiet's helper in the background, kept a few minutes. {} until known."""
        account = self.auth.user_id() or ""
        if not account:
            return {}
        cached = self._addon_staff
        stale = time.monotonic() - self._addon_staff_at >= STAFF_FRESH_S or cached is None or cached[0] != account
        if stale and not self._addon_staff_busy and online_api.enabled() and not os.environ.get("GDQUIET_NO_DOWNLOADS"):
            self._addon_staff_busy = True

            def ask() -> None:
                try:
                    token = self.auth.access_token()
                    status: dict[str, Any] = {}
                    if token:
                        req = urllib.request.Request(STAFF_URL, headers={"Authorization": f"Bearer {token}", "User-Agent": "GDQuiet-Addons"})
                        with urllib.request.urlopen(req, timeout=8) as resp:
                            data = json.loads(resp.read().decode("utf-8"))
                        status = {k: bool(data.get(k)) for k in ("staff", "developer", "beta_tester", "member")}
                        status["roles"] = [str(r)[:60] for r in (data.get("roles") or []) if isinstance(r, str)][:25]
                        # Boosting the GD Quiet Discord, and the perks that gives (cloudflare/src/staff.js PERKS).
                        status["booster"] = bool(data.get("booster"))
                        status["admin"] = bool(data.get("admin"))   # (an Administrator there: decides Staff applications)
                        status["gifted"] = bool(data.get("gifted"))  # (the booster perks, given without boosting)
                        status["perks"] = [str(p)[:40] for p in (data.get("perks") or []) if isinstance(p, str)][:10]
                    self._addon_staff = (account, status)
                    if status.get("beta_tester"):
                        self._beta_tester_on(account)
                except urllib.error.HTTPError as exc:
                    # (401: an account with no Discord sign-in behind it, or signed out meanwhile.)
                    # Kept as "not known" too, so it's asked again in STAFF_FRESH_S, not every refresh.
                    self._addon_staff = (account, {})
                    log().info("Add-ons: couldn't check the Discord roles: HTTP %s", exc.code)
                except Exception as exc:   # (offline, or the helper didn't answer)
                    self._addon_staff = (account, {})
                    online_api.note_failure()
                    log().info("Add-ons: couldn't check the Discord roles: %s", exc)
                finally:
                    self._addon_staff_at = time.monotonic()
                    self._addon_staff_busy = False

            threading.Thread(target=ask, daemon=True, name="GDQuiet-AddonStaff").start()
        return dict(cached[1]) if cached and cached[0] == account else {}

    def _addons_staff(self) -> bool:
        """Staff in the GD Quiet Discord (the Staff or Developer role), for the signed-in account."""
        return bool(self._discord_status().get("staff"))

    def _discord_member(self) -> bool | None:
        """In the GD Quiet Discord (signed in), or None while that isn't known."""
        status = self._discord_status()
        return bool(status.get("member")) if status else None

    def _discord_rank(self) -> str:
        """The signed-in account's top role in the GD Quiet Discord, for the sidebar:
        developer, staff, beta_tester or member ("" signed out, not in it, or not known yet)."""
        status = self._discord_status()
        for rank in ("developer", "staff", "beta_tester", "member"):
            if status.get(rank):
                return rank
        return ""

    def _beta_tester_on(self, account: str) -> None:
        """A Beta Tester in the GD Quiet Discord: beta add-ons switched on, once per account
        (turned off again by hand, they stay off)."""
        with self.cfg_lock:
            done = str(self.cfg.get("addons_beta_auto_for") or "") == account
            if not done:
                self.cfg["addons_beta_auto_for"] = account
                self.cfg["addons_beta"] = True
        if not done:
            self._save_cfg()
            log().info("Add-ons: beta add-ons on (a Beta Tester in the GD Quiet Discord)")

    def _staff_banner(self) -> bool:
        """The "You're staff" banner: staff, and not hidden ("Got it") for this account."""
        if not self._addons_staff():
            return False
        with self.cfg_lock:
            hidden = str(self.cfg.get("staff_banner_hidden") or "")
        return hidden != (self.auth.user_id() or "")

    def _gift_banner(self) -> bool:
        """The "you've got the booster perks" banner: given them without boosting, and not hidden
        ("Got it") for this account."""
        if not self._discord_status().get("gifted"):
            return False
        with self.cfg_lock:
            hidden = str(self.cfg.get("gift_banner_hidden") or "")
        return hidden != (self.auth.user_id() or "")

    def dismiss_gift_banner(self) -> dict[str, Any]:
        account = self.auth.user_id() or ""
        if account:
            with self.cfg_lock:
                self.cfg["gift_banner_hidden"] = account
            self._save_cfg()
        return self.get_state()

    def dismiss_staff_banner(self) -> dict[str, Any]:
        account = self.auth.user_id() or ""
        if account:
            with self.cfg_lock:
                self.cfg["staff_banner_hidden"] = account
            self._save_cfg()
        return self.get_state()

    def _addons_owner_can_vote(self) -> bool:
        """The owner (their Discord account signed in) with the helper's admin key on this PC."""
        from app_owner import read_admin_key

        return bool(self._is_owner() and read_admin_key())

    def addon_confidence(self, addon_id: Any, confident: Any = True) -> dict[str, Any]:
        """Confidence in a beta add-on, or taking it back: the owner's (counts as 3 staff, with the
        admin key on this PC), or a staff member's (the Staff role in the GD Quiet Discord, 1 each)."""
        from app_owner import read_admin_key

        if not isinstance(addon_id, str) or not addon_id.isidentifier():
            return self.get_addon_store()
        key = read_admin_key()
        owner = bool(self._is_owner() and key)
        token = None if owner else (self.auth.access_token() if self._addons_staff() else None)
        if not owner and not token:
            self._addon_message = "Only staff can give confidence: the Staff role in the GD Quiet Discord, signed in here with Discord."
            return self.get_addon_store()
        latest = catalog(self._addon_releases()).get(addon_id) or {}
        version = str(latest.get("version") or self._installed_addons().get(addon_id, ""))
        if owner:
            body = json.dumps({"addon": addon_id, "staff": "owner", "confident": confident is not False, "version": version}).encode()
            url, bearer = CONFIDENCE_SET_URL, key
        else:
            body = json.dumps({"addon": addon_id, "confident": confident is not False, "version": version}).encode()
            url, bearer = STAFF_SET_URL, token
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "Authorization": f"Bearer {bearer}", "Content-Type": "application/json", "User-Agent": "GDQuiet-Addons"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            self._addon_message = f"Couldn't save your confidence: {exc}"
            return self.get_addon_store()
        if isinstance(data, dict) and isinstance(data.get("addons"), dict):
            self._addon_confidence, self._addon_confidence_at = data, time.monotonic()
        self._addon_message = ""
        log().info("Add-ons: %s confidence in %s %s", "owner" if owner else "staff", addon_id, "given" if confident is not False else "taken back")
        return self.get_addon_store()

    def _addons_beta_on(self) -> bool:
        with self.cfg_lock:
            return bool(self.cfg.get("addons_beta", False))

    def addon_beta(self, on: Any, agreed: Any = False) -> dict[str, Any]:
        """The Add-ons tab's "Beta add-ons" switch: on only once the warning is agreed to."""
        want = on is True
        if want and agreed is not True:
            self._addon_message = "Agree to the warning to turn on beta add-ons."
            return self.get_addon_store()
        with self.cfg_lock:
            self.cfg["addons_beta"] = want
        self._save_cfg()
        self._addon_message = ""
        log().info("Add-ons: beta add-ons %s", "on" if want else "off")
        return self.get_addon_store()

    def addon_remove(self, addon_id: Any) -> dict[str, Any]:
        """Remove an add-on: at the next start (its parts are running until then)."""
        if not isinstance(addon_id, str) or not addon_id.isidentifier():
            return self.get_addon_store()
        self._set_wanted([a for a in self._wanted_addons() if a != addon_id])
        import shutil

        shutil.rmtree(beta_overlay.addons_next_dir() / addon_id, ignore_errors=True)
        if addon_id in self._installed_addons():
            beta_overlay.set_removing(beta_overlay.removing() | {addon_id})
        self._addon_message = ""
        return self.get_addon_store()

    def addon_restart(self) -> dict[str, Any]:
        """Restart now, to finish installing or removing add-ons."""
        launcher = launcher_path()
        if launcher is None or self._updating:
            self._addon_message = "Close and open GD Quiet to finish."
            return self.get_addon_store()
        self._updating = True
        try:
            self._save_cfg()
            restart_through_launcher(launcher, os.getpid())
        except Exception as exc:
            self._updating = False
            self._addon_message = f"Couldn't restart: {exc}"
            return self.get_addon_store()
        threading.Thread(target=self._exit_for_update, daemon=True).start()
        return self.get_addon_store()

    def _stage_addon(self, addon: dict[str, Any], quiet: bool = False) -> bool | None:
        """Download and check `addon` into addons.next/<id>. True if it's there, False if it
        was turned down (remembered for this run), None if it couldn't be downloaded now."""
        key = f"{addon['id']}:{addon['version']}"
        if key in self._addon_refused:
            return False
        with self._pack_lock:
            ready = beta_packs.staged(kind="addon", addon_id=addon["id"]) or {}
            if ready.get("version") == addon["version"]:
                return True
            self._addon_busy = f"Downloading {addon.get('name') or addon['id']} {addon['version']}..."
            zip_path = beta_overlay.data_dir() / "download" / f"GDQuiet-Addon-{addon['id']}-{addon['version']}.zip"
            try:
                try:
                    beta_packs.download(addon, zip_path)
                except beta_packs.PackError as exc:
                    self._addon_message = str(exc)
                    (log().info if quiet else log().warning)("Add-on %s: %s", key, exc)
                    return None
                try:
                    beta_packs.stage(zip_path, addon["version"], "", kind="addon", addon_id=addon["id"])
                except beta_packs.PackError as exc:
                    self._addon_refused = set(self._addon_refused) | {key}
                    self._addon_message = str(exc)
                    (log().info if quiet else log().warning)("Add-on %s can't be used here: %s", key, exc)
                    return False
                log().info("Add-on %s downloaded (%d KB): used the next time GD Quiet opens", key, int(addon.get("size") or 0) // 1024)
                self._addon_message = ""
                if addon["id"] in self._installed_addons():   # (an update: rules can say so, or restart)
                    try:
                        self._rules_event("addon_update", addon=addon["id"], version=addon["version"])
                    except Exception:
                        pass
                return True
            finally:
                zip_path.unlink(missing_ok=True)
                self._addon_busy = ""

    def _addons_update(self) -> None:
        """After an update check: newer versions of the add-ons on this PC, and the ones wanted
        here that aren't yet (picked on another PC, or from before), downloaded for the next start."""
        wanted = set(self._wanted_addons())
        installed = self._installed_addons()
        if not wanted and not installed:
            return
        going = beta_overlay.removing()
        running = beta_overlay.running_version()
        failed = beta_overlay.failed_versions
        for addon_id, latest in catalog(self._addon_releases(wait=True)).items():
            if addon_id in going or (addon_id not in wanted and addon_id not in installed):
                continue
            have = installed.get(addon_id, "")
            if have and not is_newer_version(latest["version"], have):
                continue
            if f"{latest['version']}@{running}" in failed(f"addon:{addon_id}"):
                continue
            self._stage_addon(latest, quiet=True)

    def _addon_updates_waiting(self) -> int:
        """Add-on updates downloaded, used from the next start (rules: addons.updates_waiting)."""
        nxt = beta_overlay.addons_next_dir()
        if not nxt.is_dir():
            return 0
        installed = self._installed_addons()
        return sum(1 for sub in nxt.iterdir() if sub.is_dir() and sub.name in installed and (sub / beta_overlay.MANIFEST).is_file())

    def _addons_check_now(self) -> str:
        """A rule's "Check for add-on updates": in the background (a rule never waits on it)."""
        if self._addon_checking:
            return "already checking for add-on updates"
        self._addon_checking = True

        def run() -> None:
            try:
                self._beta_release_list(force=True)
                self._addons_update()
            except Exception as exc:
                log().info("Add-on check (rule) failed: %s", exc)
            finally:
                self._addon_checking = False

        threading.Thread(target=run, daemon=True, name="GDQuiet-AddonCheck").start()
        return "checking for add-on updates"

    def get_addons(self) -> dict[str, Any]:
        """The page: each add-on's tab (its HTML, styles and scripts)."""
        return {"addons": [addons.page_parts(e) for e in addons.loaded if e["id"] in self._addon_parts],
                "problem": addons.problem}

    def addon_call(self, addon_id: Any, method: Any, args: Any = None) -> Any:
        """A call from an add-on's page script to its part of the app (only the names it lists
        in PAGE_METHODS)."""
        part = self._addon_parts.get(addon_id) if isinstance(addon_id, str) else None
        if part is None or not isinstance(method, str) or method not in getattr(part, "PAGE_METHODS", ()):
            return {"error": "That isn't something this add-on does."}
        call_args = list(args) if isinstance(args, (list, tuple)) else []
        return getattr(part, method)(*call_args[:MAX_CALL_ARGS])

    def _addons_on_mute(self, muted: bool) -> None:
        for addon_id, part in self._addon_parts.items():
            hook = getattr(part, "on_mute", None)
            if callable(hook):
                try:
                    hook(muted)
                except Exception:
                    log().exception("Beta add-on %s: on_mute failed", addon_id)

    def _addons_event(self, event: str, params: dict[str, Any]) -> None:
        """Something happened (what rules get, and "clip_saved"): tell the add-on. Never
        raises (it's called from the reading thread)."""
        for addon_id, part in self._addon_parts.items():
            hook = getattr(part, "on_event", None)
            if callable(hook):
                try:
                    hook(event, dict(params))
                except Exception:
                    log().exception("Beta add-on %s: on_event(%s) failed", addon_id, event)

    def _addon_rule_action(self, kind: str, action: dict[str, Any], values: dict[str, Any]) -> str | None:
        """A rule's action that an add-on added (None: not one of theirs)."""
        for part in self._addon_parts.values():
            hook = getattr(part, "rule_action", None)
            if callable(hook):
                done = hook(kind, action, values)
                if done is not None:
                    return str(done)
        return None

    def _addons_close(self) -> None:
        for addon_id, part in self._addon_parts.items():
            hook = getattr(part, "close", None)
            if callable(hook):
                try:
                    hook()
                except Exception:
                    log().exception("Beta add-on %s: close failed", addon_id)
