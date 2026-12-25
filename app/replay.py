"""GD Replay: your year in Geometry Dash (the Replay tab, shown from December to the first week
of January, like a year-end wrapped).

Pure: it takes what GD Quiet already keeps on this PC and works out the year's numbers. Nothing is
sent anywhere. Only Geometry Dash stats: no FPS, lag or other performance numbers.

Where each number comes from:
- runs.json (RunStats): per level, each day's [best % from 0, runs, completions], and the recent
  runs as [start, end, time]. The day rows count every run; the timed runs (the latest 3,000 per
  level) give the hours, the time of day and where full runs ended (deaths).
- the saved levels (settings): name, difficulty, stars, level ID.
- goals (settings): when each was reached.
- heart_rate.db: the year's highest heart rate in a level (kept 60 days, so often only December).
"""

from __future__ import annotations

import datetime as _dt
import time
from typing import Any

COMPLETE = 99.95
SESSION_GAP_S = 15 * 60          # runs further apart than this are separate sittings
RUN_TAIL_S = 30                  # the time after a sitting's last run, counted as played
DEMONS = ("easy_demon", "medium_demon", "hard_demon", "insane_demon", "extreme_demon")
DIFFICULTY_ORDER = ("auto", "easy", "normal", "hard", "harder", "insane") + DEMONS
DIFFICULTY_NAMES = {"auto": "Auto", "easy": "Easy", "normal": "Normal", "hard": "Hard", "harder": "Harder", "insane": "Insane",
                    "easy_demon": "Easy Demon", "medium_demon": "Medium Demon", "hard_demon": "Hard Demon",
                    "insane_demon": "Insane Demon", "extreme_demon": "Extreme Demon", "demon": "Demon", "unrated": "Unrated", "na": "N/A"}
NEMESIS_MIN_PCT = 10             # deaths under this (quick restarts at the start) don't make a nemesis

# The Replay is shown from December 1 to January 7 (the year just ended, in January).
SHOW_FROM = (12, 1)
SHOW_UNTIL = (1, 7)


def replay_year(today: _dt.date) -> int | None:
    """The year GD Replay covers today, or None outside its weeks."""
    if (today.month, today.day) >= SHOW_FROM:
        return today.year
    if (today.month, today.day) <= SHOW_UNTIL:
        return today.year - 1
    return None


def _year_bounds(year: int) -> tuple[float, float]:
    return (time.mktime((year, 1, 1, 0, 0, 0, 0, 0, -1)), time.mktime((year + 1, 1, 1, 0, 0, 0, 0, 0, -1)))


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def difficulty_rank(d: Any) -> int:
    d = str(d or "")
    if d == "demon":
        return DIFFICULTY_ORDER.index("hard_demon")   # (a demon of unknown kind: in the middle of them)
    return DIFFICULTY_ORDER.index(d) if d in DIFFICULTY_ORDER else -1


def is_demon(d: Any) -> bool:
    return str(d or "") in DEMONS or str(d or "") == "demon"


def _streak(days: list[str]) -> tuple[int, str, str]:
    """The longest run of days in a row: (length, first day, last day)."""
    best, start, end = 0, "", ""
    run, run_start, prev = 0, "", None
    for d in sorted(set(days)):
        day = _dt.date.fromisoformat(d)
        if prev is not None and (day - prev).days == 1:
            run += 1
        else:
            run, run_start = 1, d
        if run > best:
            best, start, end = run, run_start, d
        prev = day
    return best, start, end


def level_stats(profile: dict[str, Any], use_game: bool = True) -> dict[str, float]:
    """A level's best % and attempts as the Levels tab shows them (LevelsMixin._level_stats_for_display):
    Geometry Dash's own numbers when GD Quiet has read them (from game memory or the save file, so
    they count play without GD Quiet open too), else GD Quiet's own count. With Settings > Best % and
    attempts on "Counted by GD Quiet" (`use_game` False), only GD Quiet's."""
    # (Exactly the Levels tab's rule, odd values included: the two must never disagree.)
    gd_best = profile.get("gd_best") if use_game and isinstance(profile.get("gd_best"), (int, float)) else None
    gd_attempts = profile.get("gd_attempts") if use_game and isinstance(profile.get("gd_attempts"), int) else None
    return {"best": float(gd_best if gd_best is not None else (_num(profile.get("best_percent")) or 0.0)),
            "attempts": int(gd_attempts if gd_attempts is not None else (_num(profile.get("attempts")) or 0))}


