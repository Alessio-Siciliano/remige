"""The ``db:export`` and ``db:import`` commands: schema and data as SQL (one file or one per table), and back.

Two folders, so the files don't get mixed up: ``db:export`` writes to ``database/exports``
(``EXPORTS_PATH``), ``db:import`` reads from ``database/imports`` (``IMPORTS_PATH``).

.. code-block:: text

    remige db:export                                    # database/exports/export_<date>_<time>.sql
    remige db:export backup.sql                         # database/exports/backup.sql
    remige db:export prod.sql --dialect postgresql      # SQL for PostgreSQL, from SQLite
    remige db:export data.sql --data-only --table states   # only the rows of one table
    remige db:export --per-table                        # database/exports/export_<date>_<time>/
    remige db:export ./backup.sql                       # with ./ or absolute: the path as it is
    remige db:export -                                  # on the screen
    remige db:import                                    # every .sql in database/imports
    remige db:import catalog                            # every .sql in database/imports/catalog
    remige db:import customers.sql [--dialect sqlite] [--force]   # database/imports/customers.sql

See :mod:`remige.modules.database.data`.
"""

from __future__ import annotations

import argparse
import sys

from ....config import Config
from ....console import Command, production_confirmed
from ....exceptions import DataTransferError
from ..connection import Connection
from ..data import DataExporter, DataImporter, SqlFiles
from ..database import Database
from ..schema import Schema


class DataCommand(Command):
    """Base of ``db:export`` and ``db:import``: the connection and ``--dialect``."""

    def __init__(self, db: Connection, database: Database, config: Config) -> None:
        self.db = db
        self.database = database
        self.config = config
        self.files = SqlFiles(config)

    @staticmethod
    def add_dialect_option(parser: argparse.ArgumentParser, help: str) -> None:
        names = ", ".join(sorted(Schema.dialects))
        parser.add_argument("--dialect", metavar="DATABASE", help=f"{help} ({names})")


class DbExportCommand(DataCommand):
    name = "db:export"
    help = "Write schema and data as SQL (one file, or one per table), for this database or another one"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "file",
            nargs="?",
            help=(
                "file in EXPORTS_PATH (a folder with --per-table); - = screen; default export_<date>_<time>"
            ),
        )
        cls.add_dialect_option(parser, "the database to write the SQL for (default: this one)")
        parser.add_argument(
            "--table",
            action="append",
            dest="tables",
            metavar="TABLE",
            help="only this table (can be repeated)",
        )
        parser.add_argument(
            "--per-table",
            action="store_true",
            help="one file per table (001_teams.sql, ...) in a folder",
        )
        parser.add_argument("--overwrite", action="store_true", help="replace the file if it already exists")
        only = parser.add_mutually_exclusive_group()
        only.add_argument("--schema-only", action="store_true", help="only the tables, without rows")
        only.add_argument(
            "--data-only", action="store_true", help="only the rows (for a database already migrated)"
        )

    def handle(self, args: argparse.Namespace) -> int:
        if args.per_table and args.file == "-":
            print(
                "Error: --per-table writes a folder, so it can't be used with - (the screen).",
                file=sys.stderr,
            )
            return 1
        if args.per_table and args.overwrite:
            print(
                "Error: --overwrite replaces a file; --per-table never replaces a folder: "
                "choose another name.",
                file=sys.stderr,
            )
            return 1
        exporter = DataExporter(
            self.db, self.database.scheme, self.config.get_str("MIGRATIONS_TABLE", "migrations")
        )
        if args.dialect:
            Schema.dialect_class(args.dialect)  # a wrong name stops here, before writing
        options = {
            "dialect": args.dialect,
            "tables": args.tables,
            "schema": not args.data_only,
            "data": not args.schema_only,
        }
        if args.per_table:
            named = args.file is not None
            folder = self.files.export_path_of(args.file) if named else self.files.export_file(folder=True)
            written = self.files.write_folder(folder, exporter.export_files(**options))
            print(f"Exported: {folder} ({_files(len(written))})", file=sys.stderr)
            return 0
        lines = exporter.export(**options)
        if args.file == "-":
            for line in lines:
                print(line)
            return 0
        file = self.files.export_path_of(args.file) if args.file else self.files.export_file()
        self.files.write(file, lines, overwrite=args.overwrite)
        print(f"Exported: {file}", file=sys.stderr)
        return 0


class DbImportCommand(DataCommand):
    name = "db:import"
    help = "Run the SQL files of the imports folder (or a subfolder, or one file) in one transaction"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "file",
            nargs="?",
            help="a .sql file or a folder, in IMPORTS_PATH (default: all of IMPORTS_PATH)",
        )
        cls.add_dialect_option(parser, "the database the file is written for (default: its header)")
        parser.add_argument("--force", action="store_true", help="don't ask for confirmation in production")

    def handle(self, args: argparse.Namespace) -> int:
        try:
            files = self.files.to_import(args.file)
        except DataTransferError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if not args.force and not production_confirmed(self.config):
            print("Command cancelled.")
            return 1
        path = self.files.import_path if args.file is None else self.files.import_path_of(args.file)
        scripts = [(file.name, file.read_text(encoding="utf-8")) for file in files]
        count = DataImporter(self.db, self.database.scheme).run_scripts(scripts, args.dialect, path.name)
        statements = f"{count} {'statement' if count == 1 else 'statements'}"
        detail = f"{_files(len(files))}, {statements}" if path.is_dir() else statements
        print(f"Imported: {path} ({detail})")
        return 0


def _files(count: int) -> str:
    return f"{count} {'file' if count == 1 else 'files'}"


DATA_COMMANDS: tuple[type[Command], ...] = (DbExportCommand, DbImportCommand)
