"""The migration and schema commands, added by :class:`DatabaseProvider`.

.. code-block:: text

    remige make:migration create_users_table     # new file in database/migrations/
    remige migrate [--step] [--pretend] [--seed] # runs the pending migrations
    remige migrate --pretend --output install.sql [--dialect postgresql]  # in storage/exports/
    remige migrate:status                        # what has run and what hasn't
    remige migrate:rollback [--step N] [--pretend] [--output FILE]  # rolls back the last batch
    remige migrate:reset                         # rolls back everything
    remige migrate:refresh [--step N] [--seed]   # rolls back and runs again
    remige migrate:fresh [--seed]                # drops all the tables and runs again
    remige schema:dump [--prune]                 # database/schema/<database>-schema.sql
    remige schema:import [--table T] [--name N]  # a migration from the tables that already exist
    remige schema:import --file legacy.sql [--dialect sqlite]   # from database/imports/legacy.sql

The ``--output`` file is relative to ``EXPORTS_PATH`` (default ``exports`` in ``STORAGE_ROOT``),
unless it starts with ``./`` or ``../`` or is absolute. They all accept ``--path`` to use
another folder instead of ``MIGRATIONS_PATH``.
In production (``APP_ENV=production``) the commands that change the database ask for
confirmation, or ``--force``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ....config import Config
from ....console import Command, production_confirmed
from ..data import SqlFiles
from ..migrations import Migrator
from ..seeders import SeederRunner


class MigrationCommand(Command):
    """Base of the migration commands: ``--path`` and, if it changes the database, ``--force``."""

    #: ``True`` for the commands that change the database (they ask for confirmation in production).
    destructive = True

    def __init__(self, migrator: Migrator, config: Config, seeders: SeederRunner) -> None:
        self.migrator = migrator
        self.config = config
        self.seeders = seeders

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--path", metavar="FOLDER", help="folder of the migrations (default: MIGRATIONS_PATH)"
        )
        if cls.destructive:
            parser.add_argument(
                "--force", action="store_true", help="don't ask for confirmation in production"
            )

    def handle(self, args: argparse.Namespace) -> int:
        if args.path:
            self.migrator.path = Path(args.path)
        pretend = getattr(args, "pretend", False)  # a dry run changes nothing: no confirmation
        if self.destructive and not args.force and not pretend and not production_confirmed(self.config):
            print("Command cancelled.")
            return 1
        return self.run(args)

    def run(self, args: argparse.Namespace) -> int:
        raise NotImplementedError

    @staticmethod
    def report(names: list[str], verb: str, empty: str) -> None:
        if not names:
            print(empty)
        for name in names:
            print(f"{verb}: {name}")

    @staticmethod
    def report_sql(queries: list[tuple[str, list[str]]], empty: str) -> None:
        """Prints the SQL of ``--pretend``, migration by migration."""
        if not queries:
            print(empty)
        for name, sql in queries:
            print(name)
            for query in sql or ["-- no queries"]:
                print("  " + query.replace("\n", "\n  "))

    def seed_if_asked(self, args: argparse.Namespace) -> None:
        """With ``--seed``, runs ``DatabaseSeeder`` after the migrations."""
        if getattr(args, "seed", False):
            self.report(self.seeders.seed(), "Seeded", "No seeders to run.")

    @staticmethod
    def add_pretend_options(parser: argparse.ArgumentParser, dialect: bool) -> None:
        parser.add_argument("--pretend", action="store_true", help="show the SQL without running it")
        parser.add_argument(
            "--output", metavar="FILE", help="with --pretend: write the SQL to this file, ready to run"
        )
        if dialect:
            parser.add_argument(
                "--dialect",
                metavar="DATABASE",
                help="with --pretend: the SQL for another database (sqlite, postgresql), from scratch",
            )

    def write_script(self, file: str, content: str) -> None:
        """Writes the SQL of ``--output``: a relative path goes in ``EXPORTS_PATH``."""
        files = SqlFiles(self.config)
        path = files.export_path_of(file)
        files.write(path, content.splitlines(), overwrite=True)  # the script of --pretend, generated again
        print(f"SQL written: {path}")

    @staticmethod
    def add_seed_option(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--seed", action="store_true", help="then run the seeders (DatabaseSeeder)")


class MakeMigrationCommand(MigrationCommand):
    name = "make:migration"
    help = "Create the file of a new migration"
    destructive = False

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("name", help="what the migration does, e.g. create_users_table")
        super().configure(parser)

    def run(self, args: argparse.Namespace) -> int:
        print(f"Created: {self.migrator.make(args.name)}")
        return 0


class MigrateCommand(MigrationCommand):
    name = "migrate"
    help = "Run the pending migrations"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument("--step", action="store_true", help="one batch for each migration")
        cls.add_pretend_options(parser, dialect=True)
        cls.add_seed_option(parser)

    def run(self, args: argparse.Namespace) -> int:
        if (args.output or args.dialect) and not args.pretend:
            print("Error: --output and --dialect only work with --pretend.")
            return 1
        if args.output:
            self.write_script(args.output, self.migrator.migrate_script(args.dialect))
            return 0
        if args.pretend:
            self.report_sql(self.migrator.pretend_migrate(args.dialect), "Nothing to migrate.")
            return 0
        ran = self.migrator.migrate(step=args.step)
        if self.migrator.loaded_schema is not None:
            print(f"Schema loaded: {self.migrator.loaded_schema}")
        self.report(ran, "Migrated", "Nothing to migrate.")
        self.seed_if_asked(args)
        return 0


class MigrateStatusCommand(MigrationCommand):
    name = "migrate:status"
    help = "Show which migrations have run"
    destructive = False

    def run(self, args: argparse.Namespace) -> int:
        statuses = self.migrator.status()
        if not statuses:
            print(f"No migrations in {self.migrator.path}.")
        for status in statuses:
            column = f"batch {status.batch}" if status.ran else "pending"
            print(f"{column:<12} {status.name}")
        return 0


class MigrateRollbackCommand(MigrationCommand):
    name = "migrate:rollback"
    help = "Roll back the last batch of migrations (or the last N with --step)"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument("--step", type=int, metavar="N", help="how many migrations to roll back")
        cls.add_pretend_options(parser, dialect=False)

    def run(self, args: argparse.Namespace) -> int:
        if args.output and not args.pretend:
            print("Error: --output only works with --pretend.")
            return 1
        if args.output:
            self.write_script(args.output, self.migrator.rollback_script(args.step))
            return 0
        if args.pretend:
            self.report_sql(self.migrator.pretend_rollback(args.step), "Nothing to roll back.")
            return 0
        self.report(self.migrator.rollback(args.step), "Rolled back", "Nothing to roll back.")
        return 0


class MigrateResetCommand(MigrationCommand):
    name = "migrate:reset"
    help = "Roll back all the migrations"

    def run(self, args: argparse.Namespace) -> int:
        self.report(self.migrator.reset(), "Rolled back", "Nothing to roll back.")
        return 0


class MigrateRefreshCommand(MigrationCommand):
    name = "migrate:refresh"
    help = "Roll back the migrations (all, or the last N with --step) and run them again"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument(
            "--step", type=int, metavar="N", help="how many migrations to roll back and run again"
        )
        cls.add_seed_option(parser)

    def run(self, args: argparse.Namespace) -> int:
        rolled_back, ran = self.migrator.refresh(args.step)
        self.report(rolled_back, "Rolled back", "Nothing to roll back.")
        self.report(ran, "Migrated", "Nothing to migrate.")
        self.seed_if_asked(args)
        return 0


class MigrateFreshCommand(MigrationCommand):
    name = "migrate:fresh"
    help = "Drop all the tables and run the migrations again"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        cls.add_seed_option(parser)

    def run(self, args: argparse.Namespace) -> int:
        tables, ran = self.migrator.fresh()
        print(f"Tables dropped: {len(tables)}")
        if self.migrator.loaded_schema is not None:
            print(f"Schema loaded: {self.migrator.loaded_schema}")
        self.report(ran, "Migrated", "Nothing to migrate.")
        self.seed_if_asked(args)
        return 0


class SchemaDumpCommand(MigrationCommand):
    name = "schema:dump"
    help = "Save the database schema in database/schema/ (with --prune, delete the migrations)"
    destructive = False  # it reads the database, it doesn't change it

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument(
            "--prune",
            action="store_true",
            help="delete the files of the migrations now contained in the schema",
        )

    def run(self, args: argparse.Namespace) -> int:
        file, deleted = self.migrator.dump(prune=args.prune)
        print(f"Schema saved: {file}")
        if args.prune:
            self.report(deleted, "Deleted", "No migrations deleted.")
        return 0


class SchemaImportCommand(MigrationCommand):
    name = "schema:import"
    help = "Write a migration from the tables of the database (or of an SQL file with --file)"
    destructive = False  # it only writes the file and, if it reads from the database, the migration row

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument(
            "--table",
            action="append",
            dest="tables",
            metavar="TABLE",
            help="only this table (can be repeated)",
        )
        parser.add_argument(
            "--file", metavar="FILE", help="read the tables from this SQL file (relative to IMPORTS_PATH)"
        )
        parser.add_argument(
            "--dialect",
            metavar="DATABASE",
            help="the database --file is written for (default: its header, or this one)",
        )
        parser.add_argument(
            "--name", metavar="NAME", default="import_schema", help="the name of the migration"
        )

    def run(self, args: argparse.Namespace) -> int:
        if args.dialect and not args.file:
            print("Error: --dialect only works with --file.")
            return 1
        file = SqlFiles(self.config).import_path_of(args.file) if args.file else None
        if file is not None and not file.is_file():
            print(f"Error: The file '{file}' doesn't exist.")
            return 1
        path, tables, recorded = self.migrator.generate(args.name, args.tables, file, args.dialect)
        print(f"Created: {path} (tables: {', '.join(tables)})")
        if recorded:
            print("Recorded as already run: the tables are already there.")
        return 0


MIGRATION_COMMANDS: tuple[type[Command], ...] = (
    MakeMigrationCommand,
    MigrateCommand,
    MigrateStatusCommand,
    MigrateRollbackCommand,
    MigrateResetCommand,
    MigrateRefreshCommand,
    MigrateFreshCommand,
    SchemaDumpCommand,
    SchemaImportCommand,
)
