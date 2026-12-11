"""I comandi delle migrazioni e dello schema, aggiunti da :class:`DatabaseProvider`.

.. code-block:: text

    remige make:migration create_users_table     # nuovo file in database/migrations/
    remige migrate [--step] [--pretend] [--seed] # esegue le migrazioni in sospeso
    remige migrate --pretend --output install.sql [--dialect postgresql]  # in database/exports/
    remige migrate:status                        # cosa è stato eseguito e cosa no
    remige migrate:rollback [--step N] [--pretend] [--output FILE]  # annulla l'ultimo batch
    remige migrate:reset                         # annulla tutto
    remige migrate:refresh [--step N] [--seed]   # annulla e riesegue
    remige migrate:fresh [--seed]                # elimina tutte le tabelle e riesegue
    remige schema:dump [--prune]                 # database/schema/<database>-schema.sql
    remige schema:import [--table T] [--name N]  # una migrazione dalle tabelle che esistono già
    remige schema:import --file legacy.sql [--dialect sqlite]   # da database/imports/legacy.sql

Il file di ``--output`` è relativo a ``EXPORTS_PATH`` (default ``database/exports``),
se non inizia con ``./`` o ``../`` e non è assoluto. Tutti accettano ``--path`` per usare
un'altra cartella al posto di ``MIGRATIONS_PATH``.
In produzione (``APP_ENV=production``) i comandi che modificano il database chiedono
conferma, oppure ``--force``.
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
    """Base dei comandi delle migrazioni: ``--path`` e, se modifica il database, ``--force``."""

    #: ``True`` per i comandi che modificano il database (chiedono conferma in produzione).
    destructive = True

    def __init__(self, migrator: Migrator, config: Config, seeders: SeederRunner) -> None:
        self.migrator = migrator
        self.config = config
        self.seeders = seeders

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--path", metavar="CARTELLA", help="cartella delle migrazioni (default: MIGRATIONS_PATH)"
        )
        if cls.destructive:
            parser.add_argument("--force", action="store_true", help="non chiedere conferma in produzione")

    def handle(self, args: argparse.Namespace) -> int:
        if args.path:
            self.migrator.path = Path(args.path)
        pretend = getattr(args, "pretend", False)  # una prova non modifica nulla: niente conferma
        if self.destructive and not args.force and not pretend and not production_confirmed(self.config):
            print("Comando annullato.")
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
        """Stampa l'SQL di ``--pretend``, migrazione per migrazione."""
        if not queries:
            print(empty)
        for name, sql in queries:
            print(name)
            for query in sql or ["-- nessuna query"]:
                print("  " + query.replace("\n", "\n  "))

    def seed_if_asked(self, args: argparse.Namespace) -> None:
        """Con ``--seed``, dopo le migrazioni esegue ``DatabaseSeeder``."""
        if getattr(args, "seed", False):
            self.report(self.seeders.seed(), "Seeder eseguito", "Nessun seeder eseguito.")

    @staticmethod
    def add_pretend_options(parser: argparse.ArgumentParser, dialect: bool) -> None:
        parser.add_argument("--pretend", action="store_true", help="mostra l'SQL senza eseguirlo")
        parser.add_argument(
            "--output", metavar="FILE", help="con --pretend: scrive l'SQL in questo file, pronto da eseguire"
        )
        if dialect:
            parser.add_argument(
                "--dialect",
                metavar="DATABASE",
                help="con --pretend: l'SQL per un altro database (sqlite, postgresql), da zero",
            )

    def write_script(self, file: str, content: str) -> None:
        """Scrive l'SQL di ``--output``: un percorso relativo va in ``EXPORTS_PATH``."""
        files = SqlFiles(self.config)
        path = files.export_path_of(file)
        files.write(path, content.splitlines())
        print(f"SQL scritto: {path}")

    @staticmethod
    def add_seed_option(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--seed", action="store_true", help="poi esegue i seeder (DatabaseSeeder)")


class MakeMigrationCommand(MigrationCommand):
    name = "make:migration"
    help = "Crea il file di una nuova migrazione"
    destructive = False

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("nome", help="cosa fa la migrazione, es. create_users_table")
        super().configure(parser)

    def run(self, args: argparse.Namespace) -> int:
        print(f"Creata: {self.migrator.make(args.nome)}")
        return 0


class MigrateCommand(MigrationCommand):
    name = "migrate"
    help = "Esegue le migrazioni in sospeso"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument("--step", action="store_true", help="un batch per ogni migrazione")
        cls.add_pretend_options(parser, dialect=True)
        cls.add_seed_option(parser)

    def run(self, args: argparse.Namespace) -> int:
        if (args.output or args.dialect) and not args.pretend:
            print("--output e --dialect vanno con --pretend.")
            return 1
        if args.output:
            self.write_script(args.output, self.migrator.migrate_script(args.dialect))
            return 0
        if args.pretend:
            self.report_sql(self.migrator.pretend_migrate(args.dialect), "Nessuna migrazione da eseguire.")
            return 0
        eseguite = self.migrator.migrate(step=args.step)
        if self.migrator.loaded_schema is not None:
            print(f"Schema caricato: {self.migrator.loaded_schema}")
        self.report(eseguite, "Eseguita", "Nessuna migrazione da eseguire.")
        self.seed_if_asked(args)
        return 0


class MigrateStatusCommand(MigrationCommand):
    name = "migrate:status"
    help = "Mostra quali migrazioni sono state eseguite"
    destructive = False

    def run(self, args: argparse.Namespace) -> int:
        stati = self.migrator.status()
        if not stati:
            print(f"Nessuna migrazione in {self.migrator.path}.")
        for stato in stati:
            colonna = f"batch {stato.batch}" if stato.ran else "in sospeso"
            print(f"{colonna:<12} {stato.name}")
        return 0


class MigrateRollbackCommand(MigrationCommand):
    name = "migrate:rollback"
    help = "Annulla l'ultimo batch di migrazioni (o le ultime N con --step)"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument("--step", type=int, metavar="N", help="quante migrazioni annullare")
        cls.add_pretend_options(parser, dialect=False)

    def run(self, args: argparse.Namespace) -> int:
        if args.output and not args.pretend:
            print("--output va con --pretend.")
            return 1
        if args.output:
            self.write_script(args.output, self.migrator.rollback_script(args.step))
            return 0
        if args.pretend:
            self.report_sql(self.migrator.pretend_rollback(args.step), "Nessuna migrazione da annullare.")
            return 0
        self.report(self.migrator.rollback(args.step), "Annullata", "Nessuna migrazione da annullare.")
        return 0


class MigrateResetCommand(MigrationCommand):
    name = "migrate:reset"
    help = "Annulla tutte le migrazioni"

    def run(self, args: argparse.Namespace) -> int:
        self.report(self.migrator.reset(), "Annullata", "Nessuna migrazione da annullare.")
        return 0


class MigrateRefreshCommand(MigrationCommand):
    name = "migrate:refresh"
    help = "Annulla le migrazioni (tutte o le ultime N con --step) e le riesegue"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument("--step", type=int, metavar="N", help="quante migrazioni annullare e rieseguire")
        cls.add_seed_option(parser)

    def run(self, args: argparse.Namespace) -> int:
        annullate, eseguite = self.migrator.refresh(args.step)
        self.report(annullate, "Annullata", "Nessuna migrazione da annullare.")
        self.report(eseguite, "Eseguita", "Nessuna migrazione da eseguire.")
        self.seed_if_asked(args)
        return 0


class MigrateFreshCommand(MigrationCommand):
    name = "migrate:fresh"
    help = "Elimina tutte le tabelle e riesegue le migrazioni"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        cls.add_seed_option(parser)

    def run(self, args: argparse.Namespace) -> int:
        tabelle, eseguite = self.migrator.fresh()
        print(f"Tabelle eliminate: {len(tabelle)}")
        if self.migrator.loaded_schema is not None:
            print(f"Schema caricato: {self.migrator.loaded_schema}")
        self.report(eseguite, "Eseguita", "Nessuna migrazione da eseguire.")
        self.seed_if_asked(args)
        return 0


class SchemaDumpCommand(MigrationCommand):
    name = "schema:dump"
    help = "Salva lo schema del database in database/schema/ (con --prune cancella le migrazioni)"
    destructive = False  # legge il database, non lo modifica

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument(
            "--prune", action="store_true", help="cancella i file delle migrazioni ora contenute nello schema"
        )

    def run(self, args: argparse.Namespace) -> int:
        file, cancellate = self.migrator.dump(prune=args.prune)
        print(f"Schema salvato: {file}")
        if args.prune:
            self.report(cancellate, "Cancellata", "Nessuna migrazione cancellata.")
        return 0


class SchemaImportCommand(MigrationCommand):
    name = "schema:import"
    help = "Scrive una migrazione dalle tabelle del database (o di un file SQL con --file)"
    destructive = False  # scrive solo il file e, se legge dal database, la riga della migrazione

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument(
            "--table",
            action="append",
            dest="tables",
            metavar="TABELLA",
            help="solo questa tabella (si può ripetere)",
        )
        parser.add_argument(
            "--file", metavar="FILE", help="legge le tabelle da questo file SQL (relativo a IMPORTS_PATH)"
        )
        parser.add_argument(
            "--dialect",
            metavar="DATABASE",
            help="per quale database è scritto --file (default: la sua intestazione o questo)",
        )
        parser.add_argument(
            "--name", metavar="NOME", default="import_schema", help="il nome della migrazione"
        )

    def run(self, args: argparse.Namespace) -> int:
        if args.dialect and not args.file:
            print("--dialect va con --file.")
            return 1
        file = SqlFiles(self.config).import_path_of(args.file) if args.file else None
        if file is not None and not file.is_file():
            print(f"Il file '{file}' non esiste.")
            return 1
        path, tables, recorded = self.migrator.generate(args.name, args.tables, file, args.dialect)
        print(f"Creata: {path} (tabelle: {', '.join(tables)})")
        if recorded:
            print("Registrata come già eseguita: le tabelle ci sono già.")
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
