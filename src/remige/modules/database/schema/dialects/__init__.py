"""I dialetti: traducono una :class:`Table` nell'SQL di un database.

La :class:`Table` dice *cosa* si vuole (una colonna ``email``, stringa, unica); il dialetto
dice *come* si scrive su un database. Ogni database ha la sua cartella, con dentro tutto ciò
che lo riguarda:

- ``base.py``: :class:`Dialect`, la classe base, con la parte comune a tutti i database;
- ``postgres/``: :class:`PostgresDialect` (``dialect.py``, anche ``schema:dump`` con
  ``pg_dump``) e la lettura delle tabelle (``inspection.py``);
- ``sqlite/``: :class:`SQLiteDialect` (``dialect.py``, anche ``schema:dump`` e le chiavi
  esterne sospese durante le migrazioni), la lettura delle tabelle (``inspection.py``) e gli
  strumenti per le modifiche che SQLite non ha (``rebuild.py``, ``parser.py``).

Per un altro database: una cartella ``<database>/`` con un ``dialect.py`` che contiene una
sottoclasse di :class:`Dialect`, registrata con ``Schema.register_dialect(...)``.
"""

from __future__ import annotations

from .base import Dialect
from .postgres.dialect import PostgresDialect
from .sqlite.dialect import SQLiteDialect

__all__ = ["Dialect", "PostgresDialect", "SQLiteDialect"]
