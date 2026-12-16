"""The structure of an SQLite table: from the ``PRAGMA`` statements and the text of its ``CREATE TABLE``.

The ``PRAGMA`` statements give columns, primary key, indexes and foreign keys; the table text
(read with :mod:`.parser`) gives what the ``PRAGMA`` statements don't say: ``CHECK`` constraints,
the expressions of generated columns, collations and constraint names.
"""

from __future__ import annotations

import re
from typing import Any

from ......exceptions import MigrationError
from ....connection import Connection
from ...column import Expression
from ...inspection import CheckInfo, ColumnInfo, ForeignKeyInfo, IndexInfo, TableInfo
from . import parser as parse


def inspect_table(reader: Connection, table: str) -> TableInfo:
    row = reader.fetch_one(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND lower(name) = lower(?)", (table,)
    )
    if row is None:
        raise MigrationError(f"The table '{table}' doesn't exist.")
    name, sql = row["name"], row["sql"]
    parsed = parse.parse_table(sql)
    info = TableInfo(name)
    clauses = _column_clauses(parsed)

    rows = reader.fetch_all("SELECT * FROM pragma_table_xinfo(?) ORDER BY cid", (name,))
    primary = sorted((r for r in rows if r["pk"]), key=lambda r: r["pk"])
    info.primary = [r["name"] for r in primary]
    autoincrement = len(primary) == 1 and str(primary[0]["type"]).upper() == "INTEGER"
    for r in rows:
        column = ColumnInfo(
            r["name"],
            str(r["type"] or ""),
            nullable=not r["notnull"] and r["name"] not in info.primary,
            default=r["dflt_value"],
            auto_increment=autoincrement and r["name"] == info.primary[0],
        )
        for clause in clauses.get(r["name"].lower(), []):
            if clause.keyword in ("GENERATED", "AS"):
                column.generated = (_parenthesized(sql, clause.tokens), clause.tokens[-1].upper == "STORED")
            elif clause.keyword == "COLLATE":
                column.collation = clause.tokens[-1].identifier
            elif clause.keyword == "CHECK":
                info.checks.append(CheckInfo(clause.name, _parenthesized(sql, clause.tokens)))
        info.columns.append(column)

    # the foreign key names, in the order of the text: several keys on the same columns
    # (one on the column, one on the table) each have their own
    names: dict[tuple[str, ...], list[str | None]] = {}
    for item in parsed.items:
        if parse.is_column(item):
            column_name, _, column_clauses = parse.split_column(item)
            for clause in column_clauses:
                if clause.keyword == "REFERENCES":
                    names.setdefault((column_name.lower(),), []).append(clause.name)
            continue
        kind = parse.table_constraint(item)
        if kind == "CHECK":
            info.checks.append(CheckInfo(parse.constraint_name(item), _parenthesized(sql, item)))
        elif kind == "PRIMARY":
            info.primary_name = parse.constraint_name(item)
        elif kind == "FOREIGN":
            names.setdefault(tuple(parse.foreign_columns(item)), []).append(parse.constraint_name(item))

    keys: dict[int, list[dict[str, Any]]] = {}
    for r in reader.fetch_all("SELECT * FROM pragma_foreign_key_list(?) ORDER BY id, seq", (name,)):
        keys.setdefault(r["id"], []).append(r)
    for parts in reversed(list(keys.values())):  # SQLite lists them from the last one
        columns = [r["from"] for r in parts]
        on_table = parts[0]["table"]
        on_columns = [r["to"] for r in parts]
        if any(column is None for column in on_columns):  # REFERENCES t, without columns: its primary key
            on_columns = [
                r["name"]
                for r in sorted(
                    reader.fetch_all("SELECT name, pk FROM pragma_table_info(?) WHERE pk > 0", (on_table,)),
                    key=lambda r: r["pk"],
                )
            ]
        info.foreign_keys.append(
            ForeignKeyInfo(
                _next_name(names, tuple(c.lower() for c in columns)),
                columns,
                on_table,
                on_columns,
                on_delete=_action(parts[0]["on_delete"]),
                on_update=_action(parts[0]["on_update"]),
            )
        )

    for r in reader.fetch_all("SELECT * FROM pragma_index_list(?) ORDER BY seq DESC", (name,)):
        if r["origin"] == "pk":
            continue
        if r["origin"] == "u":  # a table UNIQUE constraint: SQLite picks the name
            rows = reader.fetch_all("SELECT name FROM pragma_index_info(?)", (r["name"],))
            columns = [c["name"] for c in rows]
            info.indexes.append(IndexInfo("", columns, unique=True))
            continue
        index_sql = reader.fetch_value("SELECT sql FROM sqlite_master WHERE name = ?", (r["name"],))
        columns, where = index_parts(index_sql)
        info.indexes.append(IndexInfo(r["name"], columns, bool(r["unique"]), where))
    return info


