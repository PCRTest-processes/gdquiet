"""The Friend race add-on: you and up to nine friends race on a level, and see each other's best %
and attempts since joining. One of you starts a race and shares its code.

It goes through GD Quiet's online helper (cloudflare/src/races.js) with the Discord sign-in. What
the others in a race see: your Discord display name, your best from 0% and your attempts on that
level since you joined. Nothing is sent about any other level, and your numbers are only sent
while you're in a race. They come from the runs GD Quiet records; nothing is sent to Geometry Dash."""

from __future__ import annotations

import inspect
import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any

import online_api
from addon_kit import Worker, cfg, data_file, load_json, save_json
from diagnostics import log

URL = f"{online_api.API_BASE}/v1/races"
UA = "GDQuiet-Race"
HOURS = (1, 3, 24, 72, 168)
PLAYING_S = 30.0       # how often the others' numbers are asked for in the race's level...
OPEN_S = 15.0          # ...with the tab open...
IDLE_S = 600.0         # ...and otherwise, while a race is on
SOON_S = 10.0          # a new best goes out this soon at the earliest
FULL_START = 3.0       # (as run_stats: a run from the start of the level)


class RaceError(Exception):
    """Something to tell the player."""


# online_api.post_json takes extra headers (the sign-in) from GD Quiet 8.5.4 on. An add-on works
# on every stable with its hooks (8.4.8 and later), so on an older one the request is sent here.
try:
    _POST_HEADERS = "headers" in inspect.signature(online_api.post_json).parameters
except (TypeError, ValueError):
    _POST_HEADERS = False


def _post_json(url: str, body: dict[str, Any], token: str) -> Any:
    if _POST_HEADERS:
        return online_api.post_json(url, body, UA, 10.0, headers={"Authorization": f"Bearer {token}"})
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Content-Type": "application/json", "User-Agent": UA, "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


