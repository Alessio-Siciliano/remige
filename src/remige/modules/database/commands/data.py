"""I comandi ``db:export`` e ``db:import``: schema e dati in SQL (un file o uno per tabella), e ritorno.

Due cartelle, per non mischiare i file: ``db:export`` scrive in ``database/exports``
(``EXPORTS_PATH``), ``db:import`` legge da ``database/imports`` (``IMPORTS_PATH``).

.. code-block:: text

    remige db:export                                    # database/exports/export_<data>_<ora>.sql
    remige db:export backup.sql                         # database/exports/backup.sql
    remige db:export prod.sql --dialect postgresql      # SQL per PostgreSQL, da SQLite
    remige db:export dati.sql --data-only --table stati # solo le righe di una tabella
    remige db:export --per-table                        # database/exports/export_<data>_<ora>/
    remige db:export ./backup.sql                       # con ./ o assoluto: il percorso com'è
    remige db:export -                                  # sullo schermo
    remige db:import                                    # tutti i .sql di database/imports
    remige db:import catalogo                           # tutti i .sql di database/imports/catalogo
    remige db:import clienti.sql [--dialect sqlite] [--force]   # database/imports/clienti.sql

Vedi :mod:`remige.modules.database.data`.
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
    """Base di ``db:export`` e ``db:import``: la connessione e ``--dialect``."""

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
    help = "Scrive schema e dati in SQL (un file, o uno per tabella), per questo database o per un altro"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "file",
            nargs="?",
            help=(
                "file in EXPORTS_PATH (cartella con --per-table); - = schermo; default export_<data>_<ora>"
            ),
        )
        cls.add_dialect_option(parser, "il database per cui scrivere l'SQL (default: questo)")
        parser.add_argument(
            "--table",
            action="append",
            dest="tables",
            metavar="TABELLA",
            help="solo questa tabella (si può ripetere)",
        )
        parser.add_argument(
            "--per-table",
            action="store_true",
            help="un file per tabella (001_teams.sql, ...) in una cartella",
        )
        only = parser.add_mutually_exclusive_group()
        only.add_argument("--schema-only", action="store_true", help="solo le tabelle, senza righe")
        only.add_argument(
            "--data-only", action="store_true", help="solo le righe (per un database già migrato)"
        )

    def handle(self, args: argparse.Namespace) -> int:
        if args.per_table and args.file == "-":
            print("--per-table scrive una cartella: non va con - (lo schermo).", file=sys.stderr)
            return 1
        exporter = DataExporter(
            self.db, self.database.scheme, self.config.get_str("MIGRATIONS_TABLE", "migrations")
        )
        if args.dialect:
            Schema.dialect_class(args.dialect)  # un nome sbagliato si ferma qui, prima di scrivere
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
            print(f"Esportato: {folder} ({_files(len(written))})", file=sys.stderr)
            return 0
        lines = exporter.export(**options)
        if args.file == "-":
            for line in lines:
                print(line)
            return 0
        file = self.files.export_path_of(args.file) if args.file else self.files.export_file()
        self.files.write(file, lines)
        print(f"Esportato: {file}", file=sys.stderr)
        return 0


class DbImportCommand(DataCommand):
    name = "db:import"
    help = "Esegue i file SQL della cartella degli import (o una sottocartella, o un file) in una transazione"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "file",
            nargs="?",
            help="un file .sql o una cartella, in IMPORTS_PATH (default: tutta IMPORTS_PATH)",
        )
        cls.add_dialect_option(parser, "per quale database è scritto il file (default: la sua intestazione)")
        parser.add_argument("--force", action="store_true", help="non chiedere conferma in produzione")

    def handle(self, args: argparse.Namespace) -> int:
        try:
            files = self.files.to_import(args.file)
        except DataTransferError as exc:
            print(exc, file=sys.stderr)
            return 1
        if not args.force and not production_confirmed(self.config):
            print("Comando annullato.")
            return 1
        path = self.files.import_path if args.file is None else self.files.import_path_of(args.file)
        scripts = [(file.name, file.read_text(encoding="utf-8")) for file in files]
        count = DataImporter(self.db, self.database.scheme).run_scripts(scripts, args.dialect, path.name)
        statements = f"{count} {'istruzione' if count == 1 else 'istruzioni'}"
        detail = f"{_files(len(files))}, {statements}" if path.is_dir() else statements
        print(f"Importato: {path} ({detail})")
        return 0


def _files(count: int) -> str:
    return f"{count} file"  # "file" è uguale al singolare e al plurale


DATA_COMMANDS: tuple[type[Command], ...] = (DbExportCommand, DbImportCommand)
