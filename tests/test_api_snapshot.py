"""The public API, compared with its snapshot in ``tests/public_api.txt`` (#17, #196).

The snapshot lists every public name (see ``test_public_api.py``) with its signature: the
classes with their bases and their public methods and attributes, the functions with their
parameters and return type, the values with their type. Then the ``remige`` commands with
their arguments and options, with every module on.

A change to the API changes the snapshot, so the test fails and shows what changed. If the
change is on purpose (CONTRIBUTING says when), regenerate the snapshot and commit it::

    uv run python -m tests.test_api_snapshot

The signatures are read from the source code, as written, so the snapshot is the same on
every Python version. It sees names and signatures, not behaviour: that stays with the tests
and the CHANGELOG.
"""

from __future__ import annotations

import argparse
import ast
import copy
import difflib
import functools
import importlib
import inspect
import sys
import tempfile
from pathlib import Path
from typing import Any

from .test_public_api import PUBLIC

SNAPSHOT = Path(__file__).resolve().parent / "public_api.txt"
REGENERATE = "uv run python -m tests.test_api_snapshot"
#: a class attribute whose value is longer than this shows as ``...``.
LONGEST_VALUE = 60

Definition = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


@functools.cache
def _tree(file: str) -> ast.Module:
    return ast.parse(Path(file).read_text(encoding="utf-8"))


def _definition(obj: Any) -> Definition:
    """The ``def`` or ``class`` of ``obj`` in its source file."""
    body: list[ast.stmt] = _tree(inspect.getsourcefile(sys.modules[obj.__module__]) or "").body
    node: Definition | None = None
    for part in obj.__qualname__.split("."):
        node = next(n for n in body if isinstance(n, DEFINITIONS) and n.name == part)
        body = node.body
    assert node is not None
    return node


def _header(node: Definition) -> list[str]:
    """The decorators and the first line of a ``def`` or ``class``, without the body."""
    bare = copy.copy(node)
    bare.body = [ast.Expr(ast.Constant(...))]
    lines = ast.unparse(bare).splitlines()
    return [*lines[:-1][:-1], lines[-2].removesuffix(":")]


def _is_public(name: str) -> bool:
    return not name.startswith("_") or (name.startswith("__") and name.endswith("__"))


def _members(node: ast.ClassDef) -> dict[str, list[str]]:
    """The public methods and attributes of a class body, by name."""
    found: dict[str, list[str]] = {}
    for item in node.body:
        if isinstance(item, DEFINITIONS) and _is_public(item.name):
            found.setdefault(item.name, []).extend(_header(item))  # @overload: several
        elif isinstance(item, (ast.Assign, ast.AnnAssign)):
            targets = item.targets if isinstance(item, ast.Assign) else [item.target]
            for target in targets:
                if isinstance(target, ast.Name) and _is_public(target.id):
                    found[target.id] = [_attribute(item, target.id)]
        if isinstance(item, ast.FunctionDef) and item.name == "__init__":
            for name, line in _instance_attributes(item):
                found.setdefault(name, [line])
    return found


def _attribute(item: ast.Assign | ast.AnnAssign, name: str) -> str:
    annotation = f": {ast.unparse(item.annotation)}" if isinstance(item, ast.AnnAssign) else ""
    if item.value is None:
        return f"{name}{annotation}"
    value = ast.unparse(item.value)
    return f"{name}{annotation} = {value if len(value) <= LONGEST_VALUE else '...'}"


def _instance_attributes(init: ast.FunctionDef) -> list[tuple[str, str]]:
    """The public ``self.x`` the constructor sets, with their type if written."""
    found = []
    for item in ast.walk(init):
        if not isinstance(item, (ast.Assign, ast.AnnAssign)):
            continue
        for target in item.targets if isinstance(item, ast.Assign) else [item.target]:
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == "self"
                and not target.attr.startswith("_")
            ):
                annotation = f": {ast.unparse(item.annotation)}" if isinstance(item, ast.AnnAssign) else ""
                found.append((target.attr, f"self.{target.attr}{annotation}"))
    return found


