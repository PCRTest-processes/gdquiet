"""The English text GD Quiet's page shows, for translating (Settings > Language).

    python scripts/i18n_strings.py            how much of each language is translated
    python scripts/i18n_strings.py missing es  the English still missing from Spanish, as JSON

Three sources:
- app/ui/index.html: found with the same rules as app-i18n.js (text, text with inline
  parts as "<0>...</0>", and the placeholder / title / aria-label attributes);
- the page scripts (app*.js): string literals and template literals (as "{0}" patterns);
- the app's own messages (app/*.py): strings that reach the page (not log lines).

The tables are languages/<code>.json: {English: translation}. They don't come with GD Quiet:
the page downloads the one picked in Settings > Language (app/languages.py).

A translation that's longer than the button or label it's on gets a second, shorter entry:
"<the same English>|short" (Settings > Language > Long texts picks which ones show). A tab's or
a button's short name also goes in the other texts that call it by its name.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "app" / "ui"
TABLES = ROOT / "languages"
LANGS = ("es", "pt")

INLINE = {"b", "strong", "i", "em", "code", "kbd", "a", "span", "small", "button", "br", "u", "sup"}
SKIP = {"script", "style", "textarea", "pre", "svg"}
ATTRS = ("placeholder", "title", "aria-label")
VOID = {"br", "img", "input", "meta", "link", "hr", "source", "wbr", "area", "base", "col", "embed", "param", "track"}


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def has_letter(s: str) -> bool:
    return bool(re.search(r"[A-Za-z]", s))


class Node:
    def __init__(self, tag: str, attrs: dict[str, str] | None = None) -> None:
        self.tag = tag
        self.attrs = attrs or {}
        self.children: list[Node | str] = []


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {k: (v or "") for k, v in attrs})
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Node(tag, {k: (v or "") for k, v in attrs}))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def _text_of(node: Node) -> str:
    return "".join(c if isinstance(c, str) else _text_of(c) for c in node.children)


def rich_key(node: Node) -> str | None:
    has_text = has_el = False
    n = 0
    key = ""
    for c in node.children:
        if isinstance(c, str):
            if c.strip():
                has_text = True
            key += c
            continue
        if c.tag not in INLINE:
            return None
        if c.tag == "button" and "link-btn" not in c.attrs.get("class", "").split():
            return None
        if any(not isinstance(g, str) for g in c.children):
            return None
        has_el = True
        key += f"<{n}/>" if c.tag == "br" else f"<{n}>{_text_of(c)}</{n}>"
        n += 1
    return norm(key) if has_text and has_el else None


def html_strings(path: Path = UI / "index.html") -> dict[str, set[str]]:
    tree = _Tree()
    tree.feed(path.read_text(encoding="utf-8"))
    body = next((n for n in _walk_nodes(tree.root) if n.tag == "body"), tree.root)
    out: dict[str, set[str]] = {"text": set(), "rich": set(), "attr": set()}

    def walk(node: Node) -> None:
        if "data-no-i18n" in node.attrs or (node.tag in SKIP and node.tag != "textarea"):
            return
        for a in ATTRS:
            v = norm(node.attrs.get(a, ""))
            if v and has_letter(v):
                out["attr"].add(v)
        if node.tag == "textarea":   # (its hint, never what's in it)
            return
        key = rich_key(node)
        if key:
            out["rich"].add(key)
            return
        for c in node.children:
            if isinstance(c, str):
                k = norm(c)
                if k and has_letter(k):
                    out["text"].add(k)
            else:
                walk(c)

    walk(body)
    return out


def _walk_nodes(node: Node):
    yield node
    for c in node.children:
        if isinstance(c, Node):
            yield from _walk_nodes(c)


# ---- the page scripts ----

_JS_STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.|\$\{(?:[^{}]|\{[^{}]*\})*\})*)`')


def _template_key(body: str) -> str:
    """`Attempt ${i + 1} · ${when}` -> "Attempt {0} · {1}"."""
    n = 0
    out = ""
    i = 0
    while i < len(body):
        if body.startswith("${", i):
            depth = 0
            j = i + 1
            while j < len(body):
                if body[j] == "{":
                    depth += 1
                elif body[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            out += "{" + str(n) + "}"
            n += 1
            i = j + 1
        else:
            out += body[i]
            i += 1
    return out


def _looks_like_ui(s: str) -> bool:
    if not has_letter(s) or len(s) > 400:
        return False
    if re.fullmatch(r"[a-z0-9_.:#/-]+", s):        # ids, classes, keys, paths
        return False
    if re.search(r"^(https?:|data:|#|\.|/)|[<>]=?|=>|\bfunction\b|^[a-z]+-[a-z-]+$", s):
        return False
    if re.fullmatch(r"[A-Z0-9_]+", s) and len(s) > 1 and "_" in s:
        return False
    return bool(re.match(r"[A-Z0-9✓{(\"'·%-]", s) or " " in s)


def js_strings() -> set[str]:
    out: set[str] = set()
    for path in sorted(UI.glob("app*.js")):
        if path.name.startswith("app-lang-"):
            continue
        text = path.read_text(encoding="utf-8")
        # Comments out (a // inside a string is rare in these files and only loses that string).
        text = re.sub(r"/\*[\s\S]*?\*/", "", text)
        text = "\n".join(re.sub(r"(^|[^:\"'`])//.*$", r"\1", line) for line in text.splitlines())
        for m in _JS_STRING.finditer(text):
            raw = m.group(1) if m.group(1) is not None else _template_key(m.group(2))
            s = norm(raw.replace('\\"', '"').replace("\\'", "'").replace("\\n", " "))
            if s and _looks_like_ui(s) and not re.fullmatch(r"\{\d+\}", s):
                out.add(s)
    return out


# ---- the app's messages ----

PY_FILES = ["memory_reader.py", "window_audio.py", "gd_save.py", "discord_hotkey.py", "demon_lists.py",
            "settings_cloud.py", "web_ui.py", "rules.py", "goals.py", "backup.py", "app_*.py", "screen_reader.py", "profiles.py",
            "heart_rate.py", "level_sync.py", "auth.py", "obs_clips.py", "perf_monitor.py", "updater.py"]


def _fstring_key(node: ast.JoinedStr) -> str:
    out, n = "", 0
    for v in node.values:
        if isinstance(v, ast.Constant) and isinstance(v.value, str):
            out += v.value
        else:
            out += "{" + str(n) + "}"
            n += 1
    return out


def py_strings() -> set[str]:
    out: set[str] = set()
    files: list[Path] = []
    for pat in PY_FILES:
        files.extend(sorted((ROOT / "app").glob(pat)))
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        skip: set[int] = set()
        for node in ast.walk(tree):
            # Log lines, docstrings and exceptions nobody sees aren't for the page.
            if isinstance(node, ast.Call):
                f = node.func
                name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
                if name in ("debug", "info", "warning", "error", "exception", "log", "startswith", "endswith",
                            "get", "setdefault", "pop", "replace", "split", "join", "format_exc", "getLogger"):
                    for a in ast.walk(node):
                        skip.add(id(a))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    skip.add(id(first.value))
        for node in ast.walk(tree):
            if id(node) in skip:
                continue
            if isinstance(node, ast.JoinedStr):
                for v in node.values:
                    skip.add(id(v))
                s = norm(_fstring_key(node))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                s = norm(node.value)
            else:
                continue
            if " " in s and re.match(r"[A-Z{]", s) and has_letter(s) and len(s) <= 400 and not re.search(r"[\\%]s|\.py\b|SELECT |INSERT |CREATE ", s):
                out.add(s)
    return out


# ---- the tables ----

def table_path(code: str) -> Path:
    return TABLES / f"{code}.json"


def load_table(code: str) -> dict[str, str]:
    data = json.loads(table_path(code).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{table_path(code).name} isn't a table of English text to translations")
    return data


def save_table(code: str, table: dict[str, str]) -> None:
    """Write a table the way it's kept: sorted, one entry per line."""
    table_path(code).write_text(json.dumps(dict(sorted(table.items())), ensure_ascii=False, indent=1) + "\n",
                                encoding="utf-8", newline="\n")


def all_strings() -> dict[str, set[str]]:
    h = html_strings()
    return {"html": h["text"] | h["attr"], "rich": h["rich"], "js": js_strings(), "py": py_strings()}


def main(argv: list[str]) -> int:
    groups = all_strings()
    if len(argv) >= 2 and argv[0] == "missing":
        table = load_table(argv[1]) if table_path(argv[1]).exists() else {}
        which = argv[2:] or list(groups)
        missing = sorted(set().union(*(groups[w] for w in which)) - set(table))
        print(json.dumps(missing, ensure_ascii=False, indent=1))
        return 0
    for code in LANGS:
        table = load_table(code)
        parts = ", ".join(f"{name} {len(keys & set(table))}/{len(keys)}" for name, keys in groups.items())
        print(f"{code}: {parts}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
