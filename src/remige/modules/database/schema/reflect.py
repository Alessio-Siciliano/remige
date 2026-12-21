"""From an existing table to a :class:`Table`: :func:`reflect`.

It's the schema builder in reverse. The database dialect reads the table
(:meth:`Dialect.inspect` → :class:`TableInfo`) and recognizes the types
(:meth:`Dialect.abstract_type`); :func:`reflect` turns it into the same :class:`Table` you
would write in a migration. From there:

- ``remige db:export --dialect ...`` hands it to the dialect of **another** database, which
  writes its ``CREATE TABLE``;
- ``remige schema:import`` writes it back as Python code, in a migration.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Sequence
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from ....exceptions import MigrationError
from .column import Expression
from .inspection import ColumnInfo, TableInfo, plain_default
from .table import Table, index_name

if TYPE_CHECKING:
    from .dialects import Dialect

#: the defaults that mean "now": they become ``use_current()``, which works everywhere.
_NOW = re.compile(r"(current_timestamp(\(\d\))?|now\(\)|localtimestamp|datetime\('now'\))", re.IGNORECASE)


def reflect(info: TableInfo, source: Dialect, same_database: bool = True) -> Table:
    """The :class:`Table` that creates ``info``.

    Args:
        info: the table, read with ``source.inspect(...)``.
        source: the dialect of the database it was read from (it recognizes the types).
        same_database: ``False`` if the table will be created on another database: the
            collations, which have different names on each database, are left out.
    """
    if not same_database:
        info = portable(info, source)
    table = Table(info.name, creating=True)
    enums = enum_columns(info)
    for column in info.columns:
        if column.name in enums:
            kind, params = "enum", {"values": enums[column.name]}
        else:
            kind, params = source.abstract_type(column)
        definition = table.column(column.name, kind, **params)
        if kind in ("increments", "big_increments"):
            definition.auto_increment = True
            continue
        definition.nullable(column.nullable)
        if column.generated is not None:
            expression, stored = column.generated
            definition.generated = (expression, stored)
        elif column.default is not None:
            definition.default(default_value(column, kind))
        if column.collation and same_database:
            definition.collation(column.collation)
        if column.comment is not None:
            definition.comment(column.comment)

    if info.primary and not (len(info.primary) == 1 and info.column(info.primary[0]).auto_increment):
        default_name = f"{info.name}_pkey"
        table.primary(info.primary, None if info.primary_name in (None, default_name) else info.primary_name)
    for index in info.indexes:
        kind = "unique" if index.unique else "index"
        name = index.name or None
        plain = all(isinstance(column, str) for column in index.columns)
        if plain and name == index_name(info.name, index.columns, kind):
            name = None
        add = table.unique if index.unique else table.index
        add(index.columns, name, where=index.where, algorithm=index.algorithm)
    for key in info.foreign_keys:
        name = key.name
        if name == index_name(info.name, key.columns, "foreign"):
            name = None
        foreign = table.foreign(key.columns, name).references(key.on_table, key.on_columns)
        if key.on_delete:
            foreign.on_delete(key.on_delete)
        if key.on_update:
            foreign.on_update(key.on_update)
    enum_checks = {f"{info.name}_{column}_check" for column in enums}
    for check in info.checks:
        if check.name not in enum_checks:
            table.check(check.expression, check.name)
    if info.comment is not None:
        table.comment(info.comment)
    return table


def read_tables(source: Dialect, tables: Sequence[str] | None = None, skip: str = "") -> dict[str, TableInfo]:
    """The structure of the database tables: all of them (except ``skip``), or only ``tables``."""
    existing = source.tables()
    if tables:
        lower = {name.lower(): name for name in existing}
        missing = [name for name in tables if name.lower() not in lower]
        if missing:
            raise MigrationError(f"The table '{missing[0]}' doesn't exist.")
        names = [lower[name.lower()] for name in tables]
    else:
        names = [name for name in existing if name != skip]
    if not names:
        raise MigrationError("There are no tables in the database.")
    return {name: source.inspect(name) for name in names}


def portable(info: TableInfo, source: Dialect) -> TableInfo:
    """A copy of ``info`` with the expressions written for any database
    (:meth:`Dialect.portable_expression`: e.g. without PostgreSQL's ``::text``)."""
    clean = source.portable_expression
    info = copy.deepcopy(info)
    for column in info.columns:
        if column.generated is not None:
            column.generated = (clean(column.generated[0]), column.generated[1])
        if column.default is not None and not plain_default(column.default)[0]:
            column.default = clean(column.default)
    for check in info.checks:
        check.expression = clean(check.expression)
    for index in info.indexes:
        index.where = clean(index.where) if index.where else None
        index.columns = [Expression(clean(c.sql)) if isinstance(c, Expression) else c for c in index.columns]
    return info


def default_value(column: ColumnInfo, kind: str) -> Any:
    """The column default as a Python value, or as an :class:`Expression` if it's an expression."""
    assert column.default is not None
    plain, value = plain_default(column.default)
    if not plain:
        if _NOW.fullmatch(value):
            return Expression("CURRENT_TIMESTAMP")
        return Expression(value)
    if kind == "boolean" and value in (0, 1, "0", "1", "t", "f"):
        return value in (1, "1", "t")
    if kind == "decimal" and isinstance(value, int | float | str):
        return _decimal(column.default, value)
    return value


def _decimal(sql: str, value: Any) -> Any:
    """A ``decimal`` default from its text, without going through ``float``: ``1.50`` stays ``1.50``."""
    text = sql.strip()
    while text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    text = text.split("::")[0].strip().strip("'")
    try:
        return Decimal(text)
    except ArithmeticError:
        return value  # not a number: it stays as it was


def enum_columns(info: TableInfo) -> dict[str, list[str]]:
    """The ``enum`` columns: those with a ``<table>_<column>_check`` constraint that allows only
    a list of strings, as the schema builder writes it."""
    enums: dict[str, list[str]] = {}
    for column in info.columns:
        name = f"{info.name}_{column.name}_check"
        check = next((check for check in info.checks if check.name == name), None)
        if check is not None:
            values = enum_values(check.expression, column.name)
            if values is not None:
                enums[column.name] = values
    return enums


def enum_values(expression: str, column: str) -> list[str] | None:
    """The values of ``"status" IN ('a', 'b')`` (SQLite) or of
    ``(status)::text = ANY ((ARRAY['a'::character varying, ...])::text[])`` (PostgreSQL)."""
    name = re.escape(column)
    pattern = (
        rf"""^[\s(]*(?:"{name}"|{name})\)?(?:::[\w ]+)?\s*"""
        r"""(?:IN\s*\((?P<list>.*)\)"""
        r"""|=\s*ANY\s*\(\s*\(?ARRAY\[(?P<array>.*)\]\)?(?:::[\w \[\]]+)?\s*\))[\s)]*$"""
    )
    match = re.match(pattern, expression, re.IGNORECASE | re.DOTALL)
    if match is None:
        return None
    items = match.group("list") or match.group("array")
    values = re.findall(r"'((?:[^']|'')*)'", items)
    if not values:
        return None
    return [value.replace("''", "'") for value in values]
