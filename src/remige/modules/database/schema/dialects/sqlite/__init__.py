"""SQLite (3.35 or later): everything the schema builder needs on SQLite.

- ``dialect.py``: :class:`SQLiteDialect`, SQLite's SQL, ``schema:dump`` and
  :func:`foreign_keys_suspended` (the foreign keys suspended during a migration);
- ``rebuild.py``: :class:`TableRebuilder`, for the changes SQLite can't make with ``ALTER TABLE``;
- ``parser.py``: reads the text of a ``CREATE TABLE``, for the rebuild.
"""

from .dialect import SQLiteDialect, foreign_keys_suspended

__all__ = ["SQLiteDialect", "foreign_keys_suspended"]
