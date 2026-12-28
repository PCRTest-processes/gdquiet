"""The Staff console's Windows side (app_staff_console.py): a command prompt that remembers its folder
and its variables, shows output as it comes, takes what's typed to a running program, and stops one.

Two kinds, with the same two methods (`run`, `complete`):

  Shell    the owner's, on their own PC: every line goes to Windows' own cmd.exe, so whatever works
           in a Command Prompt works here (pipes, >, &&, %variables%, batch files, any program).
  Guarded  anyone else's: never cmd.exe. Looking only: GD Quiet's own folders, its logs, and a few
           of Windows' tools that change nothing (TOOLS), each with the options it may have."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

KEEP = 1_000_000            # characters of one answer kept (the oldest go first)
LINE = "GDQUIET_LINE"       # the variable a line goes to cmd.exe in (gone by the time it runs)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LEFT_OPEN_S = 0.5           # how long a program that's gone may leave its output open (start /b ...)
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-_])")


class Stopped(BaseException):
    """Ctrl+C."""


def _decode(raw: bytes) -> str:
    """A line as the program wrote it: UTF-8 (what the prompt is set to), or Windows' older code page."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("mbcs" if os.name == "nt" else "latin-1", errors="replace")
    text = _ANSI.sub("", text).rstrip("\r")
    return text.rsplit("\r", 1)[-1].replace("\x0c", "").replace("\x00", "")   # (progress that writes over itself)


class Run:
    """One line typed, running: its output so far, what it's sent, and how it ended."""

    def __init__(self, number: int, line: str) -> None:
        self.number, self.line = number, line
        self.changed = threading.Condition()
        self.text, self.cut = "", 0         # what's kept, and how much was let go before it
        self.tail = ""                      # the line it's still writing
        self.done = self.ok = False
        self.stopping = False
        self.act = ""                       # something for the page to do ("clear", "reload")
        self.waiting: list[str] = []        # typed, for a question GD Quiet asks
        self.proc: subprocess.Popen[bytes] | None = None
        self.held: list[str] | None = None  # what it says goes here, for what's after a |
        self.python: int | None = None      # the thread running `py`, which has no process to stop

    def write(self, text: str) -> None:
        with self.changed:
            if self.held is not None:
                self.held.append(text)
                return
            self.text += text
            if len(self.text) > KEEP:
                over = len(self.text) - KEEP
                self.text, self.cut = self.text[over:], self.cut + over
            self.changed.notify_all()

    def say(self, text: str) -> None:
        if text:
            self.write(text if text.endswith("\n") else text + "\n")

    def finish(self, ok: bool) -> None:
        with self.changed:
            if self.tail:
                self.text, self.tail = self.text + self.tail, ""
            self.ok, self.done = ok, True
            self.changed.notify_all()

    def look(self, at: int, wait_s: float) -> dict[str, Any]:
        """What came after `at`, once there's something (or it's over, or wait_s is)."""
        with self.changed:
            tail = self.tail
            self.changed.wait_for(lambda: self.done or self.cut + len(self.text) > at or self.tail != tail, wait_s)
            return {"run": self.number, "out": self.text[max(0, at - self.cut):], "at": self.cut + len(self.text),
                    "tail": self.tail, "done": self.done, "ok": self.ok}

    def type(self, text: str) -> None:
        """A line typed while it runs: to the program, or the answer to a question."""
        with self.changed:
            proc = self.proc
            if proc is None:
                self.waiting.append(text)
                self.changed.notify_all()
                return
        try:
            assert proc.stdin is not None
            if text.strip().upper() == "^Z":   # (the end of what's typed, as in a Command Prompt)
                proc.stdin.close()
                return
            self.write(text + "\n")
            proc.stdin.write((text + "\r\n").encode("utf-8"))
            proc.stdin.flush()
        except (OSError, ValueError):
            pass   # (it isn't listening any more)

    def ask(self, question: str) -> bool:
        """A y/n question, answered in the box."""
        with self.changed:
            self.waiting.clear()
            self.tail = question + " (y/n) "
            self.changed.notify_all()
            self.changed.wait_for(lambda: self.waiting or self.stopping)
            self.check()
            answer = self.waiting.pop(0).strip()
            self.tail = ""
        self.say(f"{question} (y/n) {answer}")
        return answer.lower() in ("y", "yes")

    def check(self) -> None:
        if self.stopping:
            raise Stopped

    def stop(self) -> None:
        with self.changed:
            self.stopping = True
            proc, python = self.proc, self.python
            self.changed.notify_all()
        if proc is not None:
            _kill(proc)
        elif python is not None:
            import ctypes

            ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(python), ctypes.py_object(Stopped))


