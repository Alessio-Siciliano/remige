"""The public modules expose only what they promise (#17, #194).

A name defined or imported at the top of a public module, without a leading ``_``, can be
imported by users: it must be in ``__all__``. Everything else is internal: a leading ``_``, or
imported inside the function that needs it. Names from outside Remige (``typing.Any``, the
standard library) don't count: nobody imports ``Any`` from Remige.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parent.parent / "src"

#: the modules whose names are promised: ``remige``, ``remige.asgi`` and ``remige.modules.<module>``.
PUBLIC = [
    "remige",
    "remige.asgi",
    "remige.modules",
    "remige.modules.archive",
    "remige.modules.cache",
    "remige.modules.database",
    "remige.modules.events",
    "remige.modules.health",
    "remige.modules.log",
    "remige.modules.mail",
    "remige.modules.queue",
    "remige.modules.schedule",
    "remige.modules.security",
    "remige.modules.storage",
]


def _file(module: str) -> Path:
    path = SOURCE / module.replace(".", "/")
    return path / "__init__.py" if path.is_dir() else path.with_suffix(".py")


def _top_level_names(module: str) -> set[str]:
    """The names a module creates at import time, by definition or by importing them from Remige."""
    names: set[str] = set()
    for node in ast.parse(_file(module).read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(target.id for target in node.targets if isinstance(target, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.ImportFrom) and (
            node.level > 0 or (node.module or "").startswith("remige")
        ):
            names.update(alias.asname or alias.name for alias in node.names)
    return {name for name in names if not name.startswith("_") and name != "annotations"}


def _promised_elsewhere(module: str) -> set[str]:
    """What the other public modules promise: ``Config`` imported by a module to use it is fine."""
    return {name for other in PUBLIC if other != module for name in importlib.import_module(other).__all__}


@pytest.mark.parametrize("module", PUBLIC)
def test_every_public_name_is_promised(module: str) -> None:
    promised = set(importlib.import_module(module).__all__) | _promised_elsewhere(module)
    assert _top_level_names(module) - promised == set(), "make it internal, or add it to __all__"


@pytest.mark.parametrize("module", PUBLIC)
def test_every_promised_name_exists(module: str) -> None:
    imported = importlib.import_module(module)
    missing = [name for name in imported.__all__ if not hasattr(imported, name)]
    assert missing == []
