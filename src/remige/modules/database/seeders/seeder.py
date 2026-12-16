"""The base class of seeders: they fill the database with initial or test data."""

from __future__ import annotations

from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING

from ....container import resolve

if TYPE_CHECKING:
    from .runner import SeederRunner

#: the :class:`SeederRunner` that is running the seeders, for :meth:`Seeder.call`.
current_runner: ContextVar[SeederRunner | None] = ContextVar("remige_seeder_runner", default=None)


class Seeder:
    """A seeder: :meth:`run` inserts the data.

    Ask for dependencies in the constructor, like in any service::

        class UsersSeeder(Seeder):
            def __init__(self, db: Connection) -> None:
                self.db = db

            def run(self) -> None:
                self.db.execute("INSERT INTO users (name) VALUES ('Ada')")

    The main seeder, ``DatabaseSeeder``, usually calls the others with :meth:`call`.
    """

    def run(self) -> None:
        """Inserts the data."""
        raise NotImplementedError(f"{type(self).__name__} must implement run().")

    def run_sql_file(self, path: str | Path, dialect: str | None = None) -> int:
        """Runs an SQL file, or all the ``.sql`` files of a folder; returns the statements that ran.

        ``self.run_sql_file("cities.sql")`` runs one file, ``self.run_sql_file("catalog")``
        all the ``.sql`` files of that folder, in name order. A relative path is looked up
        in the seeders folder (``SEEDERS_PATH``) and then in the imports one
        (``IMPORTS_PATH``, default ``database/imports``). Everything runs in the same
        transaction as the other seeders: if something fails, nothing is left behind. With
        ``dialect`` (or the ``-- remige: dialect=...`` header) it stops if a file is for another
        database.
        """
        from .runner import SeederRunner  # imported here: runner imports this module

        runner = current_runner.get() or resolve(SeederRunner)
        return runner.run_sql_file(path, dialect)

    def call(self, *seeders: type[Seeder]) -> None:
        """Runs other seeders, in order, built with their dependencies."""
        runner = current_runner.get()
        for seeder in seeders:
            if runner is None:  # used outside `remige db:seed`, e.g. in a test
                resolve(seeder).run()
            else:
                runner.run_class(seeder)