def _kill(proc: subprocess.Popen[bytes]) -> None:
    """The program and what it started; nothing else."""
    import psutil

    try:
        parent = psutil.Process(proc.pid)
        family = [*parent.children(recursive=True), parent]
    except psutil.Error:
        return
    for one in family:
        try:
            one.kill()
        except psutil.Error:
            pass


def follow(run: Run, proc: subprocess.Popen[bytes], feed: str | None = None) -> int:
    """Its output into `run` as it comes, until it's over: its exit code."""
    def read() -> None:
        assert proc.stdout is not None
        left = b""
        while True:
            try:
                got = os.read(proc.stdout.fileno(), 65536)
            except (OSError, ValueError):
                got = b""
            if not got or run.done:
                break
            *lines, left = (left + got).split(b"\n")
            with run.changed:
                run.tail = _decode(left)
            if lines:
                run.write("".join(_decode(ln) + "\n" for ln in lines))
            else:
                with run.changed:
                    run.changed.notify_all()
        with run.changed:
            run.tail = ""
        if left:
            run.write(_decode(left))

    def give() -> None:
        assert proc.stdin is not None
        try:
            proc.stdin.write((feed or "").encode("utf-8"))
            proc.stdin.close()
        except (OSError, ValueError):
            pass

    with run.changed:
        run.proc = proc
    if run.stopping:
        _kill(proc)
    reader = threading.Thread(target=read, name="staff-console-output", daemon=True)
    reader.start()
    if feed is not None:
        threading.Thread(target=give, name="staff-console-input", daemon=True).start()
    try:
        code = proc.wait()
        reader.join(LEFT_OPEN_S)
    finally:
        with run.changed:
            run.proc = None
        for pipe in (proc.stdin, None if reader.is_alive() else proc.stdout):
            try:
                if pipe is not None:
                    pipe.close()
            except OSError:
                pass
    run.check()
    return code


# ---- a line, in its parts ----

def split_line(line: str) -> list[tuple[str, str]]:
    """[(text, what's after it)]: "a | b && c" is [("a", "|"), ("b", "&&"), ("c", "")]. What's in
    quotes or after a ^ is text."""
    parts, start, i, quoted = [], 0, 0, False
    while i < len(line):
        c = line[i]
        if c == '"':
            quoted = not quoted
        elif c == "^" and not quoted:
            i += 1
        elif c in "&|" and not quoted and not (c == "&" and i and line[i - 1] in "<>"):   # (not 2>&1)
            op = line[i:i + 2] if line[i:i + 2] in ("&&", "||") else c
            parts.append((line[start:i].strip(), op))
            i += len(op)
            start = i
            continue
        i += 1
    return [*parts, (line[start:].strip(), "")]


def split_redirect(text: str) -> tuple[str, str, bool]:
    """(the command, the file its output goes to or "", added to the end of it): `log > a.txt`."""
    quoted = False
    for i, c in enumerate(text):
        if c == '"':
            quoted = not quoted
        elif c == ">" and not quoted and (i == 0 or text[i - 1] != "^"):
            more = text[i + 1:i + 2] == ">"
            name = text[i + 2 if more else i + 1:].strip()
            closed = re.match(r'"([^"]*)"|(\S+)', name)
            return text[:i].strip(), (closed.group(1) or closed.group(2) or "") if closed else "", more
    return text, "", False


def last_word(text: str) -> tuple[str, str]:
    """(everything before it, the word being typed, without its quotes)."""
    if text.count('"') % 2:
        at = text.rindex('"')
        return text[:at], text[at + 1:]
    found = re.search(r'"[^"]*"$|[^\s"=;,|&<>]*$', text)
    at = found.start() if found else len(text)
    return text[:at], text[at:].strip('"')


def names_for(folder: Path, before: str, word: str, folders_only: bool, allowed: Callable[[Path], bool] | None = None) -> list[str]:
    """What Tab goes through: the line with each file or folder that fits, like cmd does."""
    cut = max(word.rfind("\\"), word.rfind("/")) + 1
    where, start = word[:cut], word[cut:].lower()
    try:
        found = sorted(os.scandir(folder / os.path.expandvars(where) if where else folder), key=lambda e: e.name.lower())
    except (OSError, ValueError):
        return []
    lines = []
    for entry in found:
        try:
            if not entry.name.lower().startswith(start) or (folders_only and not entry.is_dir()):
                continue
        except OSError:
            continue
        if allowed is not None and not allowed(Path(entry.path)):
            continue
        name = where + entry.name
        lines.append(before + (f'"{name}"' if re.search(r"[\s&()^=;,]", name) else name))
    return lines[:200]


