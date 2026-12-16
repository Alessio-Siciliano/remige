"""CLI commands for the seeders, added by :class:`DatabaseProvider`.

.. code-block:: text

    remige make:seeder UsersSeeder         # new file in database/seeders/
    remige make:seeder StatesSeeder --from-table states   # with the rows of the table
    remige db:seed                         # runs DatabaseSeeder
    remige db:seed --class UsersSeeder     # runs one seeder only

They accept ``--path`` to use another folder instead of ``SEEDERS_PATH``. In
production (``APP_ENV=production``) ``db:seed`` asks for confirmation, or ``--force``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ....config import Config
from ....console import Command, production_confirmed
from ..seeders import DEFAULT_SEEDER, SeederRunner


class SeederCommand(Command):
    """Base of the seeder commands: the ``--path`` option."""

    def __init__(self, runner: SeederRunner, config: Config) -> None:
        self.runner = runner
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--path", metavar="FOLDER", help="folder of the seeders (default: SEEDERS_PATH)")

    def handle(self, args: argparse.Namespace) -> int:
        if args.path:
            self.runner.path = Path(args.path)
        return self.run(args)

    def run(self, args: argparse.Namespace) -> int:
        raise NotImplementedError


class SeedCommand(SeederCommand):
    name = "db:seed"
    help = "Fill the database with the seeders (DatabaseSeeder or --class)"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument(
            "--class", dest="seeder", metavar="CLASS", default=DEFAULT_SEEDER, help="the seeder to run"
        )
        parser.add_argument("--force", action="store_true", help="don't ask for confirmation in production")

    def run(self, args: argparse.Namespace) -> int:
        if not args.force and not production_confirmed(self.config):
            print("Command cancelled.")
            return 1
        for name in self.runner.seed(args.seeder):
            print(f"Seeded: {name}")
        return 0


class MakeSeederCommand(SeederCommand):
    name = "make:seeder"
    help = "Create the file of a new seeder"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("name", help="the name of the class, e.g. UsersSeeder")
        parser.add_argument(
            "--from-table",
            action="append",
            dest="tables",
            metavar="TABLE",
            help="with the rows of this table (can be repeated)",
        )
        super().configure(parser)

    def run(self, args: argparse.Namespace) -> int:
        print(f"Created: {self.runner.make(args.name, args.tables)}")
        return 0


SEEDER_COMMANDS: tuple[type[Command], ...] = (SeedCommand, MakeSeederCommand)
