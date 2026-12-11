"""La struttura di una tabella PostgreSQL, letta dal catalogo (``pg_attribute``, ``pg_constraint``,
``pg_index``).

Colonne, chiavi e indici si leggono con le funzioni del catalogo che li riscrivono come SQL
(``format_type``, ``pg_get_expr``, ``pg_get_constraintdef``, ``pg_get_indexdef``): i tipi
e le espressioni sono quindi nella forma di PostgreSQL, es. ``character varying(80)``.
"""

from __future__ import annotations

import re
from typing import Any

from ......exceptions import MigrationError
from ....connection import Connection
from ...column import Expression
from ...inspection import CheckInfo, ColumnInfo, ForeignKeyInfo, IndexInfo, TableInfo

_COLUMNS = """
SELECT a.attname AS name,
       format_type(a.atttypid, a.atttypmod) AS sql_type,
       NOT a.attnotnull AS nullable,
       pg_get_expr(d.adbin, d.adrelid) AS default_sql,
       a.attidentity AS identity,
       a.attgenerated AS generated,
       CASE WHEN a.attcollation <> t.typcollation THEN co.collname END AS collation,
       col_description(a.attrelid, a.attnum) AS comment
FROM pg_attribute a
JOIN pg_type t ON t.oid = a.atttypid
LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
LEFT JOIN pg_collation co ON co.oid = a.attcollation
WHERE a.attrelid = to_regclass(%s) AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY a.attnum
"""

_CONSTRAINTS = """
SELECT c.conname AS name,
       c.contype AS kind,
       pg_get_constraintdef(c.oid) AS definition,
       ARRAY(SELECT a.attname FROM unnest(c.conkey) WITH ORDINALITY k(n, i)
             JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.n ORDER BY k.i) AS columns,
       (SELECT relname FROM pg_class WHERE oid = c.confrelid) AS on_table,
       ARRAY(SELECT a.attname FROM unnest(c.confkey) WITH ORDINALITY k(n, i)
             JOIN pg_attribute a ON a.attrelid = c.confrelid AND a.attnum = k.n ORDER BY k.i) AS on_columns,
       c.confdeltype AS on_delete,
       c.confupdtype AS on_update
FROM pg_constraint c
WHERE c.conrelid = to_regclass(%s) AND c.contype IN ('p', 'u', 'f', 'c')
ORDER BY c.conname
"""

_INDEXES = """
SELECT ic.relname AS name,
       i.indisunique AS is_unique,
       am.amname AS algorithm,
       pg_get_expr(i.indpred, i.indrelid) AS where_sql,
       ARRAY(SELECT pg_get_indexdef(i.indexrelid, k, true)
             FROM generate_series(1, i.indnkeyatts) k ORDER BY k) AS definitions,
       ARRAY(SELECT a.attname FROM generate_series(1, i.indnkeyatts) k
             LEFT JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = i.indkey[k - 1]
             ORDER BY k) AS names
FROM pg_index i
JOIN pg_class ic ON ic.oid = i.indexrelid
JOIN pg_am am ON am.oid = ic.relam
WHERE i.indrelid = to_regclass(%s) AND NOT i.indisprimary
  AND NOT EXISTS (SELECT 1 FROM pg_constraint c WHERE c.conindid = i.indexrelid)
ORDER BY ic.relname
"""

#: ``confdeltype``/``confupdtype`` di ``pg_constraint``: ``a`` (NO ACTION) è il default.
_ACTIONS = {"r": "restrict", "c": "cascade", "n": "set null", "d": "set default"}


def inspect_table(reader: Connection, table: str) -> TableInfo:
    regclass = _quote(table)
    if reader.fetch_value("SELECT to_regclass(%s) IS NOT NULL", (regclass,)) is not True:
        raise MigrationError(f"La tabella '{table}' non esiste.")
    info = TableInfo(
        table, comment=reader.fetch_value("SELECT obj_description(to_regclass(%s), 'pg_class')", (regclass,))
    )
    for row in reader.fetch_all(_COLUMNS, (regclass,)):
        default = row["default_sql"]
        column = ColumnInfo(
            row["name"],
            row["sql_type"],
            nullable=bool(row["nullable"]),
            collation=row["collation"],
            comment=row["comment"],
        )
        if row["generated"]:
            column.generated = (_unwrap(default), row["generated"] == "s")
        elif row["identity"] or (default or "").startswith("nextval("):
            column.auto_increment = True  # identità o serial: il contatore è il default
        else:
            column.default = default
        info.columns.append(column)

    for row in reader.fetch_all(_CONSTRAINTS, (regclass,)):
        kind = row["kind"]
        if kind == "p":
            info.primary = list(row["columns"])
            info.primary_name = row["name"]
        elif kind == "u":
            info.indexes.append(IndexInfo(row["name"], list(row["columns"]), unique=True))
        elif kind == "f":
            info.foreign_keys.append(
                ForeignKeyInfo(
                    row["name"],
                    list(row["columns"]),
                    row["on_table"],
                    list(row["on_columns"]),
                    on_delete=_ACTIONS.get(row["on_delete"]),
                    on_update=_ACTIONS.get(row["on_update"]),
                )
            )
        else:
            info.checks.append(CheckInfo(row["name"], check_expression(row["definition"])))

    # l'auto-incremento vale solo per la chiave primaria su una colonna, come in Table.id()
    for column in info.columns:
        if column.auto_increment and info.primary != [column.name]:
            column.auto_increment = False

    for row in reader.fetch_all(_INDEXES, (regclass,)):
        columns: list[Any] = []
        for definition, name in zip(row["definitions"], row["names"], strict=True):
            plain = name is not None and definition in (name, _quote(name))
            columns.append(name if plain else Expression(definition))
        algorithm = None if row["algorithm"] == "btree" else row["algorithm"]
        info.indexes.append(
            IndexInfo(row["name"], columns, bool(row["is_unique"]), row["where_sql"], algorithm)
        )
    return info


