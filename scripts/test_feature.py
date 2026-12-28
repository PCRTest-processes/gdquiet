"""One feature's own tests, harder than before a release: each one several times, in another order every
time, so what only fails sometimes shows too. (Before a release every test runs once: that's for
everything, this is for one thing you're working on.)

    python scripts/test_feature.py                    what there is to test
    python scripts/test_feature.py heart              every test about the heart rate, 3 times each
    python scripts/test_feature.py levels --rounds 10
    python scripts/test_feature.py replay --seed 1234  the same order again, to look at a failure
    python scripts/test_feature.py tracker --files     only say which files it would run

A feature is a word: a tab, an add-on, or a part of the app ("rules", "tracker", "updates", "bot").
Nothing lists which tests go with it: it's every test file with that word in its name; and from the
ones that use one of the app's modules with it, or name that add-on, the tests that speak of it. The
Staff console's `test` runs this too, after its own look at the running app (app/staff_checks.py;
staffconsole.md)."""

from __future__ import annotations

import argparse
import ast
import concurrent.futures
import json
import os
import random
import re
import subprocess
import sys
import time
import unittest
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
# Words for a feature that its files don't have in their names.
ALSO = {
    "muting": ["mute"], "ocr": ["screen_reading", "font_reader", "percent_colours"], "reading": ["screen_reading", "font_reader", "percent_colours", "memory_reader"],
    "capture": ["screen_reading", "font_reader"], "memory": ["memory_reader"], "apps": ["audio"], "deafen": ["discord_app"], "recording": ["obs_clips"], "watcher": ["background"],
    "tabs": ["nav_subtabs", "page_smoke", "ui_look"], "update": ["updates", "update_packs", "launcher"], "installer": ["build", "launcher"],
    "startpos": ["start_positions"], "report": ["bug_report"], "server": ["cloudflare", "worker_"], "bot": ["worker_"], "discord": ["discord", "worker_link", "worker_bot"],
    "account": ["auth", "level_sync"], "staff": ["owner", "staff"], "saves": ["savebackup", "save_file"], "goals": ["practice_goals"], "coins": ["difficulty_icons"], "messages": ["popup", "friends"], "nerves": ["nerves", "heart"],
}


def words_for(what: str) -> list[str]:
    word = re.sub(r"[^a-z0-9]+", "_", what.lower()).strip("_")
    one = word[:-1] if word.endswith("s") and len(word) > 4 else word
    return list(dict.fromkeys(w for w in [one, *ALSO.get(word, []), *ALSO.get(one, [])] if w))


def files_for(what: str) -> dict[Path, list[str]]:
    """The test files, each with the tests to run in it ([]: all of them)."""
    words = words_for(what)
    if not words:
        return {}
    named: dict[Path, list[str]] = {}
    using: dict[Path, list[str]] = {}
    modules = "|".join(rf"\w*{re.escape(w)}\w*" for w in words)
    addon = (ROOT / "addons" / words[0]).is_dir() or (ROOT / "addons" / f"{words[0]}s").is_dir()
    for path in [*sorted(TESTS.glob("test_*.py")), *sorted(TESTS.glob("worker_*.mjs"))]:
        stem = path.stem.removeprefix("test_")
        if any(w in stem for w in words):
            named[path] = []
            continue
        if path.suffix != ".py":
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(rf"^\s*(?:import|from) (?:{modules})\b", text, re.M) or (addon and re.search(rf"""["'/]{re.escape(words[0])}s?["'/]""", text)):
            if only := about(text, words):
                using[path] = only
    return named | using


def about(text: str, words: list[str]) -> list[str]:
    """The tests in a file (Class.test) with one of the words in them, or in their class's name or set-up."""
    lines, found = text.lower().splitlines(), []
    has = lambda node: any(w in "\n".join(lines[node.lineno - 1:node.end_lineno]) for w in words)   # noqa: E731
    for cls in (n for n in ast.parse(text).body if isinstance(n, ast.ClassDef)):
        methods = [n for n in cls.body if isinstance(n, ast.FunctionDef)]
        whole = any(w in cls.name.lower() for w in words) or any(has(m) for m in methods if m.name in ("setUp", "setUpClass"))
        found += [f"{cls.name}.{m.name}" for m in methods if m.name.startswith("test") and (whole or has(m))]
    return found


def features() -> list[str]:
    names = {p.stem.removeprefix("test_").split("_")[0] for p in TESTS.glob("test_*.py")} | {p.stem.removeprefix("worker_").split("_")[0] for p in TESTS.glob("worker_*.mjs")}
    names |= {p.parent.name for p in (ROOT / "addons").glob("*/addon.json")} | set(ALSO)
    stems = [p.stem for p in TESTS.glob("*_*.*")]
    return sorted(n for n in names if any(w in s for w in words_for(n) for s in stems) or (ROOT / "addons" / n).is_dir())


# ---- one file, once, in a process of its own ----

