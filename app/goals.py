"""Goals (the Goals tab): targets you set, with progress from your runs.

Kinds:
    best     reach a % on a level from 0 (100 = beat it)
    runs     a number of runs a day (on one level, or all of them)
    streak   get through a part of a level (a practice section) this many times in a row,
             counted from when the goal was set

A goal can have a date to reach it by. "best" and "streak" goals are done once
reached; a "runs" goal is done for the day, and counts the days in a row it was met.
Kept in the settings ("goals"), so they back up and move with them.
"""

from __future__ import annotations

import math
import re
import secrets
import time
from typing import Any, Callable

KINDS = ("best", "runs", "streak")
MAX_GOALS = 40
MAX_MET_DAYS = 400
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class GoalError(ValueError):
    """A goal that can't be made. The message is for players."""


def _num(value: Any, lo: float, hi: float, what: str) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise GoalError(f"{what} needs to be a number.") from None
    if not math.isfinite(n) or n < lo or n > hi:
        raise GoalError(f"{what} needs to be from {lo:g} to {hi:g}.")
    return round(n, 2)


def make_goal(raw: Any, now: float | None = None, level_name: Callable[[str], str] = lambda k: k) -> dict[str, Any]:
    """A new goal from what the page sent. Raises GoalError."""
    if not isinstance(raw, dict):
        raise GoalError("That goal can't be read.")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise GoalError("Pick what kind of goal it is.")
    level = str(raw.get("level") or "")[:200]
    goal: dict[str, Any] = {"id": secrets.token_hex(6), "kind": kind, "level": level,
                            "created": int(now if now is not None else time.time())}
    if kind in ("best", "streak") and not level:
        raise GoalError("Pick a level for this goal.")
    if kind == "best":
        goal["target"] = _num(raw.get("target"), 1, 100, "The %")
    elif kind == "runs":
        goal["target"] = int(_num(raw.get("target"), 1, 10000, "The number of runs"))
        goal["met_days"] = []
    else:
        a = _num(raw.get("from"), 0, 99.5, "Where the part starts")
        b = _num(raw.get("to"), 0.5, 100, "Where the part ends")
        if b - a < 0.5:
            raise GoalError("The part has to end after it starts.")
        goal.update({"from": a, "to": b, "with_full": bool(raw.get("with_full", False)),
                     "target": int(_num(raw.get("target"), 1, 1000, "How many in a row"))})
    deadline = str(raw.get("deadline") or "")
    if deadline:
        if not DATE.match(deadline):
            raise GoalError("The date isn't a real date.")
        try:
            time.strptime(deadline, "%Y-%m-%d")
        except ValueError:
            raise GoalError("The date isn't a real date.") from None
        goal["deadline"] = deadline
    if level:
        goal["name"] = level_name(level)[:120]
    goal["done_at"] = None
    return goal


def clean_goals(value: Any) -> list[dict[str, Any]]:
    """The saved list, keeping only goals that make sense (a hand-edited or damaged file)."""
    out = []
    for g in value if isinstance(value, list) else []:
        if (isinstance(g, dict) and g.get("kind") in KINDS and isinstance(g.get("id"), str)
                and isinstance(g.get("target"), (int, float)) and not isinstance(g.get("target"), bool)):
            out.append(g)
    return out[:MAX_GOALS]


class Sources:
    """Where progress comes from (the app's run stats and saved bests)."""

    def __init__(self, best: Callable[[str], float], runs_on: Callable[[str, str], int],
                 streak: Callable[[str, float, float, bool, float], int], today: Callable[[], str]) -> None:
        self.best, self.runs_on, self.streak, self.today = best, runs_on, streak, today


def _days_in_a_row(met: list[str], today: str) -> int:
    """Days in a row the daily goal was met, up to today (or yesterday, if today isn't done yet)."""
    got = set(met)
    day = time.mktime(time.strptime(today, "%Y-%m-%d")) + 12 * 3600   # noon: no daylight-saving edge
    if today not in got:
        day -= 86400
    n = 0
    while time.strftime("%Y-%m-%d", time.localtime(day)) in got:
        n += 1
        day -= 86400
    return n


