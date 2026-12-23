"""The Phone alerts add-on: a notification on your phone for a new best, beating a level or
reaching a goal, through ntfy (a free notification app: no account). GD Quiet makes up a
random topic name; you subscribe to it in the ntfy app, and only what's listed here is sent
(the level's name and the %)."""

from __future__ import annotations

import os
import secrets
import time
import urllib.request
from typing import Any

from addon_kit import Worker, cfg
from diagnostics import log

SERVER = "https://ntfy.sh/"


def new_topic() -> str:
    return "gdquiet-" + secrets.token_urlsafe(12).replace("_", "x").replace("-", "y").lower()


def valid_topic(topic: Any) -> bool:
    t = str(topic or "")
    return 8 <= len(t) <= 64 and all(c.isalnum() or c in "-_" for c in t)


class Phone:
    PAGE_METHODS = ("state", "phone_test", "phone_new_topic")

    def __init__(self, app: Any, worker: Worker) -> None:
        self.app = app
        self.worker = worker
        self.last = ""             # what the last send did, for the tab

    def _topic(self) -> str:
        topic = str(cfg(self.app, "ph_topic")["ph_topic"] or "")
        if not valid_topic(topic):
            topic = new_topic()
            with self.app.cfg_lock:
                self.app.cfg["ph_topic"] = topic
            self.app._save_cfg()
        return topic

    def _level(self) -> str:
        try:
            values = self.app._rule_values()
            return str(values.get("level.name") or "")
        except Exception:
            return ""

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        c = cfg(self.app, "ph_on", "ph_best", "ph_complete", "ph_goal")
        if not c["ph_on"]:
            return
        level = self._level()
        pct = params.get("percent")
        if event == "new_best" and c["ph_best"] and isinstance(pct, (int, float)):
            self.worker.put(lambda: self.send("New best", f"{pct:g}% on {level}" if level else f"{pct:g}%", "tada"))
        elif event == "level_complete" and c["ph_complete"] and params.get("full") is not False:   # (not from a start position)
            self.worker.put(lambda: self.send("Level beaten", f"You beat {level}!" if level else "You beat the level!", "trophy"))
        elif event == "goal_reached" and c["ph_goal"]:
            self.worker.put(lambda: self.send("Goal reached", f"A goal on {level}" if level else "You reached a goal", "dart"))

    def send(self, title: str, message: str, tag: str = "") -> bool:
        if os.environ.get("GDQUIET_NO_DOWNLOADS"):
            return False
        req = urllib.request.Request(SERVER + self._topic(), data=message.encode("utf-8"), method="POST",
                                     headers={"Title": title, "Tags": tag, "User-Agent": "GDQuiet-PhoneAlerts"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                ok = 200 <= resp.status < 300
        except Exception as exc:
            self.last = f"Couldn't send it: {exc}"
            log().info("Phone alerts: %s", exc)
            return False
        self.last = f"Sent at {time.strftime('%H:%M')}" if ok else "ntfy didn't take it."
        return ok

    def phone_test(self) -> dict[str, Any]:
        self.send("GD Quiet", "Phone alerts work: this is a test.", "white_check_mark")
        return self.state()

    def phone_new_topic(self) -> dict[str, Any]:
        with self.app.cfg_lock:
            self.app.cfg["ph_topic"] = new_topic()
        self.app._save_cfg()
        return self.state()

    def state(self) -> dict[str, Any]:
        topic = self._topic()
        return {"topic": topic, "link": SERVER + topic, "last": self.last}

    def close(self) -> None:
        self.worker.stop()


DEFAULTS: dict[str, Any] = {"ph_on": False, "ph_topic": "", "ph_best": True, "ph_complete": True, "ph_goal": True}
PAGE_NEVER_SETS = ("ph_topic",)
PROFILE_KEYS = ("ph_on",)


def make(app: Any) -> Phone:
    return Phone(app, Worker("GDQuiet-Phone"))
