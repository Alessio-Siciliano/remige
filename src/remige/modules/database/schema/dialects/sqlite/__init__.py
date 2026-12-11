"""SQLite (3.35 o successivo): tutto quello che serve allo schema builder su SQLite.

- ``dialect.py``: :class:`SQLiteDialect`, l'SQL di SQLite, ``schema:dump`` e
  :func:`foreign_keys_suspended` (le chiavi esterne sospese durante una migrazione);
- ``rebuild.py``: :class:`TableRebuilder`, per le modifiche che SQLite non sa fare con ``ALTER TABLE``;
- ``parser.py``: legge il testo di una ``CREATE TABLE``, per la ricostruzione.
"""

from .dialect import SQLiteDialect, foreign_keys_suspended

__all__ = ["SQLiteDialect", "foreign_keys_suspended"]