def progress(goal: dict[str, Any], src: Sources) -> dict[str, Any]:
    """How far along a goal is: value, target, fraction, done."""
    kind, target = goal["kind"], float(goal["target"])
    today = src.today()
    if kind == "best":
        value = src.best(goal.get("level") or "")
    elif kind == "runs":
        value = float(src.runs_on(today, goal.get("level") or ""))
    else:
        value = float(src.streak(goal.get("level") or "", float(goal["from"]), float(goal["to"]),
                                 bool(goal.get("with_full")), float(goal.get("created") or 0)))
    reached = value >= target - 1e-9
    out = {"value": value, "target": target, "fraction": max(0.0, min(1.0, value / target)) if target else 0.0,
           "reached": reached}
    if kind == "runs":
        met = [d for d in goal.get("met_days") or [] if isinstance(d, str)]
        out["days_in_a_row"] = _days_in_a_row(met + ([today] if reached else []), today)
        out["done"] = False
    else:
        out["done"] = bool(goal.get("done_at")) or reached
    deadline = goal.get("deadline")
    if isinstance(deadline, str) and DATE.match(deadline):
        days = (time.mktime(time.strptime(deadline, "%Y-%m-%d")) - time.mktime(time.strptime(today, "%Y-%m-%d"))) / 86400
        out["days_left"] = int(round(days))
    return out


def check(goals: list[dict[str, Any]], src: Sources, now: float, only_level: str | None = None
          ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Goals reached just now: (the updated list, the goals reached). `only_level`:
    only goals for that level (and all-level ones) are worked out, after a run there."""
    reached: list[dict[str, Any]] = []
    out = []
    today = src.today()
    for g in goals:
        if only_level is not None and g.get("level") not in ("", only_level):
            out.append(g)
            continue
        if g["kind"] != "runs" and g.get("done_at"):
            out.append(g)
            continue
        if g["kind"] == "runs" and today in (g.get("met_days") or []):
            out.append(g)
            continue
        p = progress(g, src)
        if not p["reached"]:
            out.append(g)
            continue
        if g["kind"] == "runs":
            g = {**g, "met_days": ([d for d in g.get("met_days") or [] if isinstance(d, str)] + [today])[-MAX_MET_DAYS:]}
        else:
            g = {**g, "done_at": int(now)}
        out.append(g)
        reached.append(g)
    return out, reached


def add_days(goals: list[dict[str, Any]], src: Sources, days: set[str]) -> list[dict[str, Any]]:
    """Daily goals met on days gone by whose runs were only added now (GD Quiet Watcher):
    those days count in the days in a row. Today is check()'s, and so is telling the player."""
    out = []
    for g in goals:
        if g["kind"] == "runs":
            met = {d for d in g.get("met_days") or [] if isinstance(d, str)}
            since = time.strftime("%Y-%m-%d", time.localtime(float(g.get("created") or 0)))
            new = {d for d in days if since <= d < src.today() and d not in met
                   and src.runs_on(d, g.get("level") or "") >= float(g["target"]) - 1e-9}
            if new:
                g = {**g, "met_days": sorted(met | new)[-MAX_MET_DAYS:]}
        out.append(g)
    return out


def describe(goal: dict[str, Any]) -> str:
    """One line: "Bloodbath: 80% from 0", "100 runs a day", "Bloodbath: 62-78% 5 times in a row"."""
    name = goal.get("name") or ""
    target = goal["target"]
    show = lambda v: f"{float(v):.2f}".rstrip("0").rstrip(".")   # noqa: E731
    if goal["kind"] == "best":
        text = "beat it" if float(target) >= 100 else f"{show(target)}% from 0"
    elif goal["kind"] == "runs":
        text = f"{int(target)} {'run' if int(target) == 1 else 'runs'} a day"
    else:
        text = f"{show(goal['from'])}-{show(goal['to'])}% {int(target)} {'time' if int(target) == 1 else 'times'} in a row"
    return f"{name}: {text}" if name else text[:1].upper() + text[1:]