# ---- the owner's: Windows' own Command Prompt ----

class Shell:
    guarded = False

    def __init__(self, folder: Path | None = None) -> None:
        self.start = folder or Path(os.environ.get("USERPROFILE") or Path.home())
        self.folder = self.start
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI", "GDQUIET_LAUNCHER", "GDQUIET_OPENING"))}
        self.code = 0

    def prompt(self) -> str:
        return f"{self.folder}>"

    def _opens_a_window(self, line: str) -> bool:
        """A line that only opens a program with a window (notepad a.txt): a prompt doesn't wait for it."""
        if len(split_line(line)) > 1 or re.search(r"[<>()]", line):
            return False
        word = re.match(r'\s*(?:"([^"]+)"|(\S+))', line)
        if not word:
            return False
        name = os.path.expandvars(word.group(1) or word.group(2))
        near = self.folder / name
        found = str(near) if near.is_file() else shutil.which(name, path=f"{self.folder}{os.pathsep}{self._path()}")
        if not found or not found.lower().endswith(".exe"):
            return False
        try:
            with open(found, "rb") as f:
                f.seek(0x3C)
                f.seek(int.from_bytes(f.read(4), "little") + 24 + 68)   # (Subsystem, in the optional header)
                return int.from_bytes(f.read(2), "little") == 2         # (2: a program with windows)
        except OSError:
            return False

    def _path(self) -> str:
        return next((v for k, v in self.env.items() if k.upper() == "PATH"), "")

    def run(self, run: Run, line: str, feed: str | None = None) -> bool:
        """One line, as typed into cmd.exe. The folder and variables it leaves are kept for the next."""
        line = re.sub(r"%errorlevel%", str(self.code), line, flags=re.I)
        if self._opens_a_window(line):
            line = f'start "" {line}'
        if re.search(r"(?:^|[&|(])\s*@?(?:for|if)\b", line, re.I):
            line = f"({line})"   # (what comes after it below would be part of the loop)
        handle, left = tempfile.mkstemp(prefix="gdquiet-console-")
        os.close(handle)
        folder = self.folder if self.folder.is_dir() else self.start
        try:
            # (After it: how it ended, the folder and the variables, for the next line.)
            after = f'&call echo %^errorlevel%>"{left}"&cd>>"{left}"&set>>"{left}"'
            cmd = os.environ.get("ComSpec") or "cmd.exe"
            # (Two of them: cmd.exe keeps the code page it started with, so the first sets UTF-8 for the second.
            # The line goes over in a variable, put in after the first has read its own line: it never reads it.)
            env = self.env | {LINE: f'set "{LINE}="&{line}{after}'}
            proc = subprocess.Popen(f'"{cmd}" /d /v:on /s /c "chcp 65001 >nul&"{cmd}" /d /v:off /s /c "!{LINE}!""', cwd=folder, env=env, bufsize=0,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
            code = follow(run, proc, feed)
            self._keep(Path(left).read_bytes(), code)
        finally:
            try:
                os.unlink(left)
            except OSError:
                pass   # (still open in something it started: Windows clears its temporary files)
        return self.code == 0

    def _keep(self, raw: bytes, code: int) -> None:
        lines = raw.decode("utf-8", errors="replace").splitlines()
        self.code = code
        if len(lines) < 3 or not re.fullmatch(r"-?\d+", lines[0].strip()):
            return   # (it ended with exit, or the line swallowed it: as it was)
        self.code = int(lines[0])
        if Path(lines[1]).is_dir():
            self.folder = Path(lines[1])
        env = dict(ln.split("=", 1) for ln in lines[2:] if "=" in ln[1:])
        self.env = {k: v for k, v in env.items() if k and k.upper() != "PROMPT"} or self.env

    def write_file(self, name: str, text: str, more: bool) -> None:
        if name.lower() == "nul":
            return
        with open(self.folder / os.path.expandvars(name), "a" if more else "w", encoding="utf-8") as f:
            f.write(text if text.endswith("\n") else text + "\n")

    def complete(self, text: str) -> list[str]:
        before, word = last_word(text)
        return names_for(self.folder, before, word, bool(re.match(r"\s*(cd|chdir|pushd|rmdir|rd)\b", text, re.I)))


# ---- everyone else's: looking only ----

# Windows' own tools that only show something, with the options each may have. Run without cmd.exe.
_HOST = r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}"
TOOLS: dict[str, str] = {
    "ipconfig": r"(/all)?",
    "tasklist": r"(/v|/svc|/m)?",
    "systeminfo": r"",
    "hostname": r"",
    "whoami": r"",
    "ping": rf"(-n \d{{1,2}} )?{_HOST}",
    "tracert": rf"(-d )?{_HOST}",
    "nslookup": _HOST,
}
LOOKS = ("cd", "dir", "type", "echo", "ver")               # done here, in GD Quiet's own folders
FILTERS = ("findstr", "find", "sort", "more", "clip")      # after a |
READABLE = (".log", ".txt")                                # (settings, levels and sign-ins are never shown as files)


