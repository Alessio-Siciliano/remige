"""The base class of migrations, their status and the table that records them.

- :class:`Migration`: the base class of every migration file;
- :class:`MigrationStatus`: the status of a migration (``migrate:status``);
- :class:`MigrationRepository`: the table of the migrations that ran (setting
  ``MIGRATIONS_TABLE``, default ``migrations``), one row per migration with its *batch*.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ....exceptions import MigrationError
from ..connection import Connection
from ..schema import Schema


class Migration:
    """A change to the database schema, with the way to undo it.

    In ``up``/``down`` you write the SQL with ``db.execute(...)`` or use the schema builder,
    :attr:`schema`: ``with self.schema.create("users") as table: ...``.
    """

    _schema: Schema | None = None

    @property
    def schema(self) -> Schema:
        """The schema builder, on the same connection as ``db``. The :class:`Migrator` sets it."""
        if self._schema is None:
            raise MigrationError(
                f"{type(self).__name__}.schema is only available when the Migrator runs the migration "
                "(remige migrate)."
            )
        return self._schema

    @schema.setter
    def schema(self, schema: Schema) -> None:
        self._schema = schema

    def up(self, db: Connection) -> None:
        """Applies the change (e.g. ``CREATE TABLE``)."""
        raise NotImplementedError(f"{type(self).__name__} must implement up().")

    def down(self, db: Connection) -> None:
        """Undoes the change made by :meth:`up` (e.g. ``DROP TABLE``)."""
        raise NotImplementedError(f"{type(self).__name__} can't be rolled back: down() is missing.")


@dataclass(frozen=True)
class MigrationStatus:
    """The status of a migration: ran (with its batch) or pending."""

    name: str
    batch: int | None

    @property
    def ran(self) -> bool:
        return self.batch is not None


#: the names of the table and of the migrations end up in the SQL: only letters, digits and "_".
NAME = re.compile(r"[A-Za-z0-9_]+")


class MigrationRepository:
    """Reads and writes the migrations table."""

    def __init__(self, db: Connection, scheme: str, table: str) -> None:
        if not NAME.fullmatch(table):
            raise MigrationError(f"Invalid MIGRATIONS_TABLE '{table}': use only letters, digits and '_'.")
        self.db = db
        self.scheme = scheme
        self.table = table

    def exists(self) -> bool:
        """``True`` if the table exists. Writes nothing to the database."""
        if self.scheme in Schema.dialects:
            return Schema(self.db, self.scheme).has_table(self.table)
        query = f"SELECT count(*) FROM information_schema.tables WHERE table_name = '{self.table}'"
        return bool(self.db.fetch_value(query))

    def ran(self) -> dict[str, int]:
        """The migrations that ran: ``{name: batch}``, in the order they ran."""
        if not self.exists():
            return {}
        rows = self.db.fetch_all(f"SELECT migration, batch FROM {self.table} ORDER BY batch, migration")
        return {row["migration"]: row["batch"] for row in rows}

    def create(self) -> None:
        """Creates the table, if it isn't there."""
        self.db.execute(self.create_sql())
        self.db.commit()

    def create_sql(self) -> str:
        """The ``CREATE TABLE IF NOT EXISTS`` of the table (also in the ``--pretend --output`` files)."""
        return (
            f"CREATE TABLE IF NOT EXISTS {self.table} "
            "(migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL)"
        )

    def log_sql(self, name: str, batch: int) -> str:
        """The SQL that records a migration that ran (in its own transaction)."""
        return f"INSERT INTO {self.table} (migration, batch) VALUES ('{name}', {batch})"

    def delete_sql(self, name: str) -> str:
        """The SQL that deletes a rolled-back migration."""
        return f"DELETE FROM {self.table} WHERE migration = '{name}'"
