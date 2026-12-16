"""The schema builder: tables, columns, indexes and constraints written in Python, for every database.

Use it in migrations (``self.schema``), in seeders and wherever you need to change the schema::

    with schema.create("users") as table:
        table.id()
        table.string("email").unique()

- ``schema.py``: :class:`Schema`, the entry point (``create``, ``table``, reads) and the
  schema in an SQL file (``schema:dump``, written and loaded by the dialect);
- ``table.py``: :class:`Table`, the table you describe in the ``with`` (the same for every
  database), and the :class:`Operation` objects it collects;
- ``column.py``: :class:`Column`, :class:`ForeignKey`, :class:`Expression` (raw SQL) and the
  checks on the values written in the table;
- ``inspection.py``: :class:`TableInfo`, a table as it is in the database (read by the dialects);
- ``reflect.py``: :func:`reflect`, from a :class:`TableInfo` to the :class:`Table` that creates it
  (``schema:import``, ``db:export --dialect``);
- ``dialects/``: the SQL of each database, one folder per database.

Guides: ``docs/en/database/schema.md`` (usage), ``docs/en/database/internals.md`` (how it's built).
"""

from __future__ import annotations

from .column import Column, Expression, ForeignKey
from .dialects import Dialect, PostgresDialect, SQLiteDialect
from .inspection import CheckInfo, ColumnInfo, ForeignKeyInfo, IndexInfo, TableInfo
from .reflect import reflect
from .schema import Schema
from .table import Operation, Table

__all__ = [
    "Table",
    "Operation",
    "Column",
    "Expression",
    "ForeignKey",
    "Dialect",
    "PostgresDialect",
    "SQLiteDialect",
    "Schema",
    "TableInfo",
    "ColumnInfo",
    "IndexInfo",
    "ForeignKeyInfo",
    "CheckInfo",
    "reflect",
]