def standing(members: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """First to beat it, then the best %, then fewer attempts."""
    return sorted(members, key=lambda m: (m.get("finished_at") is None, m.get("finished_at") or 0, -float(m.get("best") or 0),
                                          int(m.get("attempts") or 0)))


def news(old: dict[str, Any], new: dict[str, Any], now: float) -> list[str]:
    """What happened in a race between two looks: someone beat it, someone passed you, it's over."""
    was = {m["ref"]: m for m in old["members"]}
    me = next((m for m in new["members"] if m["you"]), None)
    my_old = next((m for m in old["members"] if m["you"]), me)
    out = []
    for m in new["members"]:
        before = was.get(m["ref"])
        if m["you"] or me is None or my_old is None:
            continue
        if before is None:
            out.append(f"{m['name']} joined your race on {new['level']}")
        elif m["finished_at"] is not None and before["finished_at"] is None:
            out.append(f"{m['name']} beat {new['level']}!")
        elif m["best"] > me["best"] and before["best"] <= my_old["best"]:
            out.append(f"{m['name']} passed you on {new['level']}: {m['best']:g}%")
    if new["ends_at"] <= now < new["ends_at"] + 86400 and not old.get("over"):
        first = standing(new["members"])[0]
        won = f"{'you' if first['you'] else first['name']} won with {first['best']:g}%" if first["best"] > 0 else "nobody got anywhere this time"
        out.append(f"The race on {new['level']} is over: {won}")
    return out


def tell(app: Any, text: str, *args: Any, **how: Any) -> None:
    """To whoever plays: GD Quiet's own message window, in your language. (Before 8.8.5 there was only the
    OBS overlay for that.)"""
    if hasattr(app, "tell_player"):
        app.tell_player(text, *args, **how)
        return
    for i, arg in enumerate(args):
        text = text.replace("{" + str(i) + "}", str(arg))
    app._raise_alert(text)


class Race:
    PAGE_METHODS = ("state", "race_start", "race_join", "race_leave", "race_copy")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.path = data_file(app, "race")
        raw = load_json(self.path, {})
        self.account = str(raw.get("account") or "")
        self.races: list[dict[str, Any]] = self._clean(raw.get("races"))
        offset = raw.get("offset")
        self.offset = float(offset) if isinstance(offset, (int, float)) and not isinstance(offset, bool) else 0.0
        self.worker = Worker("GDQuiet-Race")
        self.message = ""
        self.busy = False
        self._synced = float("-inf")
        self._dirty = False                # a new best to send
        self._waiting: list[str] = []      # alerts, held until the attempt is over
        self._lock = threading.RLock()

    # ---- the helper ----

    @staticmethod
    def _clean(raw: Any) -> list[dict[str, Any]]:
        """The races as the helper (or the file) gave them; anything malformed is left out."""
        out = []
        for r in raw if isinstance(raw, list) else []:
            try:
                members = [{"ref": str(m["ref"]), "name": str(m["name"])[:40], "you": m["you"] is True, "joined_at": float(m["joined_at"]),
                            "best": round(float(m["best"]), 2), "attempts": int(m["attempts"]),
                            "finished_at": None if m.get("finished_at") is None else float(m["finished_at"])} for m in r["members"]]
                if members:
                    out.append({"code": str(r["code"]), "level": str(r["level"])[:80], "level_id": str(r.get("level_id") or ""),
                                "ends_at": float(r["ends_at"]), "over": r.get("over") is True, "members": members})
            except (KeyError, TypeError, ValueError):
                continue
        return out

    def _post(self, action: str, body: dict[str, Any]) -> dict[str, Any]:
        if not online_api.allowed():
            raise RaceError("GD Quiet's online features are off.")
        token = self.app.auth.access_token() if self.app.auth.user_id() else None
        if not token:
            raise RaceError("Sign in with Discord first (Settings).")
        try:
            data = _post_json(URL + action, body, token)
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 401):
                try:
                    said = json.loads(exc.read().decode("utf-8")).get("error")
                except Exception:
                    said = None
                raise RaceError(str(said or "That didn't work.")[:200]) from None
            raise RaceError("Races aren't available right now. Try again later.") from None
        except (OSError, ValueError):
            raise RaceError("Couldn't reach GD Quiet's server. Check your connection.") from None
        if not isinstance(data, dict) or not isinstance(data.get("races"), list):
            raise RaceError("Races aren't available right now. Try again later.")
        return data

    def _do(self, action: str, body: dict[str, Any], quiet: bool = False) -> None:
        account = str(self.app.auth.user_id() or "")
        try:
            data = self._post(action, body)
            if account != str(self.app.auth.user_id() or ""):
                return   # (signed out, or in as someone else, meanwhile)
            self._take(data, account)
            if not quiet:
                self.message = ""
        except RaceError as exc:
            if not quiet:
                self.message = str(exc)
        except Exception:
            log().exception("Friend race: %s failed", action or "start")
            if not quiet:
                self.message = "That didn't work. Try again later."
        finally:
            self._synced = time.monotonic()
            self.busy = False

    def _take(self, data: dict[str, Any], account: str) -> None:
        races = self._clean(data["races"])
        now = time.time()
        with self._lock:
            old = {r["code"]: r for r in self.races} if account == self.account else {}
            try:   # (this PC's clock against the helper's: run times are this PC's)
                self.offset = now - float(data.get("now"))   # type: ignore[arg-type]
            except (TypeError, ValueError):
                self.offset = 0.0
            for r in races:
                if r["code"] in old:
                    self._waiting += news(old[r["code"]], r, now - self.offset)
                r["over"] = r["ends_at"] <= now - self.offset
            self.races, self.account = races, account
            save_json(self.path, {"account": account, "offset": self.offset, "races": races})

    # ---- your numbers ----

    def _key(self, race: dict[str, Any]) -> str:
        """The saved level a race is on (by its ID; by name when either has none)."""
        rows = self.app._levels_state(self.app._snapshot_cfg())
        lid, name = race["level_id"], race["level"].casefold()
        if lid:
            for r in rows:
                if r["level_id"] == lid:
                    return r["key"]
        return next((r["key"] for r in rows if r["name"].casefold() == name and not (lid and r["level_id"])), "")

    def _mine(self, race: dict[str, Any]) -> dict[str, Any] | None:
        """{"code", "best", "attempts"} from the runs since you joined (never less than was sent)."""
        me = next((m for m in race["members"] if m["you"]), None)
        key = self._key(race)
        if me is None or not key:
            return None
        since, until = me["joined_at"] + self.offset, race["ends_at"] + self.offset
        best, attempts = 0.0, 0
        for run in reversed(self.app.run_stats.runs_of(key)):
            if len(run) < 3 or run[2] < since:
                break
            if run[0] <= FULL_START and run[2] <= until:
                best, attempts = max(best, float(run[1])), attempts + 1
        return {"code": race["code"], "best": max(best, me["best"]), "attempts": max(attempts, me["attempts"])}

    def _live(self) -> list[dict[str, Any]]:
        now = time.time() - self.offset
        with self._lock:
            if self.account != str(self.app.auth.user_id() or ""):
                return []
            return [r for r in self.races if not r["over"] and r["ends_at"] > now - 86400]

    def _sync(self) -> None:
        self._dirty = False
        try:
            progress = [p for p in map(self._mine, self._live()) if p]
        except Exception:   # (never left "busy": no race would be updated again)
            log().exception("Friend race: couldn't work out your numbers")
            self._synced, self.busy = time.monotonic(), False
            return
        self._do("/sync", {"progress": progress}, quiet=True)

    def _ask_sync(self) -> None:
        if not self.busy:
            self.busy = True
            self.worker.put(self._sync)

    # ---- hooks ----

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        if event in ("died", "level_complete") and self._live():
            self._dirty = True
        if event in ("died", "level_complete", "level_ends"):
            self._say()

    def _say(self) -> None:
        with self._lock:
            lines, self._waiting = self._waiting, []
        if lines and cfg(self.app, "rce_alerts")["rce_alerts"]:
            text = "; ".join(lines[-3:])
            tell(self.app, "{0}", text, kind="race")
            # And a Windows notification, for when GD Quiet isn't in front (never over the game:
            # the app holds it back while you play). Older GD Quiets without notifications: just the alert.
            notify = getattr(self.app, "_notify", None)
            if callable(notify):
                try:
                    notify("race", "Friend race", text)
                except Exception:
                    log().info("Friend race: couldn't show the notification")

    def tick(self) -> None:
        in_level = bool(self.app._in_level_now())
        if self._waiting and not in_level:
            self._say()
        live = self._live()
        if not live or not online_api.allowed():
            return
        gap = time.monotonic() - self._synced
        if (self._dirty and gap >= SOON_S) or gap >= (PLAYING_S if in_level else IDLE_S):
            self._ask_sync()

    def close(self) -> None:
        self.worker.stop()

    # ---- the page ----

    def _start(self, action: str, body: dict[str, Any]) -> dict[str, Any]:
        self.message, self.busy = "", True
        self.worker.put(lambda: self._do(action, body))
        return self._show()

    def race_start(self, key: Any, hours: Any) -> dict[str, Any]:
        lv = next((r for r in self.app._levels_state(self.app._snapshot_cfg()) if r["key"] == key), None)
        if lv is None or hours not in HOURS:
            self.message = "Pick a level to race on."
            return self._show()
        return self._start("", {"level": lv["name"], "level_id": lv["level_id"], "hours": hours})

    def race_join(self, code: Any) -> dict[str, Any]:
        return self._start("/join", {"code": str(code or "")[:20]})

    def race_leave(self, code: Any) -> dict[str, Any]:
        return self._start("/leave", {"code": str(code or "")[:20]})

    def race_copy(self, code: Any) -> dict[str, Any]:
        if any(r["code"] == code for r in self.races):
            self.message = f"Copied {code}: send it to your friends." if self.app.copy_text(str(code)) else "Couldn't copy the code."
        return self._show()

    def state(self) -> dict[str, Any]:
        """The tab is open: the others' numbers are kept fresh (and races joined on another PC show up)."""
        if self.app.auth.user_id() and online_api.allowed() and time.monotonic() - self._synced >= OPEN_S:
            self._ask_sync()
        return self._show()

    def _show(self) -> dict[str, Any]:
        account = str(self.app.auth.user_id() or "")
        now = time.time() - self.offset
        with self._lock:
            races = self.races if account and account == self.account else []
            shown = [{"code": r["code"], "level": r["level"], "level_id": r["level_id"], "left": max(0, int(r["ends_at"] - now)),
                      "saved": bool(self._key(r)),
                      "members": [{k: m[k] for k in ("name", "you", "best", "attempts")} | {"finished": m["finished_at"] is not None}
                                  for m in standing(r["members"])]} for r in races]
        levels = [{"key": lv["key"], "name": lv["name"]} for lv in self.app._levels_state(self.app._snapshot_cfg())]
        return {"signed_in": bool(account), "races": shown, "levels": levels, "busy": self.busy, "message": self.message,
                "current": str(getattr(self.app, "_active_level_key", "") or "")}


DEFAULTS: dict[str, Any] = {"rce_alerts": True}


def make(app: Any) -> Race:
    return Race(app)
