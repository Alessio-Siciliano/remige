"""Seeders: classes that fill the database with initial or test data.

Each seeder is a subclass of :class:`Seeder` in ``database/seeders/`` (setting
``SEEDERS_PATH``), with its dependencies in the constructor. ``remige db:seed`` runs
``DatabaseSeeder``, which usually calls the others::

    # database/seeders/database_seeder.py
    from .users_seeder import UsersSeeder

    class DatabaseSeeder(Seeder):
        def run(self) -> None:
            self.call(UsersSeeder)

All the seeders of a ``db:seed`` run in a single transaction: if one fails, nothing is
left behind. Full guide: ``docs/en/database/seeding.md``.

The package is split into:

- ``seeder``: :class:`Seeder`, the base class;
- ``runner``: :class:`SeederRunner`, which finds the seeders, runs them (SQL files too:
  :meth:`Seeder.run_sql_file`) and creates new ones from the templates in ``stubs/``;
- ``generator``: :class:`SeederGenerator`, a seeder with the rows of existing tables
  (``make:seeder Name --from-table table``).

The ``db:seed`` and ``make:seeder`` commands are in :mod:`remige.modules.database.commands`.
"""

from __future__ import annotations

from .generator import SeederGenerator
from .runner import DEFAULT_SEEDER, SeederRunner
from .seeder import Seeder

__all__ = ["DEFAULT_SEEDER", "Seeder", "SeederGenerator", "SeederRunner"]