def run_one(name: str, seed: int, only: str) -> int:
    """Its tests in an order made from `seed` (a class's stay together: they share its set-up)."""
    os.chdir(ROOT)
    found = unittest.defaultTestLoader.discover("tests", pattern=name)
    wanted = set(filter(None, only.split(",")))
    classes: dict[type, list[unittest.TestCase]] = defaultdict(list)

    def flat(suite: unittest.TestSuite) -> None:
        for t in suite:
            if isinstance(t, unittest.TestSuite):
                flat(t)
            elif not wanted or t.id().split(".", 1)[-1] in wanted:
                classes[type(t)].append(t)

    flat(found)
    order = list(classes.values())
    rng = random.Random(seed)
    rng.shuffle(order)
    said: dict[str, dict] = {}

    class Result(unittest.TextTestResult):
        def startTest(self, test: unittest.TestCase) -> None:
            super().startTest(test)
            self.began = time.perf_counter()

        def stopTest(self, test: unittest.TestCase) -> None:
            super().stopTest(test)
            said.setdefault(test.id(), {"bad": ""})["s"] = round(time.perf_counter() - self.began, 3)

    suite = unittest.TestSuite()
    for tests in order:
        rng.shuffle(tests)
        suite.addTests(tests)
    result = unittest.TextTestRunner(stream=open(os.devnull, "w", encoding="utf-8"), resultclass=Result, warnings="ignore").run(suite)
    for test, trace in [*result.failures, *result.errors]:
        said.setdefault(re.sub(r" \(.*?<.*$", "", test.id()), {"s": 0.0})["bad"] = trace[-2500:]
    for test, why in result.skipped:
        said.setdefault(test.id(), {"s": 0.0, "bad": ""})["skipped"] = why
    print("\nRESULT " + json.dumps(said))
    return 0


def ask(path: Path, only: list[str], seed: int) -> dict[str, dict]:
    env = os.environ | {"PYTHONHASHSEED": str(seed % 4294967295), "PYTHONIOENCODING": "utf-8"}
    low = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    cmd = ["node", "--no-warnings", str(path)] if path.suffix == ".mjs" else [sys.executable, str(Path(__file__).resolve()), "--one", path.name, "--seed", str(seed), "--only", ",".join(only)]
    started = time.perf_counter()
    try:
        out = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, creationflags=low)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {path.stem: {"s": round(time.perf_counter() - started, 3), "bad": str(exc)}}
    took = round(time.perf_counter() - started, 3)
    if path.suffix == ".mjs":
        return {path.stem: {"s": took, "bad": "" if out.returncode == 0 and out.stdout.strip().endswith("ok") else (out.stderr or out.stdout)[-2500:]}}
    line = next((ln for ln in reversed(out.stdout.splitlines()) if ln.startswith("RESULT ")), "")
    return json.loads(line[7:]) if line else {path.stem: {"s": took, "bad": "It ended before its tests did:\n" + (out.stderr or out.stdout)[-2500:]}}


def shown(path: Path, only: list[str]) -> str:
    return path.stem + (f" ({len(only)} of its tests)" if only else "")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", nargs="*")
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--seed", type=int)
    p.add_argument("--jobs", "-j", type=int, default=3)
    p.add_argument("--files", action="store_true")
    p.add_argument("--one", help=argparse.SUPPRESS)
    p.add_argument("--only", default="", help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.one:
        return run_one(a.one, a.seed or 0, a.only)
    what = " ".join(a.what)
    if not what:
        print("python scripts/test_feature.py <one of these, or any other word> [--rounds N]\n\n" + ", ".join(features()))
        return 0
    files = files_for(what)
    if not files:
        print(f"No tests about {what!r}. There are some about:\n" + ", ".join(features()))
        return 2
    if a.files:
        print("\n".join(shown(f, only) for f, only in files.items()))
        return 0
    first = a.seed if a.seed is not None else random.randrange(1, 1_000_000)
    rounds = max(1, min(100, a.rounds))
    often = "once each" if rounds == 1 else f"{rounds} times each"
    print(f"{what}: {len(files)} test file{'s' if len(files) > 1 else ''}, {often}, seed {first}\n  " + "\n  ".join(shown(f, only) for f, only in files.items()))
    times: dict[str, list[float]] = defaultdict(list)
    bad: dict[str, list[tuple[int, str]]] = defaultdict(list)
    skipped: set[str] = set()
    started = time.time()
    with concurrent.futures.ThreadPoolExecutor(max(1, min(8, a.jobs))) as pool:
        for n in range(rounds):
            seed, wrong = first + n, 0
            for said in pool.map(lambda f: ask(f, files[f], seed), files):   # noqa: B023 (used before the next round)
                for test, got in said.items():
                    times[test].append(got["s"])
                    if got.get("skipped"):
                        skipped.add(test)
                    if got["bad"]:
                        bad[test].append((seed, got["bad"]))
                        wrong += 1
            print(f"round {n + 1} of {rounds} (seed {seed}): {'all right' if not wrong else f'{wrong} failed'}, {time.time() - started:.0f} s")
    for test, fails in bad.items():
        when = "every time" if len(fails) == len(times[test]) else f"SOMETIMES: {len(fails)} of {len(times[test])} times"
        print(f"\n--- {test} failed {when} (again: --seed {fails[0][0]} --rounds 1)\n{fails[0][1].rstrip()}")
    slow = sorted(times, key=lambda t: -max(times[t]))[:5]
    print("\nslowest:\n" + "\n".join(f"  {max(times[t]):5.1f} s  {t.split('.', 1)[-1]}" for t in slow))
    # (Much slower one time than another: something it waits for, or a leak.)
    uneven = [t for t, s in times.items() if len(s) > 1 and max(s) > 1 and max(s) > 4 * max(min(s), 0.05)]
    if uneven:
        print("uneven:\n" + "\n".join(f"  {min(times[t]):.1f} to {max(times[t]):.1f} s  {t.split('.', 1)[-1]}" for t in uneven[:5]))
    print(f"\n{len(times)} tests{f' ({len(skipped)} skipped)' if skipped else ''}, {often}, in {time.time() - started:.0f} s: "
          + ("OK" if not bad else f"{len(bad)} FAILED"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
