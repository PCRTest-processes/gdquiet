"""The Staff console's `test <feature>`: a long look at one thing in the running app.

  1. its tab, opened again and again: how long that takes, and what's wrong with what it shows (a text
     that says "undefined", something sticking out of the page, a picture that isn't there, a button
     nobody can tell what it's for, an error in the page's code);
  2. what the page asks the app for about it, many times: errors, and how long each takes;
  3. what that left behind: warnings in the log, memory, threads;
  4. on the owner's PC with the code there: that feature's own tests, several times each
     (scripts/test_feature.py).

It only opens tabs and reads (the get_... methods): it never changes a setting, presses a button or
mutes, and it isn't done while a level is played. Nothing here lists the features: a tab or an add-on
is found by its name, as `open` does it in the Console."""

from __future__ import annotations

import inspect
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from config import app_data_dir

VISITS = 8              # times its tab is opened, each round
ASKS = 25               # times each method is asked, each round
SLOW_TAB_MS = 150.0     # a tab that takes longer than this to open is said to be slow
SLOW_ASK_MS = 100.0
LEAK_MB = 40
NOT_AGAIN = ("get_owner_info", "get_staff_console", "get_console")   # (asks GitHub every time; the consoles themselves)

# Put in the page once. Errors in its code are kept while it's tested.
PAGE_JS = r"""
(() => {
  if (window.staffCheck) return true;
  const errors = [];
  addEventListener("error", (e) => { errors.push(String(e.message || "error") + (e.filename ? ` (${e.filename.split("/").pop()}:${e.lineno})` : "")); });
  addEventListener("unhandledrejection", (e) => { errors.push("unhandled: " + String((e.reason && e.reason.message) || e.reason)); });
  // How to find it: its id, what it's for (data-...) or its class; and its text, or its row's.
  const what = (el) => {
    const mark = el.id ? `#${el.id}` : Object.values(el.dataset)[0] ? `[${Object.values(el.dataset)[0]}]` : el.classList.length ? `.${el.classList[0]}` : "";
    const text = el.textContent.trim() || ((el.parentElement && el.parentElement.closest("label,[class*=row]")) || el).textContent.trim();
    return `${el.tagName.toLowerCase()}${mark} "${text.replace(/\s+/g, " ").slice(0, 40)}"`;
  };
  const seen = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
  window.staffCheck = {
    find: (text) => { const tab = conFindTab(text); return tab ? { page: tab.page, name: tab.english } : null; },
    tabs: () => conTabs().map((tab) => tab.english.toLowerCase()),
    now: () => navCurrent(),
    open(page) {
      const from = performance.now();
      showPage(page);
      const view = document.getElementById(`view-${page}`);
      void (view && view.offsetHeight);   // (laid out, not only asked for)
      return performance.now() - from;
    },
    look(page) {
      const view = document.getElementById(`view-${page}`);
      if (!view || !seen(view)) return [`its page (view-${page}) didn't show`];
      const bad = [];
      const walk = document.createTreeWalker(view, NodeFilter.SHOW_TEXT);
      while (walk.nextNode()) {
        const text = walk.currentNode.data;
        if (/\bundefined\b|\bNaN\b|\[object |\bnull%|\{\d\}/.test(text) && walk.currentNode.parentElement.closest("script,style,template,pre") === null && seen(walk.currentNode.parentElement)) bad.push(`a text says "${text.trim().slice(0, 60)}"`);
      }
      const edge = view.getBoundingClientRect().right;
      for (const el of view.querySelectorAll("*")) {
        if (!seen(el)) continue;
        if (el.getBoundingClientRect().right > edge + 1.5) {
          let up = el.parentElement;
          while (up && up !== view.parentElement && getComputedStyle(up).overflowX === "visible") up = up.parentElement;
          if (!up || up === view.parentElement) bad.push(`sticks out of the page: ${what(el)}`);
        }
        if (el.matches("img") && el.complete && !el.naturalWidth && el.getAttribute("src")) bad.push(`a picture that isn't there: ${what(el)}`);
        if (el.matches("button,a[href],input:not([type=hidden]),select,textarea") && !((el.matches("button,a") && el.textContent.trim()) || el.getAttribute("aria-label")
            || el.title || el.getAttribute("aria-labelledby") || el.placeholder || (el.labels && el.labels.length))) bad.push(`has no name for a screen reader: ${what(el)}`);
        if (el.matches("button") && getComputedStyle(el).overflowX === "hidden" && el.scrollWidth > el.clientWidth + 1 && !el.title) bad.push(`its text is cut off: ${what(el)}`);
      }
      const ids = {};
      document.querySelectorAll("[id]").forEach((el) => { ids[el.id] = (ids[el.id] || 0) + 1; });
      Object.keys(ids).filter((k) => ids[k] > 1).forEach((k) => bad.push(`two things have the id ${k}`));
      return [...new Set(bad)].slice(0, 40);
    },
    errors: () => errors.splice(0),
    // How far it is, with a button that stops it: the console isn't on screen while the tabs are opened.
    bar(name, at, all, run) {
      let bar = document.querySelector(".staff-bar");
      if (!at) {
        if (bar) bar.remove();
        return;
      }
      if (!bar) {
        bar = document.createElement("div");
        bar.className = "staff-bar";
        bar.dataset.noI18n = "";
        bar.innerHTML = '<span></span><i></i><button type="button" class="btn ghost sm">Stop</button>';
        bar.lastChild.addEventListener("click", (e) => {
          e.target.disabled = true;
          e.target.textContent = "Stopping...";
          api().staff_console_stop(run);
        });
        document.body.appendChild(bar);
      }
      bar.firstChild.textContent = `Testing ${name}: ${at} of ${all}`;
      bar.children[1].style.setProperty("--at", `${(100 * at) / all}%`);
    },
  };
  return true;
})()
"""