def _merged_levels(profiles: dict[str, dict[str, Any]], startpos: dict[str, str], use_game: bool,
                   run_rows: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Every level with the Levels tab's numbers (all time: Geometry Dash doesn't say when an attempt
    was), and what GD Quiet saw of it this year (`run_rows`: the beat day, days played). A start position
    copy's attempts count for its level; one with no level of its own stays, marked as a copy."""
    rows: dict[str, dict[str, Any]] = {}
    for key, prof in (profiles or {}).items():
        if not isinstance(prof, dict):
            continue
        st = level_stats(prof, use_game)
        if st["attempts"] <= 0 and st["best"] <= 0:
            continue
        diff = str(prof.get("difficulty") or "")
        run = run_rows.get(key) or {}
        rows[key] = {"key": key, "name": str(prof.get("name") or key)[:80], "level_id": str(prof.get("level_id") or ""),
                     "difficulty": diff, "difficulty_name": DIFFICULTY_NAMES.get(diff, ""),
                     "runs": st["attempts"], "best": round(st["best"], 2), "beaten": st["best"] >= COMPLETE,
                     # (A day only when GD Quiet saw it beaten for the first time this year.)
                     "beat_day": str(run.get("beat_day") or "") if st["best"] >= COMPLETE and run.get("first_beaten") else "", "days": int(run.get("days") or 0),
                     "copy": key in startpos}
        rows[key]["ever"] = rows[key]["beaten"]
    # Levels GD Quiet saw this year that aren't saved any more: what it saw.
    for key, run in run_rows.items():
        if key not in rows:
            rows[key] = {k: run[k] for k in ("key", "name", "level_id", "difficulty", "difficulty_name", "runs", "days", "copy")}
            rows[key].update(best=run["best"] or 0.0, beaten=bool(run["ever"]), ever=bool(run["ever"]),
                             beat_day=run["beat_day"] if run["first_beaten"] else "")
    for key in list(rows):
        parent = startpos.get(key)
        if parent and parent in rows and parent not in startpos:
            rows[parent]["runs"] += rows.pop(key)["runs"]
    return list(rows.values())


