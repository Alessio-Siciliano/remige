"""Da una tabella esistente a una :class:`Table`: :func:`reflect`.

È il passaggio inverso dello schema builder. Il dialetto del database legge la tabella
(:meth:`Dialect.inspect` → :class:`TableInfo`) e riconosce i tipi
(:meth:`Dialect.abstract_type`); :func:`reflect` ne fa la stessa :class:`Table` che si
scriverebbe in una migrazione. Da lì:

- ``remige db:export --dialect ...`` la passa al dialetto di **un altro** database, che ne
  scrive la ``CREATE TABLE``;
- ``remige schema:import`` la riscrive come codice Python, in una migrazione.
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

#: i default che valgono "adesso": diventano ``use_current()``, che funziona ovunque.
_NOW = re.compile(r"^(current_timestamp(\(\d\))?|now\(\)|localtimestamp|datetime\('now'\))$", re.IGNORECASE)


def reflect(info: TableInfo, source: Dialect, same_database: bool = True) -> Table:
    """La :class:`Table` che crea ``info``.

    Args:
        info: la tabella, letta con ``source.inspect(...)``.
        source: il dialetto del database da cui è stata letta (riconosce i tipi).
        same_database: ``False`` se la tabella sarà creata su un altro database: le
            collation, che hanno nomi diversi su ogni database, non si portano.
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
    """La struttura delle tabelle del database: tutte (tranne ``skip``), o solo ``tables``."""
    existing = source.tables()
    if tables:
        lower = {name.lower(): name for name in existing}
        missing = [name for name in tables if name.lower() not in lower]
        if missing:
            raise MigrationError(f"La tabella '{missing[0]}' non esiste.")
        names = [lower[name.lower()] for name in tables]
    else:
        names = [name for name in existing if name != skip]
    if not names:
        raise MigrationError("Nessuna tabella nel database.")
    return {name: source.inspect(name) for name in names}


def portable(info: TableInfo, source: Dialect) -> TableInfo:
    """Una copia di ``info`` con le espressioni scritte per qualsiasi database
    (:meth:`Dialect.portable_expression`: es. senza i ``::text`` di PostgreSQL)."""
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
    """Il default della colonna come valore Python, o come :class:`Expression` se è un'espressione."""
    assert column.default is not None
    plain, value = plain_default(column.default)
    if not plain:
        if _NOW.match(value):
            return Expression("CURRENT_TIMESTAMP")
        return Expression(value)
    if kind == "boolean" and value in (0, 1, "0", "1", "t", "f"):
        return value in (1, "1", "t")
    if kind == "decimal" and isinstance(value, int | float | str):
        return _decimal(column.default, value)
    return value


def _decimal(sql: str, value: Any) -> Any:
    """Il default di un ``decimal`` dal suo testo, senza passare da ``float``: ``1.50`` resta ``1.50``."""
    text = sql.strip()
    while text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    text = text.split("::")[0].strip().strip("'")
    try:
        return Decimal(text)
    except ArithmeticError:
        return value  # non è un numero: resta com'era


def enum_columns(info: TableInfo) -> dict[str, list[str]]:
    """Le colonne ``enum``: quelle con il vincolo ``<tabella>_<colonna>_check`` che ammette solo
    un elenco di stringhe, come lo scrive lo schema builder."""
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
    """I valori di ``"stato" IN ('a', 'b')`` (SQLite) o di
    ``(stato)::text = ANY ((ARRAY['a'::character varying, ...])::text[])`` (PostgreSQL)."""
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