def find_repo(folder: Path) -> Path | None:
    """GD Quiet's code on this PC: the folder the console is in (or above it), GDQUIET_REPO, or where
    GitHub Desktop and Visual Studio put it."""
    home = Path(os.environ.get("USERPROFILE") or str(Path.home()))
    likely = [folder, *folder.parents, Path(os.environ.get("GDQUIET_REPO") or folder)]
    likely += [home / where / "gdquiet" for where in ("Documents/GitHub", "OneDrive/Documents/GitHub", "source/repos", "GitHub")]
    return next((p for p in likely if (p / "scripts" / "test_feature.py").is_file() and (p / "app" / "updater.py").is_file()), None)


def _memory_mb() -> float:
    import psutil

    return psutil.Process().memory_info().rss / (1024 * 1024)


def _log_size() -> int:
    try:
        return (app_data_dir() / "gdquiet.log").stat().st_size
    except OSError:
        return 0


def _log_since(size: int) -> list[str]:
    try:
        with open(app_data_dir() / "gdquiet.log", "rb") as f:
            f.seek(size if size <= _log_size() else 0)   # (a new log since: all of it)
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [ln for ln in lines if re.search(r" (?:WARNING|ERROR|CRITICAL)\b|Traceback", ln)]


def methods_about(api: Any, words: list[str]) -> list[str]:
    """The page's read methods with one of those words in their names (and the state, which has a part of everything)."""
    found = ["get_state"]
    for name, fn in vars(type(api)).items():
        if name.startswith("get_") and name not in NOT_AGAIN and any(w in name for w in words):
            needed = [p for p in list(inspect.signature(fn).parameters.values())[1:] if p.default is p.empty]
            if not needed:
                found.append(name)
    return list(dict.fromkeys(found))


def look_at(app: Any, api: Any, what: str, rounds: int, say: Callable[[str], None], check: Callable[[], None],
            run: int = 0) -> tuple[bool, list[str]]:
    """(it's something in the app, what's wrong). `run`: the console's line, for the bar's Stop."""
    window = getattr(app, "window", None)
    page: dict[str, Any] | None = None
    if window is not None:
        window.evaluate_js(PAGE_JS)
        page = window.evaluate_js(f"staffCheck.find({json.dumps(what)})")
    word = re.sub(r"[^a-z0-9]+", "_", what.lower()).strip("_")
    words = [w for w in {word[:-1] if word.endswith("s") and len(word) > 4 else word, (page or {}).get("page")} if w]
    methods = methods_about(api, words)
    if page is None and len(methods) == 1:
        return False, []
    problems: list[str] = []
    memory, threads, log_at = _memory_mb(), threading.active_count(), _log_size()

    if page is not None and window is not None:
        back = window.evaluate_js("staffCheck.now()")
        times: list[float] = []
        found: dict[str, int] = {}
        try:
            window.evaluate_js("staffCheck.errors()")
            for visit in range(1, rounds * VISITS + 1):
                check()
                if app._in_level_now():
                    problems.append("stopped: you started playing a level")
                    break
                window.evaluate_js(f"staffCheck.bar({json.dumps(page['name'])}, {visit}, {rounds * VISITS}, {int(run)})")
                window.evaluate_js("staffCheck.open('overview' === staffCheck.now() ? 'settings' : 'overview')")
                times.append(float(window.evaluate_js(f"staffCheck.open({json.dumps(page['page'])})") or 0.0))
                time.sleep(0.15)   # (what it asks for has come by then, mostly)
                for bad in window.evaluate_js(f"staffCheck.look({json.dumps(page['page'])})") or []:
                    found[bad] = found.get(bad, 0) + 1
            errors = window.evaluate_js("staffCheck.errors()") or []
        finally:
            window.evaluate_js(f"staffCheck.bar('', 0), showPage({json.dumps(back)})")
        if times:
            times.sort()
            say(f"{page['name']} tab: opened {len(times)} times, usually {times[len(times) // 2]:.0f} ms, at most {times[-1]:.0f} ms")
            if times[len(times) // 2] > SLOW_TAB_MS:
                problems.append(f"the tab is slow to open: {times[len(times) // 2]:.0f} ms")
        problems += [bad if n == len(times) else f"{bad} ({n} of {len(times)} times)" for bad, n in found.items()]
        problems += [f"an error in the page: {e}" for e in dict.fromkeys(errors)]
    elif page is None:
        say("No tab with that name" if window is not None else "GD Quiet's window isn't open: its tab isn't looked at")

    for name in methods:
        took, size = [], 0
        for _ in range(rounds * ASKS):
            check()
            began = time.perf_counter()
            try:
                size = len(json.dumps(getattr(api, name)(), default=str))
            except Exception as exc:
                problems.append(f"{name} failed: {type(exc).__name__}: {exc}")
                break
            took.append((time.perf_counter() - began) * 1000)
        if took:
            took.sort()
            say(f"{name}: asked {len(took)} times, usually {took[len(took) // 2]:.1f} ms, at most {took[-1]:.1f} ms, {size:,} characters")
            if took[len(took) // 2] > SLOW_ASK_MS:
                problems.append(f"{name} is slow: {took[len(took) // 2]:.0f} ms")

    grew, more = _memory_mb() - memory, threading.active_count() - threads
    say(f"After it: {grew:+.0f} MB of memory, {more:+d} threads")
    if grew > LEAK_MB:
        problems.append(f"GD Quiet uses {grew:.0f} MB more than before")
    if more > 3:
        problems.append(f"{more} more threads than before")
    logged = _log_since(log_at)
    problems += [f"in the log: {ln}" for ln in logged[-10:]]
    return True, problems
