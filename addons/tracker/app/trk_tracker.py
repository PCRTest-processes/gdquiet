"""The Tracker add-on: your levels in a Google Sheet, kept up to date (trk_sheets.py does the Google part).

It was a tab of GD Quiet itself up to 8.7.3, and its settings kept their names: a sheet connected
there carries on here. The start position a level's StartPOS best comes from (sp_best_start) is
noted by GD Quiet itself, whether this add-on is there or not.

1.0.1: it asks Google only for the sheets it makes or you pick, not for all of them any more. A
sign-in from before (without tracker_google_scope) isn't used again: you connect once more."""

from __future__ import annotations

import threading
import time
import webbrowser
from typing import Any, Callable

import trk_sheets as sheets
from diagnostics import log
from profiles import NOT_GROUPED, startpos_base, startpos_base_display, startpos_parents
from screen_reader import split_level_id

ADD = ("played", "demons", "beaten", "none")            # which levels get a row
WHEN = ("after_level", "every_10", "manual")            # when it syncs on its own
FILLS = ("best", "startpos", "attempts", "difficulty")

DEFAULTS = {
    "tracker_enabled": False,
    "google_refresh_enc": "",       # the Google sign-in, encrypted to this Windows account (DPAPI)
    "tracker_google_scope": "",     # what that sign-in may do: FILES, or "" for one from before 1.0.1
    "tracker_sheet_id": "",
    "tracker_sheet_title": "",
    "tracker_tab": "",
    "tracker_add": "played",
    "tracker_fill_best": True,
    "tracker_fill_startpos": True,
    "tracker_fill_attempts": True,
    "tracker_fill_difficulty": True,
    "tracker_when": "after_level",
    "tracker_memory": {},           # per level: the attempt count last written (new ones are added)
    "tracker_last_sync": 0.0,
}
CHOICES = {"tracker_add": ADD, "tracker_when": WHEN}
FILES = "files"   # (only the sheets it made or you picked)
_ITS_SHEET = ("google_refresh_enc", "tracker_google_scope", "tracker_sheet_id", "tracker_sheet_title", "tracker_tab", "tracker_memory",
              "tracker_last_sync")
PAGE_NEVER_SETS = _ITS_SHEET
RESET_KEEPS = _ITS_SHEET
THIS_PC_KEYS = _ITS_SHEET   # (which sheet it is never leaves this PC either: not in the online backup of your settings)
RULE_ACTIONS = {"sync_tracker": ("Sync my Tracker sheet", [])}


def make(app: Any) -> "Tracker":
    if hasattr(app, "tracker_sync_now"):   # (8.7.3 and older: the tab is part of GD Quiet, and stays the one in use)
        raise RuntimeError("this version of GD Quiet has the Tracker tab built in. Show it in Settings > Sidebar, or update GD Quiet.")
    return Tracker(app)