def check_expression(definition: str) -> str:
    """``CHECK ((voti >= 0))`` → ``voti >= 0``."""
    text = re.sub(r"\s+NOT VALID$", "", definition.strip())
    return _unwrap(text[len("CHECK") :].strip() if text.upper().startswith("CHECK") else text)


def abstract_type(column: ColumnInfo) -> tuple[str, dict[str, Any]]:
    """Il tipo della :class:`Table` per un tipo di PostgreSQL (come lo scrive ``format_type``)."""
    sql_type = column.sql_type
    if column.auto_increment:
        return ("big_increments" if sql_type == "bigint" else "increments"), {}
    simple = {
        "integer": "integer",
        "bigint": "big_integer",
        "smallint": "small_integer",
        "boolean": "boolean",
        "text": "text",
        "character varying": "text",
        "double precision": "float",
        "real": "float",
        "date": "date",
        "json": "json",
        "jsonb": "json",
        "uuid": "uuid",
        "bytea": "binary",
        "inet": "ip_address",
        "macaddr": "mac_address",
    }
    if sql_type in simple:
        return simple[sql_type], {}
    if match := re.fullmatch(r"character varying\((\d+)\)", sql_type):
        return "string", {"length": int(match.group(1))}
    if match := re.fullmatch(r"character\((\d+)\)", sql_type):
        return "char", {"length": int(match.group(1))}
    if match := re.fullmatch(r"numeric\((\d+),(\d+)\)", sql_type):
        return "decimal", {"precision": int(match.group(1)), "scale": int(match.group(2))}
    if match := re.fullmatch(r"(timestamp|time)(?:\((\d)\))? with(out)? time zone", sql_type):
        kind, precision, without = match.groups()
        if kind == "time" and not without:
            return "custom", {"sql_type": sql_type}
        name = "time" if kind == "time" else ("datetime" if without else "datetime_tz")
        return name, {"precision": None if precision is None else int(precision)}
    return "custom", {"sql_type": sql_type}


#: un cast di PostgreSQL: ``::text``, ``::character varying(80)``, ``::text[]``, ``::"Tipo"``.
_CAST = re.compile(
    r"""::(?:"[^"]+"|character\s+varying|double\s+precision|bit\s+varying"""
    r"""|(?:timestamp|time)(?:\(\d\))?\s+with(?:out)?\s+time\s+zone|[A-Za-z_]\w*)"""
    r"""(?:\(\d+(?:,\s*\d+)?\))?(?:\[\])?"""
)


def without_casts(sql: str) -> str:
    """L'espressione senza i cast ``::tipo`` (fuori dalle stringhe), che solo PostgreSQL capisce.

    ``lower((titolo)::text)`` → ``lower((titolo))``; ``'a'::character varying`` → ``'a'``.
    """
    parts = re.split(r"('(?:[^']|'')*')", sql)
    return "".join(part if index % 2 else _CAST.sub("", part) for index, part in enumerate(parts))


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _unwrap(text: str) -> str:
    """Toglie le parentesi esterne che PostgreSQL aggiunge: ``((a > 0))`` → ``a > 0``."""
    text = text.strip()
    while text.startswith("(") and text.endswith(")") and _closes_at_end(text):
        text = text[1:-1].strip()
    return text


def _closes_at_end(text: str) -> bool:
    """``True`` se la prima parentesi si chiude solo all'ultimo carattere."""
    depth = 0
    quoted = False
    for position, char in enumerate(text):
        if char == "'":
            quoted = not quoted
        elif not quoted:
            depth += {"(": 1, ")": -1}.get(char, 0)
            if depth == 0 and position < len(text) - 1:
                return False
    return depth == 0
