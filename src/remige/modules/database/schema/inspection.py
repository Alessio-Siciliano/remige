"""The structure of an existing table, read from the database: :class:`TableInfo`.

Each dialect reads it from its catalog (:meth:`Dialect.inspect`). It's used by
``remige schema:import``, which writes a migration from an existing database, and
``remige db:export``, which needs to know in which order to export the tables and which columns
are generated.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ColumnInfo:
    """A column as it is in the database."""

    name: str
    #: the SQL type as written in the catalog, e.g. ``VARCHAR(255)`` or ``character varying(255)``.
    sql_type: str
    nullable: bool = True
    #: the default as SQL (``'draft'``, ``0``, ``CURRENT_TIMESTAMP``), or ``None``.
    default: str | None = None
    auto_increment: bool = False
    #: for generated columns: ``(expression, stored)``.
    generated: tuple[str, bool] | None = None
    collation: str | None = None
    comment: str | None = None


@dataclass
class IndexInfo:
    """An index: columns (names, or :class:`Expression` for expressions), ``WHERE``, method.

    ``name`` is empty for the indexes the database creates by itself for a ``UNIQUE`` constraint.
    """

    name: str
    columns: list[Any]
    unique: bool = False
    where: str | None = None
    #: the index method (``gin``, ``gist``, ...), if it isn't the default one.
    algorithm: str | None = None


@dataclass
class ForeignKeyInfo:
    name: str | None
    columns: list[str]
    on_table: str
    on_columns: list[str]
    on_delete: str | None = None
    on_update: str | None = None


@dataclass
class CheckInfo:
    name: str | None
    expression: str


@dataclass
class TableInfo:
    """A table: columns, primary key, indexes, foreign keys, ``CHECK`` constraints."""

    name: str
    columns: list[ColumnInfo] = field(default_factory=list)
    primary: list[str] = field(default_factory=list)
    primary_name: str | None = None
    indexes: list[IndexInfo] = field(default_factory=list)
    foreign_keys: list[ForeignKeyInfo] = field(default_factory=list)
    checks: list[CheckInfo] = field(default_factory=list)
    comment: str | None = None

    def column(self, name: str) -> ColumnInfo:
        return next(column for column in self.columns if column.name == name)

    @property
    def stored_columns(self) -> list[str]:
        """The columns you can write to (not generated)."""
        return [column.name for column in self.columns if column.generated is None]

    @property
    def references(self) -> set[str]:
        """The other tables this one references with its foreign keys."""
        return {key.on_table for key in self.foreign_keys if key.on_table != self.name}


def dependency_order(tables: dict[str, TableInfo]) -> list[str]:
    """The table names in an order where each one comes after the tables it references.

    With circular references (``teams`` → ``users`` → ``teams``) the cycle is broken at the
    first of its tables in alphabetical order: its keys to the other tables of the cycle
    must be added afterwards.
    """
    ordered: list[str] = []
    remaining = dict(sorted(tables.items()))
    while remaining:
        ready = [name for name, info in remaining.items() if not (info.references & remaining.keys())]
        if not ready:
            ready = [next(name for name in remaining if _in_cycle(name, remaining))]
        for name in ready:
            ordered.append(name)
            del remaining[name]
    return ordered


def _in_cycle(start: str, tables: dict[str, TableInfo]) -> bool:
    """``True`` if, following the references, ``start`` leads back to ``start``."""
    seen: set[str] = set()
    pending = [start]
    while pending:
        for name in tables[pending.pop()].references & tables.keys():
            if name == start:
                return True
            if name not in seen:
                seen.add(name)
                pending.append(name)
    return False


def plain_default(sql: str | None) -> tuple[bool, Any]:
    """An SQL default as a Python value, if it's a plain literal: ``(True, value)``.

    ``'draft'`` → ``"draft"``, ``12`` → ``12``, ``1.5`` → ``1.5``, ``true`` → ``True``, ``NULL``
    → ``None``. Expressions (``CURRENT_TIMESTAMP``, ``now()``, ...) give ``(False, sql)``.
    """
    if sql is None:
        return False, None
    text = sql.strip()
    while text.startswith("(") and text.endswith(")") and _balanced(text[1:-1]):
        text = text[1:-1].strip()
    if text.upper() == "NULL":
        return True, None
    if text.lower() in ("true", "false"):
        return True, text.lower() == "true"
    if text.startswith("'"):
        end = _string_end(text)
        rest = text[end:].strip()
        if end and (not rest or rest.startswith("::")):  # PostgreSQL: 'draft'::character varying
            return True, text[1 : end - 1].replace("''", "'")
    for kind in (int, float):
        try:
            return True, kind(text)
        except ValueError:
            pass
    return False, text


def _string_end(text: str) -> int:
    """The position after the quote that closes the leading string, or 0."""
    position = 1
    while position < len(text):
        if text[position] == "'":
            if position + 1 < len(text) and text[position + 1] == "'":
                position += 2
                continue
            return position + 1
        position += 1
    return 0


def _balanced(text: str) -> bool:
    depth = 0
    for char in text:
        depth += {"(": 1, ")": -1}.get(char, 0)
        if depth < 0:
            return False
    return depth == 0
