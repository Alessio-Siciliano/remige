"""The dialects: they translate a :class:`Table` into the SQL of a database.

The :class:`Table` says *what* you want (an ``email`` column, a string, unique); the dialect
says *how* it's written on a database. Each database has its own folder, with everything
that concerns it:

- ``base.py``: :class:`Dialect`, the base class, with the part shared by every database;
- ``postgres/``: :class:`PostgresDialect` (``dialect.py``, also ``schema:dump`` with
  ``pg_dump``) and reading the tables (``inspection.py``);
- ``sqlite/``: :class:`SQLiteDialect` (``dialect.py``, also ``schema:dump`` and the foreign
  keys suspended during migrations), reading the tables (``inspection.py``) and the
  tools for the changes SQLite doesn't have (``rebuild.py``, ``parser.py``).

For another database: a ``<database>/`` folder with a ``dialect.py`` that holds a
subclass of :class:`Dialect`, registered with ``Schema.register_dialect(...)``.
"""

from __future__ import annotations

from .base import Dialect
from .postgres.dialect import PostgresDialect
from .sqlite.dialect import SQLiteDialect

__all__ = ["Dialect", "PostgresDialect", "SQLiteDialect"]
