"""The names GD Quiet's parts share on one object (web_ui.GDQuietWebApp and its app_*.py
parts): a misspelled one is caught here, not when that line first runs.

The type checker can't do it: each part's base (app_helpers.AppPart) lets it use any name
on `self`, since the names come from the other parts. So this reads the source instead:

- every name a part reads on `self` (and web_api.py on the app) is a method or class
  value of some part, or is set on `self` somewhere;
- every name a part sets on `self` is read somewhere (a name only ever set is usually a
  typo in the setting, or something left over).

The Staff console's commands are functions that are given the app: there it's `app.name`.

`getattr(self, "name", default)` counts as reading it (it's how a part asks for something
that may not be set yet)."""

from __future__ import annotations

import ast
import inspect
import sys
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)

import web_ui  # noqa: E402

GIVEN_THE_APP = [APP_DIR / name for name in ("staff_commands.py", "staff_checks.py", "app_staff_console.py")]


def _is_self(node: ast.AST, names: tuple[str, ...]) -> bool:
    return isinstance(node, ast.Name) and node.id in names


class SharedNames:
    """What the parts define, set and read (each with where, for the failure message)."""

    def __init__(self) -> None:
        self.defined: set[str] = set()        # methods, properties and class values
        self.set_at: dict[str, str] = {}      # self.name = ...
        self.read_at: dict[str, str] = {}     # self.name (and getattr(self, "name"))
        classes = [c for c in web_ui.GDQuietWebApp.__mro__ if c is not object and c.__name__ != "AppPart"]
        trees: dict[str, ast.Module] = {}
        for cls in classes:
            path = inspect.getsourcefile(cls)
            assert path, cls
            tree = trees.setdefault(path, ast.parse(Path(path).read_text(encoding="utf-8")))
            node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls.__name__)
            self._class(node, Path(path).name)
        # run_web_app sets a few on the app before the window opens ("app._name = ...").
        for node in ast.walk(trees[inspect.getsourcefile(web_ui.GDQuietWebApp) or ""]):
            if isinstance(node, ast.Attribute) and _is_self(node.value, ("app",)) and isinstance(node.ctx, ast.Store):
                self.set_at.setdefault(node.attr, f"web_ui.py:{node.lineno}")
        for path in GIVEN_THE_APP:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                self._use(node, "app", path.name)
        # The page's calls: web_api.WebApi hands each one to the app (self._app.name).
        self.api_reads: dict[str, str] = {}
        api = ast.parse((APP_DIR / "web_api.py").read_text(encoding="utf-8"))
        for node in ast.walk(api):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute)
                    and node.value.attr == "_app" and _is_self(node.value.value, ("self",))):
                self.api_reads.setdefault(node.attr, f"web_api.py:{node.lineno}")

    def _class(self, node: ast.ClassDef, file: str) -> None:
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.defined.add(item.name)
            elif isinstance(item, ast.Assign):
                self.defined.update(t.id for t in item.targets if isinstance(t, ast.Name))
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                self.defined.add(item.target.id)
        for sub in ast.walk(node):
            self._use(sub, "self", file)

    def _use(self, sub: ast.AST, app: str, file: str) -> None:
        """A name set or read on the app, which is called `app` there ("self", in its parts)."""
        if isinstance(sub, ast.Attribute) and _is_self(sub.value, (app,)):
            where = f"{file}:{sub.lineno}"
            if isinstance(sub.ctx, (ast.Store, ast.Del)):
                self.set_at.setdefault(sub.attr, where)
            else:
                self.read_at.setdefault(sub.attr, where)
        elif (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and len(sub.args) >= 2
              and _is_self(sub.args[0], (app,)) and isinstance(sub.args[1], ast.Constant)
              and isinstance(sub.args[1].value, str)):
            name, where = sub.args[1].value, f"{file}:{sub.lineno}"
            if sub.func.id == "setattr":
                self.set_at.setdefault(name, where)
            elif sub.func.id in ("getattr", "hasattr"):
                self.read_at.setdefault(name, where)

    def known(self, name: str) -> bool:
        return name in self.defined or name in self.set_at or hasattr(object, name)


NAMES = SharedNames()


class SharedNameTests(unittest.TestCase):
    def test_every_name_read_by_a_part_exists(self) -> None:
        # getattr(self, "x", default) is allowed to ask for a name nothing has set yet.
        plain_reads = {n: w for n, w in NAMES.read_at.items() if not NAMES.known(n)}
        tolerant = set()
        for name in list(plain_reads):
            if self._only_read_with_a_default(name):
                tolerant.add(name)
        missing = {n: w for n, w in plain_reads.items() if n not in tolerant}
        self.assertEqual(missing, {}, "Read on the app but never set or defined by any part (misspelled?)")

    def test_every_name_the_page_calls_exists(self) -> None:
        missing = {n: w for n, w in NAMES.api_reads.items() if not NAMES.known(n)}
        self.assertEqual(missing, {}, "web_api.py calls these on the app, but no part has them (misspelled?)")

    def test_every_name_set_by_a_part_is_read(self) -> None:
        never_read = {n: w for n, w in NAMES.set_at.items()
                      if n not in NAMES.read_at and n not in NAMES.api_reads}
        self.assertEqual(never_read, {}, "Set on the app but never read (misspelled where it's set, or left over?)")

    def test_the_check_sees_the_parts(self) -> None:
        # (If the source stopped being found, the tests above would pass with nothing checked.)
        self.assertGreater(len(NAMES.defined), 300)
        self.assertGreater(len(NAMES.set_at), 150)
        self.assertIn("_apply_worker", NAMES.defined)          # app_worker.py
        self.assertIn("cfg", NAMES.set_at)                     # web_ui.py
        self.assertIn("get_state", NAMES.api_reads)            # web_api.py

    def test_a_misspelled_name_is_caught(self) -> None:
        names = SharedNames.__new__(SharedNames)
        names.defined, names.set_at, names.read_at, names.api_reads = set(), {}, {}, {}
        src = "class Part:\n    def go(self):\n        self._stats_best = 1\n        return self._stats_bets\n"
        names._class(next(n for n in ast.parse(src).body if isinstance(n, ast.ClassDef)), "part.py")
        self.assertFalse(names.known("_stats_bets"))
        self.assertTrue(names.known("_stats_best"))
        self.assertNotIn("_stats_best", names.read_at)         # set, never read: flagged by the third test
        names._use(ast.parse("app._stats_best", mode="eval").body, "app", "staff_commands.py")
        self.assertIn("_stats_best", names.read_at)            # (by one of the Staff console's commands)

    @staticmethod
    def _only_read_with_a_default(name: str) -> bool:
        """Every read of `name` is getattr(self, "name", default)."""
        for path in {*APP_DIR.glob("app_*.py"), APP_DIR / "web_ui.py", *GIVEN_THE_APP}:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr == name and _is_self(node.value, ("app",) if path in GIVEN_THE_APP else ("self",)):
                    return False
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
                        and len(node.args) == 2 and isinstance(node.args[1], ast.Constant) and node.args[1].value == name):
                    return False   # getattr without a default fails like a plain read
        return True


if __name__ == "__main__":
    unittest.main()