class Tracker:
    PAGE_METHODS = ("state", "connect", "cancel_sign_in", "disconnect", "create_sheet", "use_sheet", "pick_tab",
                    "forget_sheet", "open_sheet", "sync_now", "preview")
    CHECK_S = 15.0
    EVERY_S = 600.0         # "Every 10 minutes"
    AFTER_LEVEL_S = 20.0    # "After I leave a level": this long out of it first
    RETRY_S = 300.0

    def __init__(self, app: Any) -> None:
        self.app = app
        self.status = ""
        self.busy = ""                       # what it's doing now ("Syncing"), one thing at a time (_begin)
        self._busy_lock = threading.Lock()
        self.changes: list[dict[str, Any]] = []
        self.tabs: list[str] = []
        self._signing_in: threading.Event | None = None
        self._google: sheets.Google | None = None
        self.picking = False                 # ... to pick a sheet on Google's page
        self._ready = False                  # the last sheet connected is in use
        self._synced_sig = ""
        self._failed_sig = ""
        self._retry_at = 0.0
        self._out_since: float | None = None
        self._last_auto: float | None = None
        self._leave_old_sign_in()
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True, name="GDQuiet-Tracker").start()

    def close(self) -> None:
        self._stop.set()
        if self._signing_in is not None:
            self._signing_in.set()

    # ---- the levels, as the sheet sees them ----

    def levels(self) -> list[dict[str, Any]]:
        with self.app.cfg_lock:
            profiles = {k: dict(p) for k, p in (self.app.cfg.get("level_profiles") or {}).items() if isinstance(p, dict)}
        parents = startpos_parents(profiles)
        sp: dict[str, float] = {}
        for key, p in profiles.items():
            v = p.get("sp_best_start")
            if isinstance(v, (int, float)):
                owner: str = parents[key] if key in parents and parents[key] else key
                sp[owner] = min(sp.get(owner, 101.0), float(v))
        out = []
        orphans: dict[str, dict[str, Any]] = {}
        for key, p in profiles.items():
            if key in parents or (startpos_base(str(p.get("name") or "")) and p.get("startpos_parent") != NOT_GROUPED):
                # A start-position copy: its best goes in its level's StartPOS column.
                # Its level isn't saved here: still put it in that level's row, by name.
                name = startpos_base_display(split_level_id(str(p.get("name") or ""))[0])
                if key not in parents and name and isinstance(sp.get(key), float):
                    row = orphans.setdefault(name.casefold(), {
                        "key": key, "name": name, "level_id": None, "best": None, "sp_start": sp[key],
                        "attempts": 0, "gd_attempts": None, "difficulty": p.get("difficulty"),
                        "beaten": False, "last_played": p.get("last_played") or 0})
                    row["sp_start"] = min(row["sp_start"], sp[key])
                continue
            bests = [v for v in (p.get("gd_best"), p.get("best_percent")) if isinstance(v, (int, float))]
            best = max(bests) if bests else None
            gd_att = p.get("gd_attempts")
            out.append({
                "key": key, "name": split_level_id(str(p.get("name") or ""))[0].strip(),
                "level_id": p.get("level_id"), "best": best if best else None,
                "sp_start": sp.get(key), "attempts": int(p.get("attempts") or 0),
                "gd_attempts": int(gd_att) if isinstance(gd_att, (int, float)) and gd_att > 0 else None,
                "difficulty": p.get("difficulty"), "beaten": bool(best is not None and best >= 99.95),
                "last_played": p.get("last_played") or 0,
            })
        have = {lv["name"].casefold() for lv in out}
        out.extend(row for name, row in orphans.items() if name not in have)
        out.sort(key=lambda lv: (lv["last_played"], lv["name"]))   # oldest first: new rows go in the order played
        return out

    def _choice(self, key: str) -> str:
        value = self.app.cfg.get(key)
        return value if value in CHOICES[key] else DEFAULTS[key]

    def _opts(self) -> dict[str, Any]:
        with self.app.cfg_lock:
            return {"add": self._choice("tracker_add"),
                    **{k: bool(self.app.cfg.get(f"tracker_fill_{k}", True)) for k in FILLS}}

    # ---- Google ----

    def _connected(self) -> bool:
        return bool(self.app._secret("google_refresh_enc"))

    def _client(self) -> sheets.Google | None:
        refresh = self.app._secret("google_refresh_enc")
        if not refresh:
            self._google = None
            return None
        if self._google is None or self._google.refresh_token != refresh:
            self._google = sheets.Google(refresh)
        return self._google

    def _leave_old_sign_in(self) -> None:
        """A sign-in from before 1.0.1 could open every spreadsheet: given back, never used again."""
        with self.app.cfg_lock:
            old = bool(self.app.cfg.get("google_refresh_enc")) and self.app.cfg.get("tracker_google_scope") != FILES
        if not old:
            return
        self._sign_out()
        self.status = "Connect Google again: GD Quiet only asks for the sheets it makes or you pick now."
        log().info("Tracker: the old Google sign-in was given back")

    def _sign_out(self) -> None:
        refresh = self.app._secret("google_refresh_enc")
        with self.app.cfg_lock:
            self.app.cfg["tracker_google_scope"] = ""
        self.app._set_secret("google_refresh_enc", "")
        self._google = None
        # Google may take back everything GD Quiet was allowed at once: not while Save backup's
        # Google Drive (the same Google client) is still connected.
        if refresh and not self.app._secret("svb_drive_refresh_enc"):
            threading.Thread(target=sheets.revoke, args=(refresh,), daemon=True, name="GDQuiet-TrackerSignOut").start()

    def _keep(self, refresh: str) -> None:
        """The sign-in Google sent. (Picking another sheet may come without a new one: the one here can open it.)"""
        if refresh:
            with self.app.cfg_lock:
                self.app.cfg["tracker_google_scope"] = FILES
            self.app._set_secret("google_refresh_enc", refresh)
            self._google = None
        elif not self._connected():
            raise sheets.SheetsError("Google didn't send a sign-in that lasts. Try again.")

    def _pick(self, sheet_id: str) -> str:
        """Google's page to pick a sheet on, waited for (Cancel works). The one picked."""
        cancel = self._signing_in = threading.Event()
        self.picking = True
        try:
            refresh, picked = sheets.pick(webbrowser.open, cancel, sheet_id)
            self._keep(refresh)
            return picked
        finally:
            self.picking = False
            self._signing_in = None

    def connect(self) -> dict[str, Any]:
        if self._signing_in is not None:
            return self.state()
        with self.app.cfg_lock:
            # A sheet from before you disconnected is still set: on again with it. Google is asked for
            # just that one, so you pick it there.
            sheet_id = str(self.app.cfg.get("tracker_sheet_id") or "")
            tab = str(self.app.cfg.get("tracker_tab") or "")
        if sheet_id:
            def back() -> str:
                picked = self._pick(sheet_id)
                log().info("Tracker: connected to Google")
                said = self._use_picked(picked, tab)
                return "Connected to Google. GD Quiet keeps your sheet updated again." if picked == sheet_id and self._ready else said
            return self._background("Connecting the sheet", back)
        cancel = threading.Event()
        self._signing_in = cancel
        self.status = "Finish signing in on Google's page (it opened in your browser)."

        def run() -> None:
            try:
                self._keep(sheets.sign_in(webbrowser.open, cancel))
                self.status = "Connected to Google. Now make a sheet or connect one you have."
                log().info("Tracker: connected to Google")
            except sheets.SheetsError as exc:
                self.status = str(exc)
            except Exception as exc:
                log().warning("Tracker: sign-in failed: %s", exc)
                self.status = "Couldn't connect to Google. Try again."
            finally:
                self._signing_in = None

        threading.Thread(target=run, daemon=True, name="GDQuiet-TrackerSignIn").start()
        return self.state()

    def cancel_sign_in(self) -> dict[str, Any]:
        if self._signing_in is not None:
            self._signing_in.set()
        return self.state()

    def disconnect(self) -> dict[str, Any]:
        self._sign_out()
        with self.app.cfg_lock:
            self.app.cfg["tracker_enabled"] = False
        self.app._save_cfg()
        self.status = "Disconnected from Google. Your sheet is still in your Google Drive."
        log().info("Tracker: disconnected from Google")
        return self.state()

    # ---- the sheet ----

    def _begin(self, label: str) -> bool:
        """One thing at a time: two syncs at once would each add the same new rows."""
        with self._busy_lock:
            if self.busy:
                return False
            self.busy = label
            return True

    def _background(self, label: str, work: Callable[[], str]) -> dict[str, Any]:
        """Runs `work()` (it talks to Google) off the page's thread; its message shows when done."""
        if not self._begin(label):
            return self.state()

        def run() -> None:
            try:
                self.status = work() or ""
            except sheets.SheetsError as exc:
                self.status = str(exc)
            except Exception as exc:
                log().warning("Tracker: %s failed: %s", label, exc)
                self.status = "Something went wrong. Try again."
            finally:
                self.busy = ""

        threading.Thread(target=run, daemon=True, name="GDQuiet-TrackerWork").start()
        return self.state()

    def create_sheet(self, title: Any = "") -> dict[str, Any]:
        def work() -> str:
            google = self._client()
            if google is None:
                return "Connect Google first."
            name = (str(title or "").strip() or "GD Quiet levels")[:100]
            sheet_id, _link = google.create_from_template(name, "Levels")
            self._use(sheet_id, name, "Levels")
            log().info("Tracker: made a sheet from the template")
            msg = self.sync(google)
            return f"Made \"{name}\" in your Google Drive. {msg}"
        return self._background("Making your sheet", work)

    def use_sheet(self, link: Any, tab: Any = "") -> dict[str, Any]:
        """Your own sheet: its link, or none to pick it on Google's page. One GD Quiet can't open yet
        (it didn't make it) is picked there too, with only that one shown."""
        sheet_id = sheets.parse_sheet_id(link) or ""
        if not sheet_id and str(link or "").strip():
            self.status = "That doesn't look like a Google Sheets link."
            return self.state()

        def work() -> str:
            google = self._client()
            if google is None:
                return "Connect Google first."
            if sheet_id:
                try:
                    return self._use_picked(sheet_id, tab)
                except sheets.SheetsError as exc:
                    if exc.status not in (403, 404):
                        raise
            return self._use_picked(self._pick(sheet_id), tab)
        return self._background("Connecting the sheet", work)

    def _use_picked(self, sheet_id: str, tab: Any = "") -> str:
        """That sheet from now on, with `tab` or its first one with a Level column. What to say about it."""
        self._ready = False
        google = self._client()
        if google is None:
            return "Connect Google first."
        info = google.sheet_info(sheet_id)
        tabs = [t["title"] for t in info["tabs"]]
        self.tabs = tabs
        chosen = tab if tab in tabs else ""
        if not chosen:
            for t in tabs:
                head = google.values(sheet_id, f"{sheets.a1_tab(t)}!1:1")
                if "name" in sheets.find_columns(head[0] if head else []):
                    chosen = t
                    break
        if not chosen:
            return "None of that sheet's tabs has a \"Level\" column in its first row. Add one, or make a new sheet."
        self._use(sheet_id, info["title"], chosen)
        self._ready = True
        return f"Connected \"{info['title']}\". Press Sync now to fill it in."

    def pick_tab(self, tab: Any) -> dict[str, Any]:
        with self.app.cfg_lock:
            sheet_id = str(self.app.cfg.get("tracker_sheet_id") or "")
        if not sheet_id:
            return self.state()
        return self.use_sheet(sheet_id, str(tab or ""))

    def _use(self, sheet_id: str, title: str, tab: str) -> None:
        with self.app.cfg_lock:
            cfg = self.app.cfg
            changed = cfg.get("tracker_sheet_id") != sheet_id or cfg.get("tracker_tab") != tab
            cfg["tracker_sheet_id"] = sheet_id
            cfg["tracker_sheet_title"] = title
            cfg["tracker_tab"] = tab
            if changed:
                cfg["tracker_memory"] = {}   # attempt counts were for the other sheet
            cfg["tracker_enabled"] = True
        self.app._save_cfg()
        self._synced_sig = ""

    def forget_sheet(self) -> dict[str, Any]:
        with self.app.cfg_lock:
            self.app.cfg.update(tracker_sheet_id="", tracker_sheet_title="", tracker_tab="", tracker_memory={}, tracker_enabled=False)
        self.app._save_cfg()
        self.changes = []
        self.status = "GD Quiet won't change that sheet anymore. It's still in your Google Drive."
        return self.state()

    def open_sheet(self) -> dict[str, Any]:
        with self.app.cfg_lock:
            sheet_id = str(self.app.cfg.get("tracker_sheet_id") or "")
        if sheet_id:
            webbrowser.open(f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit")
        return self.state()

    # ---- syncing ----

    def sync(self, google: sheets.Google, dry_run: bool = False) -> str:
        with self.app.cfg_lock:
            sheet_id = str(self.app.cfg.get("tracker_sheet_id") or "")
            tab = str(self.app.cfg.get("tracker_tab") or "")
            memory = dict(self.app.cfg.get("tracker_memory") or {})
        if not sheet_id or not tab:
            return "Pick a sheet first."
        levels = self.levels()
        sig = repr((levels, self._opts(), sheet_id, tab))
        # The whole tab: a sheet can have its columns past L.
        values = google.values(sheet_id, sheets.a1_tab(tab))
        formulas = google.values(sheet_id, sheets.a1_tab(tab), render="FORMULA")[1:]
        header, rows = (values[0] if values else []), values[1:]
        plan = sheets.plan_sync(header, rows, levels, self._opts(), memory, tab, formulas_in=formulas)
        self.changes = plan["changes"][-40:]
        if dry_run:
            n = len(plan["changes"])
            return f"Sync now would change {n} {'level' if n == 1 else 'levels'}." if n else "The sheet is up to date."
        google.write(sheet_id, plan["data"])
        with self.app.cfg_lock:
            self.app.cfg["tracker_memory"] = plan["memory"]
            self.app.cfg["tracker_last_sync"] = time.time()
        self.app._save_cfg()
        self._synced_sig = sig
        if plan["data"]:
            log().info("Tracker: synced (%d added, %d updated)", plan["added"], plan["updated"])
        parts = []
        if plan["added"]:
            parts.append(f"added {plan['added']} {'level' if plan['added'] == 1 else 'levels'}")
        if plan["updated"]:
            parts.append(f"updated {plan['updated']}")
        return ("Synced: " + " and ".join(parts) + ".") if parts else "Synced. The sheet was already up to date."

    def sync_now(self) -> dict[str, Any]:
        def work() -> str:
            google = self._client()
            return self.sync(google) if google else "Connect Google first."
        return self._background("Syncing", work)

    def preview(self) -> dict[str, Any]:
        def work() -> str:
            google = self._client()
            return self.sync(google, dry_run=True) if google else "Connect Google first."
        return self._background("Checking", work)

    def rule_action(self, kind: str, _action: dict[str, Any], _values: dict[str, Any]) -> str | None:
        if kind != "sync_tracker":
            return None
        if not self._connected():
            return "Tracker isn't connected"
        self.sync_now()
        return "Tracker syncing"

    def _loop(self) -> None:
        while not self._stop.wait(self.CHECK_S):
            self.sync_by_itself(time.monotonic())

    def sync_by_itself(self, now: float) -> None:
        """Syncs after you leave a level, or every 10 minutes, when something changed."""
        with self.app.cfg_lock:
            on = bool(self.app.cfg.get("tracker_enabled")) and bool(self.app.cfg.get("tracker_sheet_id"))
            when = self._choice("tracker_when")
        if not on or when == "manual" or self.busy or not self._connected():
            return
        try:
            in_level = self.app._in_level_now()
        except Exception:
            in_level = False
        if in_level:
            self._out_since = None
            if when == "after_level":
                return
        elif self._out_since is None:
            self._out_since = now
        if when == "after_level" and now - (self._out_since or now) < self.AFTER_LEVEL_S:
            return
        if when == "every_10" and self._last_auto is not None and now - self._last_auto < self.EVERY_S:
            return
        levels = self.levels()
        with self.app.cfg_lock:
            sheet = (self.app.cfg.get("tracker_sheet_id"), self.app.cfg.get("tracker_tab"))
        sig = repr((levels, self._opts(), *sheet))
        if sig == self._synced_sig or (sig == self._failed_sig and now < self._retry_at):
            return
        self._last_auto = now
        google = self._client()
        if google is None or not self._begin("Syncing"):
            return
        try:
            self.status = self.sync(google)
        except Exception as exc:
            if isinstance(exc, sheets.SheetsError):
                self.status = str(exc)
            else:
                log().warning("Tracker: sync failed: %s", exc)
            # Not every 15 s, but again in a few minutes: marking it synced meant a
            # dropped connection skipped these changes until something else changed.
            self._failed_sig = sig
            self._retry_at = now + self.RETRY_S
        finally:
            self.busy = ""

    # ---- what the tab shows ----

    def state(self) -> dict[str, Any]:
        with self.app.cfg_lock:
            c = self.app.cfg
            sheet_id = str(c.get("tracker_sheet_id") or "")
            state = {
                "enabled": bool(c.get("tracker_enabled")), "configured": bool(sheets.client_settings()[0]),
                "connected": self._connected(), "signing_in": self._signing_in is not None, "picking": self.picking,
                "sheet": {"id": sheet_id, "title": str(c.get("tracker_sheet_title") or ""), "tab": str(c.get("tracker_tab") or "")},
                "tabs": list(self.tabs), "add": self._choice("tracker_add"), "when": self._choice("tracker_when"),
                "last_sync": float(c.get("tracker_last_sync") or 0.0),
            }
        state.update(busy=self.busy, status=self.status, changes=list(self.changes))
        levels = self.levels()
        state["levels_total"] = len(levels)
        state["levels_beaten"] = sum(1 for lv in levels if lv["beaten"])
        # The page's 3D board: your best levels (by best %, then attempts) as bars.
        ranked = sorted((lv for lv in levels if lv["best"]), key=lambda lv: (-float(lv["best"]), -(lv["gd_attempts"] or lv["attempts"]), lv["name"]))
        state["top"] = [{"name": lv["name"][:60], "best": round(float(lv["best"]), 1), "beaten": lv["beaten"],
                         "attempts": int(lv["gd_attempts"] or lv["attempts"] or 0)} for lv in ranked[:8]]
        only_rows = {**self._opts(), **dict.fromkeys(FILLS, False)}
        state["levels_wanted"] = sum(1 for lv in levels if sheets.plan_sync(["Level"], [], [lv], only_rows, {}, "x")["added"])
        return state
