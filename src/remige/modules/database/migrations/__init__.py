"""Migrations: changes to the database schema, versioned like the code.

Each migration is a file in ``database/migrations/`` (setting ``MIGRATIONS_PATH``)
with a subclass of :class:`Migration`::

    # database/migrations/2026_12_10_153000_create_users_table.py
    class CreateUsersTable(Migration):
        def up(self, db: Connection) -> None:
            with self.schema.create("users") as table:
                table.id()
                table.string("email").unique()

        def down(self, db: Connection) -> None:
            with self.schema.table("users") as table:
                table.drop_if_exists()

``self.schema`` is the schema builder (:mod:`remige.modules.database.schema`): it writes the right
SQL for the database. You can always write the SQL by hand with ``db.execute(...)``.

The file name starts with the date and time, so alphabetical order is the order in which
they run. The migrations that ran are recorded in the ``migrations`` table (setting
``MIGRATIONS_TABLE``), together with their *batch*: all the ones run by the same ``migrate``
form a batch, and ``rollback`` undoes the last batch. Full guide:
``docs/en/database/migrations.md``.

Each migration runs in a transaction: if it fails, its changes are undone and the
following ones don't start. On SQLite and PostgreSQL this holds for ``CREATE``/``ALTER TABLE``
too; on MySQL it doesn't (schema changes aren't transactional).

The package is split into:

- ``migration``: :class:`Migration`, the base class of every file, :class:`MigrationStatus` and
  :class:`MigrationRepository`, the table of the migrations that ran;
- ``migrator``: :class:`Migrator`, which runs them, rolls them back and lists them;
- ``generator``: new files: :class:`MigrationCreator` (``make:migration``, from the templates in
  ``stubs/``) and :class:`MigrationGenerator` (``schema:import``, from tables that already exist).

The schema builder is in :mod:`remige.modules.database.schema`, the commands in
:mod:`remige.modules.database.commands`.
"""

from __future__ import annotations

from .generator import MigrationCreator, MigrationGenerator
from .migration import Migration, MigrationRepository, MigrationStatus
from .migrator import Migrator

__all__ = [
    "Migration",
    "MigrationCreator",
    "MigrationGenerator",
    "MigrationRepository",
    "MigrationStatus",
    "Migrator",
]