def build_replay(year: int, run_levels: dict[str, dict[str, Any]], profiles: dict[str, dict[str, Any]],
                 goals: list[dict[str, Any]] | None = None, heart: dict[str, Any] | None = None,
                 startpos: dict[str, str] | None = None, use_game: bool = True) -> dict[str, Any]:
    """The year's numbers. `run_levels`: RunStats.export() ({key: {name, runs, days}});
    `profiles`: the saved levels ({key: profile}); `heart`: HeartRateStore.replay_summary() or None;
    `startpos`: start position copies ({copy key: its level's key, or "" when it has none}). A copy's
    runs count for its level; its own "best from 0" is from a start position, so it's never a best,
    a beaten level or a close call. `use_game`: Settings > Best % and attempts (see level_stats).

    Two kinds of number: each level's attempts, best and beaten are the Levels tab's (all time, and
    counting play with GD Quiet closed); when you played (days, months, the clock, sittings, deaths,
    new bests) is from the runs GD Quiet saw this year, the only ones with a time."""
    ystr = f"{year}-"
    startpos = startpos or {}
    extra_runs: dict[str, int] = {}   # (a level's start position copies' runs, added to it)
    t0, t1 = _year_bounds(year)
    levels: list[dict[str, Any]] = []
    day_runs: dict[str, int] = {}
    timed: list[tuple[float, float, float, str]] = []   # (time, start, end, level key)
    # A copy's runs only go to its level when that level was played this year and isn't a copy itself
    # (otherwise the copy stays a level of its own, marked as a copy).
    played_now = {k for k, lv in (run_levels or {}).items()
                  if sum(int(v[1]) for d, v in (lv.get("days") or {}).items() if d.startswith(ystr)) > 0}
    for key, lv in (run_levels or {}).items():
        days_all = lv.get("days") or {}
        days = {d: v for d, v in days_all.items() if d.startswith(ystr)}
        runs = sum(int(v[1]) for v in days.values())
        if runs <= 0:
            continue
        parent = startpos.get(key)
        if parent and parent in played_now and parent not in startpos:
            extra_runs[parent] = extra_runs.get(parent, 0) + runs
            for d, v in days.items():
                day_runs[d] = day_runs.get(d, 0) + int(v[1])
            for r in lv.get("runs") or []:
                if len(r) >= 3 and t0 <= r[2] < t1:
                    timed.append((float(r[2]), max(1.0, float(r[0])), float(r[1]), parent))   # (a start position: never a death from 0)
            continue
        copy = key in startpos
        for d, v in days.items():
            day_runs[d] = day_runs.get(d, 0) + int(v[1])
        earlier = [v for d, v in days_all.items() if d < f"{year}-01-01"]
        best_before = max([v[0] for v in earlier if v[0] >= 0] or [-1.0])
        best = max([v[0] for v in days.values() if v[0] >= 0] or [-1.0])
        # New bests: each day this year whose best from 0 beat everything before it.
        # (A level's first day only sets its best: a leap is an improvement after that.)
        new_bests, top, leap, leap_from, leap_to = 0, best_before, 0.0, 0.0, 0.0
        for d in sorted(days):
            b = days[d][0]
            if b > top + 0.001 and b > 0:
                if top >= 0 and b - top > leap:
                    leap, leap_from, leap_to = b - top, top, b
                new_bests += 1
                top = b
        if copy:
            new_bests, leap, best = 0, 0.0, -1.0
        beaten = best >= COMPLETE
        beat_day = min((d for d, v in days.items() if v[0] >= COMPLETE), default="") if beaten else ""
        prof = profiles.get(key) or {}
        diff = str(prof.get("difficulty") or "")
        levels.append({
            "key": key, "name": str(prof.get("name") or lv.get("name") or key)[:80], "level_id": str(prof.get("level_id") or ""),
            "difficulty": diff, "difficulty_name": DIFFICULTY_NAMES.get(diff, ""), "stars": int(_num(prof.get("stars")) or 0),
            "runs": runs, "completions": sum(int(v[2]) for v in days.values()),
            "best": round(best, 2) if best >= 0 else None, "best_before": round(best_before, 2) if best_before >= 0 else None,
            "beaten": beaten, "first_beaten": beaten and best_before < COMPLETE, "beat_day": beat_day,
            "ever": beaten or best_before >= COMPLETE,   # (beaten this year or before)
            "new_bests": new_bests, "leap": round(leap, 2), "leap_from": round(leap_from, 2), "leap_to": round(leap_to, 2), "new": not earlier, "days": len(days), "copy": copy,
        })
        for r in lv.get("runs") or []:
            if len(r) >= 3 and t0 <= r[2] < t1:
                timed.append((float(r[2]), float(r[0]), float(r[1]), key))

    by_key = {lv["key"]: lv for lv in levels}
    for k, n in extra_runs.items():
        if k in by_key:
            by_key[k]["runs"] += n
    total_runs = sum(lv["runs"] for lv in levels)
    # The Levels tab's numbers for every level (all time).
    merged = _merged_levels(profiles, startpos, use_game, by_key)
    if not levels and not merged:
        return {"year": year, "empty": True}
    real = [lv for lv in merged if not lv["copy"]]
    played = sorted(real or merged, key=lambda lv: (-lv["runs"], lv["name"].casefold()))

    # Time: the timed runs, put into sittings.
    timed.sort()
    seconds, sittings, longest = 0.0, 0, 0.0
    hours = [0] * 24
    weekdays = [0] * 7
    first = last = None
    s_start = s_end = None
    for t, _s, _e, _k in timed:
        lt = time.localtime(t)
        hours[lt.tm_hour] += 1
        weekdays[lt.tm_wday] += 1
        if s_end is None or t - s_end > SESSION_GAP_S:
            if s_end is not None:
                length = s_end - s_start + RUN_TAIL_S
                seconds += length
                longest = max(longest, length)
            sittings += 1
            s_start = t
        s_end = t
    if s_end is not None:
        length = s_end - s_start + RUN_TAIL_S
        seconds += length
        longest = max(longest, length)
    if timed:
        first, last = timed[0], timed[-1]

    # Deaths: full runs (from 0) that ended before the end, by where they ended.
    death_bins = [0] * 100
    level_deaths: dict[tuple[str, int], int] = {}
    deaths = 0
    practice_runs = 0
    for _t, s, e, k in timed:
        if s > 0:
            practice_runs += 1
            continue
        if e < COMPLETE:
            deaths += 1
            p = min(99, max(0, int(e)))
            death_bins[p] += 1
            if p >= NEMESIS_MIN_PCT and not by_key[k]["copy"]:
                level_deaths[(k, p)] = level_deaths.get((k, p), 0) + 1
    nemesis = None
    if level_deaths:
        (nk, np_), nd = max(level_deaths.items(), key=lambda kv: (kv[1], kv[0][1]))
        if nd >= 3:
            nemesis = {"name": by_key[nk]["name"], "percent": np_, "deaths": nd}

    # The calendar: days played, the busiest, the longest streak, each month.
    days_played = sorted(day_runs)
    busiest = max(day_runs.items(), key=lambda kv: (kv[1], kv[0])) if day_runs else ("", 0)
    streak, streak_from, streak_to = _streak(days_played)
    months = [0] * 12
    for d, n in day_runs.items():
        months[int(d[5:7]) - 1] += n

    beaten = [lv for lv in real if lv["beaten"]]
    demons = [lv for lv in beaten if is_demon(lv["difficulty"])]
    hardest = max(demons, key=lambda lv: (difficulty_rank(lv["difficulty"]), lv["runs"]), default=None)
    unbeaten = [lv for lv in real if not lv["beaten"]]
    grind = max(unbeaten, key=lambda lv: (lv["runs"], lv["best"] or 0), default=None)
    close = max((lv for lv in unbeaten if (lv["best"] or 0) >= 50), key=lambda lv: (lv["best"] or 0, lv["runs"]), default=None)
    leap = max((lv for lv in levels if lv["leap"] > 0), key=lambda lv: lv["leap"], default=None)
    spread: dict[str, int] = {}
    for lv in real:
        if lv["difficulty"]:
            spread[lv["difficulty"]] = spread.get(lv["difficulty"], 0) + 1
    goals_done = []
    for g in goals or []:
        at = _num(g.get("done_at"))
        if at is not None and t0 <= at < t1:
            goals_done.append({"text": str(g.get("text") or g.get("label") or g.get("kind") or "")[:80], "at": int(at)})

    peak_hour = max(range(24), key=lambda h: hours[h]) if timed else None
    return {
        "year": year,
        "empty": False,
        "runs": total_runs,                                  # (this year, the runs GD Quiet saw)
        "attempts": sum(lv["runs"] for lv in merged),        # (all time, as the Levels tab counts them)
        "levels_played": len(real),
        "levels_this_year": sum(1 for lv in levels if not lv["copy"]),   # (played with GD Quiet open)
        "new_levels": sum(1 for lv in levels if lv["new"] and not lv["copy"]),
        "seconds": int(seconds),
        "sittings": sittings,
        "longest_sitting": int(longest),
        "days_played": len(days_played),
        "day_runs": day_runs,
        "busiest_day": {"day": busiest[0], "runs": busiest[1]},
        "streak": {"days": streak, "from": streak_from, "to": streak_to},
        "months": months,
        "hours": hours,
        "weekdays": weekdays,
        "peak_hour": peak_hour,
        "personality": personality(hours) if timed else "",
        "first_run": {"name": by_key[first[3]]["name"], "at": int(first[0])} if first else None,
        "last_run": {"name": by_key[last[3]]["name"], "at": int(last[0])} if last else None,
        "top": [{k: lv[k] for k in ("name", "runs", "best", "beaten", "ever", "difficulty", "difficulty_name")} for lv in played[:5]],
        "names": [lv["name"] for lv in played if not lv["copy"]][:24],
        "most_played": {k: played[0][k] for k in ("name", "runs", "best", "beaten", "ever", "difficulty", "difficulty_name", "level_id", "days")},
        "beaten": [{k: lv[k] for k in ("name", "difficulty", "difficulty_name", "beat_day", "runs")}
                   for lv in sorted(beaten, key=lambda lv: (-difficulty_rank(lv["difficulty"]), lv["name"].casefold()))],
        "demons_beaten": len(demons),
        "hardest_demon": {k: hardest[k] for k in ("name", "difficulty", "difficulty_name", "runs", "beat_day")} if hardest else None,
        "grind": {k: grind[k] for k in ("name", "runs", "best", "difficulty", "difficulty_name")} if grind else None,
        "closest": {k: close[k] for k in ("name", "best", "runs", "difficulty", "difficulty_name")} if close else None,
        "new_bests": sum(lv["new_bests"] for lv in levels),
        "biggest_leap": {"name": leap["name"], "from": leap["leap_from"], "to": leap["leap_to"], "leap": leap["leap"]} if leap else None,
        "deaths": deaths,
        "death_bins": death_bins,
        "nemesis": nemesis,
        "practice_runs": practice_runs,
        "timed_runs": len(timed),
        "difficulties": [{"difficulty": d, "name": DIFFICULTY_NAMES.get(d, d), "levels": n}
                         for d, n in sorted(spread.items(), key=lambda kv: difficulty_rank(kv[0]))],
        "goals": sorted(goals_done, key=lambda g: g["at"]),
        "heart": heart if heart and heart.get("max_bpm") else None,
    }


def personality(hours: list[int]) -> str:
    """When you play most, as a name: Early bird, Daytime player, Evening grinder or Night owl."""
    parts = {"early": sum(hours[5:11]), "day": sum(hours[11:17]), "evening": sum(hours[17:22]),
             "night": sum(hours[22:24]) + sum(hours[0:5])}
    top = max(parts, key=lambda k: parts[k])
    return {"early": "Early bird", "day": "Daytime player", "evening": "Evening grinder", "night": "Night owl"}[top]
