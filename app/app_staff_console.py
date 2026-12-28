"""Staff > Staff console: a command prompt inside the running app. (Settings > Console, the one every
player can turn on, is app_console.py: it shares nothing with this but its look.)

For the Developer role in the GD Quiet Discord and the developer's own account (the Staff tab's
check, app_staff._staff_access "developer"); everything it shows or does is on this PC.

What's typed is GD Quiet's own command (staff_commands.py), or Windows' (staff_shell.py), and the two
go together: `log 500 | findstr ERROR > errors.txt`. Who's typing decides how far it goes:

  the owner        the helper's admin key file is on this PC (%USERPROFILE%\\.gdquiet-admin-key), so it
                   only ever is the developer's own: no limits. Python, JavaScript, any of the page's
                   methods, and anything a Command Prompt runs.
  everyone else    GD Quiet's commands, without the ones that run anything (py, js, api, restart); it
                   asks before the ones that change something; and from Windows only looking: GD
                   Quiet's own folders, logs, and a few tools (staff_shell.Guarded). Never cmd.exe.

Settings that hold secrets are shown as "(hidden)", but for the owner asking for one by its name.
Nothing here is ever sent anywhere.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shlex
import threading
import time
import traceback
from pathlib import Path
from typing import Any

import addons
import beta_overlay
import staff_checks
import staff_shell
from app_helpers import AppPart
from config import app_data_dir
from diagnostics import log
from staff_commands import COMMANDS, GROUPS, Command, command, find_command
from staff_shell import Barrier, Run, Stopped, split_line, split_redirect

FIRST_WAIT_S = 0.35    # a line that's over by then is answered at once; a longer one as it goes
MORE_WAIT_S = 0.5      # how long the page's next question waits for something new


@command("Console", ("help", "help <command>"), "this list, or what one command does (Windows' own too)",
         when=lambda rest: not rest or rest.lower() in COMMANDS)
def _help(_app: Any, rest: str) -> str:
    picked = [COMMANDS[rest.lower()]] if rest else [c for g in GROUPS for c in COMMANDS.values() if c.group == g]
    width = max(len(f) for c in picked for f in c.forms)
    return "\n".join(f"{f.ljust(width)}  {c.what}" for c in picked for f in c.forms)


@command("Console", ("timeit <command>",), "run a command and say how long it took", raw=True)
def _timeit(app: Any, rest: str) -> str:
    started = time.perf_counter()
    app._console_ok = app._console_line(app._console_now, rest) if rest else True
    return f"({(time.perf_counter() - started) * 1000:.1f} ms)"


@command("Debugging", ("test", "test <feature or tab> [rounds]"),
         "a long look at one thing: its tab, what it asks the app for, and (the owner's PC) its own tests, 3 rounds or as many as you say",
         when=lambda _rest: True)
def _test(app: Any, rest: str) -> str:
    import web_api

    run, shell = app._console_now, app._console_session()
    repo = staff_checks.find_repo(shell.folder) if isinstance(shell, staff_shell.Shell) else None
    script = f'python "{repo / "scripts" / "test_feature.py"}"' if repo else ""
    what, _, last = rest.strip('"').rpartition(" ")
    rounds = int(last) if what and last.isdigit() else 3
    what = what if what and last.isdigit() else rest.strip('"')
    if not what:
        tabs = app.window.evaluate_js(staff_checks.PAGE_JS) and app.window.evaluate_js("staffCheck.tabs()") if getattr(app, "window", None) else []
        run.say("test <one of these> [rounds]\n\nTabs: " + ", ".join(tabs or []))
        if script:
            shell.run(run, script)
        return ""
    if not re.fullmatch(r"[\w &+-]{1,40}", what) or not 1 <= rounds <= 100:
        raise Barrier("test <feature or tab> [rounds], like: test heart 5")
    if app._in_level_now():
        raise Barrier("Not while you're in a level: it opens tabs.")
    known, problems = staff_checks.look_at(app, web_api.WebApi(app), what, rounds, run.say, run.check, run.number)
    if known:
        run.say("In the app: " + ("nothing wrong" if not problems else f"{len(problems)} to look at\n  - " + "\n  - ".join(problems)))
    if script:
        run.write("\n")
        passed = shell.run(run, f'{script} "{what}" --rounds {rounds}')
        if not passed:
            raise Barrier("Its tests: something failed (above)." if shell.code != 2 or not known else "")
    elif not known:
        raise Barrier(f"Nothing called {what}. Type test to see what there is.")
    elif isinstance(shell, staff_shell.Shell):
        run.say("Its own tests weren't run: GD Quiet's code isn't on this PC where it's looked for (cd to it, or set GDQUIET_REPO).")
    if problems:
        raise Barrier("")
    return ""


@command("Console", ("clear",), "empty this console (cls and Ctrl+L too)")
def _clear(app: Any, _rest: str) -> str:
    app._console_now.act = "clear"
    return ""


@command("Console", ("exit",), "start over: an empty console, back in the first folder", when=lambda _rest: True)
def _exit(app: Any, _rest: str) -> str:
    app._console_shell = None
    app._console_scope = None
    app._console_now.act = "clear"
    return ""


def _first(text: str) -> tuple[str, str]:
    name, *rest = text.strip().split(None, 1) or [""]
    return name, rest[0].strip() if rest else ""


def _text(value: Any) -> str:
    return json.dumps(value, indent=1, default=str, ensure_ascii=False)


class StaffConsoleMixin(AppPart):
    _console_scope: dict[str, Any] | None = None       # what `py` keeps between commands
    _console_shell: staff_shell.Shell | staff_shell.Guarded | None = None
    _console_now: Run | None = None                    # the line running, or the last one
    _console_ok = True
    _console_lock = threading.Lock()

    # ---- what the page asks ----

    def get_staff_console(self) -> dict[str, Any]:
        """What the page lists beside the console ({"on": False} for anyone it isn't for)."""
        if not self._staff_access()["developer"]:
            return {"on": False}
        owner = self._console_full_access()
        groups = [{"group": g, "forms": [[f, c.what] for c in COMMANDS.values() if c.group == g and (owner or not c.full) for f in c.forms]}
                  for g in GROUPS]
        windows = [["dir", "what's in this folder"], ["cd <folder>", "go to another folder"], ["type <file>", "show a file"]]
        if owner:
            windows += [["<anything>", "whatever a Command Prompt runs: programs, | > && and %variables%"]]
        else:
            windows += [[name, "Windows' own"] for name in staff_shell.TOOLS]
        now = self._console_now
        return {"on": True, "owner": owner, "prompt": self._console_session().prompt(),
                "running": {"run": now.number, "line": now.line} if now and not now.done else None,
                "methods": self._console_methods() if owner else [],
                "commands": [g for g in [*groups[:-1], {"group": "Windows", "forms": windows}, groups[-1]] if g["forms"]]}

    def staff_console(self, line: Any) -> dict[str, Any]:
        """A line typed: {"ok", "out", "prompt"}; or, while it's still going, "run" to ask
        staff_console_more about."""
        if not self._staff_access()["developer"]:
            return {"ok": False, "out": "The Staff console is for the Developer role in the GD Quiet Discord."}
        text = str(line or "").strip()
        if not text:
            return {"ok": True, "out": "", "prompt": self._console_session().prompt()}
        with self._console_lock:
            now = self._console_now
            if now is not None and not now.done:
                return {"ok": False, "out": f"Still running: {now.line}. Ctrl+C stops it."}
            run = self._console_now = Run((now.number if now else 0) + 1, text)
        threading.Thread(target=self._console_work, args=(run,), name="staff-console", daemon=True).start()
        with run.changed:
            run.changed.wait_for(lambda: run.done, FIRST_WAIT_S)
        return self._console_answer(run, 0, 0)

    def staff_console_more(self, number: Any = 0, at: Any = 0) -> dict[str, Any]:
        """What the running line said since `at`."""
        run = self._console_mine(number)
        return self._console_answer(run, int(at or 0), MORE_WAIT_S) if run else {"ok": False, "out": "", "done": True}

    def staff_console_type(self, number: Any = 0, text: Any = "") -> bool:
        """A line for the program that's running (or y/n for a question)."""
        run = self._console_mine(number)
        if run is None or run.done:
            return False
        run.type(str(text or ""))
        return True

    def staff_console_stop(self, number: Any = 0) -> bool:
        """Ctrl+C."""
        run = self._console_mine(number)
        if run is None or run.done:
            return False
        run.stop()
        return True

    def staff_console_complete(self, text: Any = "") -> list[str]:
        """What Tab goes through: the files and folders that fit."""
        return self._console_session().complete(str(text or "")) if self._staff_access()["developer"] else []

    def _console_mine(self, number: Any) -> Run | None:
        run = self._console_now
        return run if run and run.number == number and self._staff_access()["developer"] else None

    def _console_answer(self, run: Run, at: int, wait_s: float) -> dict[str, Any]:
        got = run.look(at, wait_s)
        if got["done"]:
            got |= {"prompt": self._console_session().prompt(), "do": run.act}
        return got

    def _console_close(self) -> None:
        """GD Quiet closes: nothing it started for the console stays behind."""
        run = self._console_now
        if run is not None and not run.done and run.proc is not None:
            run.stop()

    # ---- a line ----

    @staticmethod
    def _console_methods() -> list[str]:
        """The page's methods: for the owner, each is a command too."""
        import web_api

        return sorted(n for n, fn in vars(web_api.WebApi).items()
                      if callable(fn) and not n.startswith(("_", "staff_console", "console_run")))

    def _console_session(self) -> staff_shell.Shell | staff_shell.Guarded:
        """Its folder and variables; another one when who's typing isn't the same any more."""
        owner = self._console_full_access()
        shell = self._console_shell
        if shell is None or shell.guarded is owner:
            local = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "GDQuiet"
            shell = staff_shell.Shell() if owner else staff_shell.Guarded([app_data_dir(), local], self.copy_text)
            self._console_shell = shell
        return shell

    def _console_work(self, run: Run) -> None:
        ok = False
        try:
            name, rest = _first(run.line)
            own = find_command(name, rest)
            lines = [run.line] if (own and own.raw) or name == ">>>" else [ln for ln in run.line.splitlines() if ln.strip()]
            for line in lines:
                run.check()
                ok = self._console_line(run, line)
        except Stopped:
            run.say("^C")
            ok = False
        except Exception:
            run.say("That failed:\n" + traceback.format_exc(limit=6))
            ok = False
        finally:
            run.finish(ok)

    def _console_line(self, run: Run, line: str) -> bool:
        """One line: its parts between & && and ||, as cmd.exe goes through them."""
        name, rest = _first(line)
        if name == ">>>":
            name = "py"
        own = find_command(name, rest)
        try:
            if own is not None and own.raw:
                run.say(self._console_own(run, own, rest))
                return self._console_ok if own.name == "timeit" else True
            pipes: list[tuple[list[str], str]] = [([], "")]
            for text, op in split_line(line):
                pipes[-1][0].append(text)
                if op != "|":
                    pipes[-1] = (pipes[-1][0], op)
                    if op:
                        pipes.append(([], ""))
            shell = self._console_session()
            if isinstance(shell, staff_shell.Shell) and (
                    not any(self._console_find(*_first(split_redirect(p[0])[0])) for p, _op in pipes)
                    or (own is None and "(" in line and not self._console_find(name, rest))):
                return shell.run(run, line)   # (all Windows': cmd.exe reads it itself)
            ok, before = True, "&"
            for texts, op in pipes:
                if before == "&" or ok is (before == "&&"):
                    if any(texts):
                        run.check()
                        ok = self._console_pipe(run, shell, texts)
                before = op
            return ok
        except Barrier as exc:
            run.say(str(exc))
            return False

    def _console_find(self, name: str, rest: str) -> Command | None:
        own = find_command(name, rest)
        if own is None and self._console_full_access() and name in self._console_methods():
            return Command(name, "Full access", (name,), "", lambda app, more: COMMANDS["api"].run(app, f"{name} {more}"), full=True)
        return own

    def _console_own(self, run: Run, own: Command, rest: str) -> str:
        if not self._console_full_access():
            if own.full:
                raise Barrier(f"{own.name} is for the owner: it needs the helper's admin key file on this PC, so it only works "
                              "on the developer's own PC.")
            question = own.asks(rest) if own.asks else None
            if question and not run.ask(str(question)):
                return "Left as it was."
        if own.full:
            log().info("Console: %s (%d characters)", own.name, len(rest))
        run.python = threading.get_ident() if own.name == "py" else None
        try:
            return own.run(self, rest)
        finally:
            run.python = None

    def _console_pipe(self, run: Run, shell: staff_shell.Shell | staff_shell.Guarded, texts: list[str]) -> bool:
        """One command and what comes after its |s."""
        text, to, more = split_redirect(texts[0])
        name, rest = _first(text)
        own = self._console_find(name, rest)
        if isinstance(shell, staff_shell.Shell):
            if own is None:
                return shell.run(run, " | ".join(texts))
            out = self._console_own(run, own, rest)
            shell.code = 0
            if to:
                shell.write_file(to, out, more)
                out = ""
            if len(texts) > 1:
                return shell.run(run, " | ".join(texts[1:]), feed=out + "\n")
            run.say(out)
            return True
        if any(split_redirect(t)[1] for t in texts):
            raise Barrier("Staff can't write to files. | clip puts it on the clipboard.")
        if own is not None:
            out = self._console_own(run, own, rest)
        elif shell.knows(name.lower()):
            run.held = [] if len(texts) > 1 else None
            try:
                out = shell.run(run, name.lower(), rest)
            finally:
                held, run.held = run.held, None
            out = "".join(held or []) + out
        elif name.lower() == "help":
            raise Barrier(f"{rest} isn't one of GD Quiet's commands. Type help for the list.")
        else:
            raise Barrier(f"Unknown command: {name}. Type help for the list. (Windows' other commands are for the owner only.)")
        for then in texts[1:]:
            name, rest = _first(then)
            if name.lower() not in staff_shell.FILTERS:
                raise Barrier(f"After a |, staff can use: {', '.join(staff_shell.FILTERS)}.")
            out = shell.filter(name.lower(), rest, out)
        run.say(out)
        return True

    # ---- what the commands share ----

    @staticmethod
    def _console_full_access() -> bool:
        import app_owner

        return bool(app_owner.read_admin_key())

    @staticmethod
    def _console_args(rest: str) -> tuple[str, list[Any]]:
        """"method [json args]": the method and its arguments (a JSON list, or one JSON value)."""
        method, _, raw = rest.partition(" ")
        raw = raw.strip()
        if not raw:
            return method, []
        try:
            value = json.loads(raw)
        except ValueError:
            value = raw
        return method, value if isinstance(value, list) else [value]

    def _console_cfg(self, rest: str) -> str:
        import app_dev

        secret = set(getattr(app_dev, "_SECRET_KEYS", ()))
        with self.cfg_lock:
            cfg = dict(self.cfg)
        owner = self._console_full_access()
        show = lambda k: "(hidden)" if k in secret or k.endswith("_enc") else cfg.get(k)   # noqa: E731
        if "=" in rest:
            key, _, raw = rest.partition("=")
            key = key.strip()
            try:
                value = json.loads(raw.strip())
            except ValueError:
                value = raw.strip()
            if key not in cfg:
                return f"No setting called {key}."
            if not owner and (key in secret or key.endswith("_enc")):
                raise Barrier(f"{key} is for the owner only.")
            self.set_setting(key, value)   # (checked like the page's: a wrong value is turned down)
            with self.cfg_lock:
                now = self.cfg.get(key)
            return f"{key} = {'(hidden)' if key in secret or key.endswith('_enc') else _text(now)}"
        if rest:
            keys = [k for k in cfg if rest.lower() in k.lower()]
            if rest in cfg:
                return _text(cfg[rest] if owner else show(rest))
            return _text({k: show(k) for k in sorted(keys)}) if keys else f"No setting has {rest!r} in its name."
        return _text({k: show(k) for k in sorted(cfg)})

    def _console_log(self, rest: str) -> str:
        try:
            parts = shlex.split(rest)
        except ValueError:
            parts = rest.split()
        count = 40
        if parts and parts[0].isdigit():
            count = max(1, min(2000, int(parts.pop(0))))
        needle = " ".join(parts).lower()
        try:
            lines = (app_data_dir() / "gdquiet.log").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return "No log file (it's off while testing, or GD Quiet couldn't write it)."
        if needle:
            lines = [ln for ln in lines if needle in ln.lower()]
        return "\n".join(lines[-count:]) or "Nothing."

    def _console_py(self, code: str) -> str:
        """Full access: `code` run inside GD Quiet. Only on the developer's own PC (the admin
        key file there), as the console's docstring says."""
        if not code:
            return "Type Python after py, like: py app.current_want_mute"
        if self._console_scope is None:
            import config

            self._console_scope = {"app": self, "config": config, "beta_overlay": beta_overlay, "addons": addons,
                                   "log": log, "time": time, "json": json, "__name__": "gdquiet_console"}
        scope = self._console_scope
        with self.cfg_lock:
            scope["cfg"] = self.cfg
        out = io.StringIO()
        result = None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                try:   # an expression shows its value; statements just run
                    compiled, is_expr = compile(code, "<console>", "eval"), True
                except SyntaxError:
                    compiled, is_expr = compile(code, "<console>", "exec"), False
                if is_expr:
                    result = eval(compiled, scope)   # noqa: S307 (the developer's own console, on their own PC)
                else:
                    exec(compiled, scope)   # noqa: S102
            except Exception:
                traceback.print_exc(limit=8)
        if result is not None:
            scope["_"] = result
            print(repr(result), file=out)
        return out.getvalue().rstrip("\n") or "(done)"