def _class(cls: type, promised: set[int]) -> list[str]:
    lines = _header(_definition(cls))
    members = _members(_definition(cls))  # type: ignore[arg-type]
    # the methods inherited from an internal base class (Query from BaseQuery) are part of it too
    for base in cls.__mro__[1:]:
        if base.__module__.startswith("remige") and id(base) not in promised:
            for name, member in _members(_definition(base)).items():  # type: ignore[arg-type]
                members.setdefault(name, member)
    for name in sorted(members):
        lines.extend(f"    {line}" for line in members[name])
    return lines


def _name(obj: Any, name: str, promised: set[int]) -> list[str]:
    if inspect.isclass(obj):
        return _class(obj, promised)
    if inspect.isfunction(obj):
        return _header(_definition(obj))
    return [f"{name}: {type(obj).__name__}"]  # a value: only its type (__version__ changes)


def _argument(action: argparse.Action) -> str:
    if not action.option_strings:
        text = {None: "", "?": "?", "*": "*", "+": "+"}.get(action.nargs, f"{{{action.nargs}}}")  # type: ignore[arg-type]
        text = f"{action.dest}{text}"
    else:
        text = ", ".join(action.option_strings)
        if action.nargs != 0:
            text += f" {action.metavar or action.dest.upper()}"
    if action.choices:
        text += " {" + ",".join(map(str, action.choices)) + "}"
    if action.required and action.option_strings:
        text += " (required)"
    if action.default not in (None, False, argparse.SUPPRESS):
        text += f" = {action.default!r}"
    return text


def _commands() -> list[str]:
    """The ``remige`` commands, with every module on, and their arguments and options."""
    from remige import Application, Command, Config, modules
    from remige.scaffold import NewCommand

    with tempfile.TemporaryDirectory() as folder:
        config = Config(
            {
                "DATABASE_URL": "sqlite:///:memory:",
                "STORAGE_ROOT": folder,
                "APP_KEY": "the-k-key-for-tests-0123456789-abcdef",
            }
        )
        app = Application(providers=[getattr(modules, name) for name in modules.__all__], config=config)
        try:
            commands: dict[str, type[Command]] = {**app.console.commands, NewCommand.name: NewCommand}
        finally:
            app.shutdown()
    lines = []
    for name, command in sorted(commands.items()):
        parser = argparse.ArgumentParser(add_help=False)
        command.configure(parser)
        lines.append(f"remige {name}")
        lines.extend(f"    {_argument(action)}" for action in parser._actions)
    return lines


def snapshot() -> str:
    """The text of the snapshot, from the code as it is now."""
    modules = {name: importlib.import_module(name) for name in PUBLIC}
    promised = {id(getattr(module, name)) for module in modules.values() for name in module.__all__}
    lines = ["# The public API of Remige: regenerate with", f"#     {REGENERATE}", ""]
    for module_name, module in modules.items():
        lines.append(f"## {module_name}")
        for name in sorted(module.__all__):
            lines.extend(_name(getattr(module, name), name, promised))
        lines.append("")
    lines.append("## commands")
    lines.extend(_commands())
    return "\n".join(lines) + "\n"


def test_the_public_api_is_the_one_in_the_snapshot() -> None:
    expected = SNAPSHOT.read_text(encoding="utf-8")
    actual = snapshot()
    if actual != expected:
        diff = "".join(
            difflib.unified_diff(
                expected.splitlines(keepends=True),
                actual.splitlines(keepends=True),
                "tests/public_api.txt (the snapshot)",
                "the code",
            )
        )
        raise AssertionError(
            f"The public API changed:\n{diff}\n"
            f"If the change is on purpose (see CONTRIBUTING), regenerate the snapshot: {REGENERATE}"
        )


if __name__ == "__main__":
    SNAPSHOT.write_text(snapshot(), encoding="utf-8")
    print(f"Written {SNAPSHOT.relative_to(Path.cwd()) if SNAPSHOT.is_relative_to(Path.cwd()) else SNAPSHOT}")
