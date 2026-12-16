"""The files created by the ``make:*`` commands for events, listeners and jobs, from a template (*stub*).

The included templates live next to the module that uses them; those in ``STUBS_PATH`` (default
``stubs/``) take precedence, as for ``make:migration`` and ``make:seeder``.
"""

from __future__ import annotations

import re
from pathlib import Path

#: a Python class name: ``UserRegistered``, ``SendReport2``.
CLASS_NAME = re.compile(r"^[A-Z][A-Za-z0-9]*$")


def snake(name: str) -> str:
    """``UserRegistered`` → ``user_registered``."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def module_of(folder: Path, name: str) -> str:
    """The Python module of ``name``'s file in ``folder``: ``app/events`` → ``app.events.name``."""
    parts = [part for part in folder.as_posix().split("/") if part not in ("", ".")]
    return ".".join([*parts, snake(name)])


def make_class_file(
    folder: Path,
    name: str,
    stub: Path,
    values: dict[str, str],
    kind: str,
    stubs_path: Path | None = None,
) -> Path:
    """Create ``folder/<name>.py`` from the ``stub`` template and return its path.

    Args:
        folder: the file's folder (created if missing, with an ``__init__.py``).
        name: the class name, e.g. ``UserRegistered``.
        stub: the included template; ``stubs_path / stub.name``, if it exists, takes precedence.
        values: the template's ``{{ name }}`` placeholders, besides ``{{ class }}``.
        kind: what is being created, for the messages (``"event"``, ``"listener"``, ``"job"``).

    Raises:
        ValueError: if the name isn't a class name or the file already exists.
    """
    if not CLASS_NAME.match(name):
        raise ValueError(f"Invalid name '{name}': use the class name, e.g. {_example(kind)}.")
    file = folder / f"{snake(name)}.py"
    if file.exists():
        raise ValueError(f"The file '{file}' already exists.")
    custom = stubs_path / stub.name if stubs_path is not None else None
    template = (custom if custom is not None and custom.is_file() else stub).read_text(encoding="utf-8")
    content = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: {"class": name, **values}[m[1]], template)
    folder.mkdir(parents=True, exist_ok=True)
    package = folder / "__init__.py"
    if not package.exists():  # so that mypy and editors resolve the imports
        package.write_text("", encoding="utf-8")
    file.write_text(content, encoding="utf-8")
    return file


def _example(kind: str) -> str:
    return {"event": "UserRegistered", "listener": "SendWelcomeEmail"}.get(kind, "SendReport")
