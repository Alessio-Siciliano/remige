"""The files created by the ``make:*`` commands for events, listeners and jobs, from a template (*stub*).

The included templates live next to the module that uses them; those in ``STUBS_PATH`` (default
``stubs/``) take precedence, as for ``make:migration`` and ``make:seeder``.
"""

from __future__ import annotations

import keyword
import re
from collections.abc import Mapping
from pathlib import Path

#: a Python class name: ``UserRegistered``, ``SendReport2``.
CLASS_NAME = re.compile(r"[A-Z][A-Za-z0-9]*")

#: the longest name of a generated class or file: every file system accepts the file.
MAX_NAME = 100

#: a ``{{ name }}`` placeholder of a template.
PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def is_class_name(name: str) -> bool:
    """``True`` for a name a class can have: ``UserRegistered``; not ``None``, ``Foo\\n``, ``foo``."""
    return len(name) <= MAX_NAME and CLASS_NAME.fullmatch(name) is not None and not keyword.iskeyword(name)


def fill(template: str, values: Mapping[str, str], where: object) -> str:
    """``template`` with its ``{{ name }}`` placeholders replaced by ``values``.

    Raises:
        ValueError: for a placeholder ``values`` doesn't have (a custom template, ``where``).
    """

    def value(match: re.Match[str]) -> str:
        try:
            return values[match[1]]
        except KeyError:
            known = ", ".join("{{ %s }}" % name for name in values)  # noqa: UP031 - the braces stay
            raise ValueError(
                f"The template '{where}' has an unknown placeholder {match[0]}: it can use {known}."
            ) from None

    return PLACEHOLDER.sub(value, template)


def docstring(text: str) -> str:
    """``text`` as the docstring of a generated module: between triple quotes when it is safe,
    otherwise as an escaped string (a name from a database can hold quotes, ``\\`` or new lines)."""
    if text.isprintable() and '"' not in text and "\\" not in text:
        return f'"""{text}"""'
    return repr(text)


def write_new(file: Path, content: str) -> None:
    """Writes the new ``file`` (and its folder).

    Raises:
        OSError: with a readable message, if the name is too long or the folder can't be created.
    """
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise OSError(f"Can't create '{file}': {exc.strerror or exc}.") from None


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
        ValueError: if the name isn't a class name, the file already exists, the template has an
            unknown placeholder or the file can't be written (e.g. ``--path`` is a file).
    """
    if not is_class_name(name):
        raise ValueError(
            f"Invalid name {name!r}: use the class name, e.g. {_example(kind)} "
            f"(at most {MAX_NAME} characters)."
        )
    file = folder / f"{snake(name)}.py"
    if file.exists():
        raise ValueError(f"The file '{file}' already exists.")
    custom = stubs_path / stub.name if stubs_path is not None else None
    chosen = custom if custom is not None and custom.is_file() else stub
    content = fill(chosen.read_text(encoding="utf-8"), {"class": name, **values}, chosen)
    try:
        package = folder / "__init__.py"
        if not package.exists():  # so that mypy and editors resolve the imports
            write_new(package, "")
        write_new(file, content)
    except OSError as exc:
        raise ValueError(str(exc)) from None
    return file


def _example(kind: str) -> str:
    return {"event": "UserRegistered", "listener": "SendWelcomeEmail"}.get(kind, "SendReport")