def index_parts(sql: str) -> tuple[list[Any], str | None]:
    """Columns and condition of a ``CREATE INDEX``: plain names as strings, the rest
    (``lower(email)``, ``created_at DESC``) as :class:`Expression`."""
    tokens = parse.index_columns(sql)
    items: list[list[parse.Token]] = [[]]
    depth = 0
    end = len(tokens)
    for position, token in enumerate(tokens[1:], start=1):
        if token.text == "(":
            depth += 1
        elif token.text == ")":
            if depth == 0:
                end = position
                break
            depth -= 1
        elif token.text == "," and depth == 0:
            items.append([])
            continue
        items[-1].append(token)
    columns: list[Any] = []
    for item in items:
        simple = len(item) == 1 and item[0].identifier is not None and item[0].kind != "string"
        columns.append(item[0].identifier if simple else Expression(parse.span(sql, item)))
    rest = tokens[end + 1 :]
    where = sql[rest[0].end :].strip() if rest and rest[0].upper == "WHERE" else None
    return columns, where


def abstract_type(column: ColumnInfo) -> tuple[str, dict[str, Any]]:
    """The :class:`Table` type for a type declared in SQLite."""
    sql_type = column.sql_type.strip()
    if column.auto_increment:
        return "big_increments", {}
    match = re.fullmatch(r"(\w+(?:\s+\w+)*)\s*(?:\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?", sql_type)
    if match is None:
        return "custom", {"sql_type": sql_type}
    word, first, second = " ".join(match.group(1).upper().split()), match.group(2), match.group(3)
    simple = {
        "INTEGER": "integer",
        "INT": "integer",
        "BIGINT": "big_integer",
        "SMALLINT": "small_integer",
        "TINYINT": "tiny_integer",
        "BOOLEAN": "boolean",
        "TEXT": "text",
        "REAL": "float",
        "DOUBLE": "float",
        "DOUBLE PRECISION": "float",
        "FLOAT": "float",
        "DATE": "date",
        "TIME": "time",
        "DATETIME": "datetime",
        "TIMESTAMP": "datetime",
        "BLOB": "binary",
        "JSON": "json",
    }
    if word in simple and first is None:
        return simple[word], {}
    if word in ("VARCHAR", "CHARACTER VARYING") and first is not None and second is None:
        return "string", {"length": int(first)}
    if word in ("CHAR", "CHARACTER") and first is not None and second is None:
        return "char", {"length": int(first)}
    if word in ("NUMERIC", "DECIMAL") and first is not None:
        return "decimal", {"precision": int(first), "scale": int(second or 0)}
    return "custom", {"sql_type": sql_type}


def _column_clauses(parsed: parse.TableSql) -> dict[str, list[parse.Clause]]:
    result: dict[str, list[parse.Clause]] = {}
    for item in parsed.items:
        if parse.is_column(item):
            name, _, clauses = parse.split_column(item)
            result[name.lower()] = clauses
    return result


def _parenthesized(sql: str, tokens: list[parse.Token]) -> str:
    """The text between the first parenthesis of the tokens and its closing one."""
    start = next(i for i, token in enumerate(tokens) if token.text == "(")
    depth = 0
    for index in range(start, len(tokens)):
        depth += {"(": 1, ")": -1}.get(tokens[index].text, 0)
        if depth == 0:
            return sql[tokens[start].end : tokens[index].start].strip()
    raise MigrationError(f"Unclosed parenthesis in: {parse.span(sql, tokens)}")  # pragma: no cover


def _next_name(names: dict[tuple[str, ...], list[str | None]], columns: tuple[str, ...]) -> str | None:
    """The name of the next foreign key on ``columns``, in the order of the text."""
    found = names.get(columns)
    return found.pop(0) if found else None


def _action(action: str | None) -> str | None:
    """``NO ACTION`` (the default) becomes ``None``; the other actions lowercase."""
    if action is None or action.upper() == "NO ACTION":
        return None
    return action.lower()
