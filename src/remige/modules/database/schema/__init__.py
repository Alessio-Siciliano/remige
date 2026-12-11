"""Lo schema builder: tabelle, colonne, indici e vincoli scritti in Python, per ogni database.

Si usa nelle migrazioni (``self.schema``), nei seeder e ovunque serva modificare lo schema::

    with schema.create("users") as table:
        table.id()
        table.string("email").unique()

- ``schema.py``: :class:`Schema`, il punto d'ingresso (``create``, ``table``, letture) e lo
  schema in un file SQL (``schema:dump``, scritto e caricato dal dialetto);
- ``table.py``: :class:`Table`, la tabella che descrivi nel ``with`` (uguale per ogni
  database), e le :class:`Operation` che raccoglie;
- ``column.py``: :class:`Column`, :class:`ForeignKey`, :class:`Expression` (SQL libero) e i
  controlli sui valori scritti nella tabella;
- ``inspection.py``: :class:`TableInfo`, una tabella com'è nel database (letta dai dialetti);
- ``reflect.py``: :func:`reflect`, da una :class:`TableInfo` alla :class:`Table` che la crea
  (``schema:import``, ``db:export --dialect``);
- ``dialects/``: l'SQL di ogni database, una cartella per database.

Guide: ``docs/it/database/schema.md`` (l'uso), ``docs/it/database/internals.md`` (com'è fatto).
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