class Barrier(Exception):
    """Something only the owner can do: why, for the console to say."""


class Guarded:
    guarded = True

    def __init__(self, roots: list[Path], clip: Callable[[str], bool]) -> None:
        self.roots = [r.resolve() for r in roots]
        self.folder = self.roots[0]
        self.clip = clip

    def prompt(self) -> str:
        return f"{self.folder}>"

    def allowed(self, path: Path) -> bool:
        """In one of GD Quiet's folders, wherever a link in it leads."""
        try:
            real = path.resolve()
        except (OSError, ValueError):
            return False
        return any(real == root or root in real.parents for root in self.roots)

    def _at(self, name: str) -> Path:
        path = (self.folder / name.strip().strip('"')).resolve() if name.strip() else self.folder
        if not self.allowed(path):
            raise Barrier("Staff can only look in GD Quiet's own folders: " + ", ".join(map(str, self.roots)))
        return path

    def knows(self, name: str) -> bool:
        return name in TOOLS or name in LOOKS or name in FILTERS

    def run(self, run: Run, name: str, rest: str) -> str:
        """What it shows. Raises Barrier for what's not open to staff."""
        if name in FILTERS:
            raise Barrier(f"{name} goes after a |, like: log 500 | findstr error")
        if name in LOOKS:
            return getattr(self, f"_{name}")(rest)
        if not re.fullmatch(TOOLS[name], rest):
            raise Barrier(f"Staff can't give {name} those options.")
        system = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / f"{name}.exe"
        proc = subprocess.Popen([str(system), *rest.split()], bufsize=0, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        if follow(run, proc, ""):
            raise Barrier("")   # (it said why itself)
        return ""

    def _cd(self, rest: str) -> str:
        path = self._at(re.sub(r"(?i)^/d\s+", "", rest))
        if not path.is_dir():
            raise Barrier("The system cannot find the path specified.")
        self.folder = path
        return "" if rest else str(path)

    def _dir(self, rest: str) -> str:
        path = self._at(rest)
        if not path.is_dir():
            raise Barrier("File Not Found")
        lines = []
        for entry in sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
            try:
                st = entry.stat()
                when = time.strftime("%Y-%m-%d  %H:%M", time.localtime(st.st_mtime))
                lines.append(f"{when}  {'<DIR>'.ljust(14) if entry.is_dir() else format(st.st_size, ',').rjust(14)} {entry.name}")
            except OSError:
                continue
        return f" Directory of {path}\n\n" + ("\n".join(lines) or "(empty)")

    def _type(self, rest: str) -> str:
        path = self._at(rest)
        if not rest or not path.is_file():
            raise Barrier("The system cannot find the file specified.")
        if path.suffix.lower() not in READABLE:
            raise Barrier("Staff can only read logs and text files. For settings, use cfg.")
        return path.read_text(encoding="utf-8", errors="replace")[-KEEP:]

    @staticmethod
    def _echo(rest: str) -> str:
        return rest

    @staticmethod
    def _ver(_rest: str) -> str:
        import platform

        return f"Microsoft Windows [Version {platform.version()}]"

    def filter(self, name: str, rest: str, text: str) -> str:
        """What comes after a |: the lines with some text, in order, or onto the clipboard."""
        lines = text.splitlines()
        if name == "clip":
            self.clip(text)
            return ""
        if name == "sort":
            return "\n".join(sorted(lines, key=str.lower, reverse=rest.lower() == "/r"))
        if name == "more":
            return text
        flags = {f.lower() for f in re.findall(r"(?:^|\s)/([a-zA-Z])(?=\s|$)", rest)}
        words = re.sub(r"(?:^|\s)/[a-zA-Z](?=\s|$)", " ", rest).strip()
        wanted = [words.strip('"')] if words.startswith('"') or name == "find" else words.split()
        fold = (lambda s: s.lower()) if "i" in flags else (lambda s: s)
        hit = [ln for ln in lines if any(fold(w) in fold(ln) for w in wanted if w) != ("v" in flags)]
        return str(len(hit)) if name == "find" and "c" in flags else "\n".join(hit)

    def complete(self, text: str) -> list[str]:
        before, word = last_word(text)
        return names_for(self.folder, before, word, bool(re.match(r"\s*(cd|chdir)\b", text, re.I)), self.allowed)
