"""Comandi CLI per i seeder, aggiunti da :class:`DatabaseProvider`.

.. code-block:: text

    remige make:seeder UtentiSeeder        # nuovo file in database/seeders/
    remige make:seeder StatiSeeder --from-table stati   # con le righe della tabella
    remige db:seed                         # esegue DatabaseSeeder
    remige db:seed --class UtentiSeeder    # esegue un seeder solo

Accettano ``--path`` per usare un'altra cartella al posto di ``SEEDERS_PATH``. In
produzione (``APP_ENV=production``) ``db:seed`` chiede conferma, oppure ``--force``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ....config import Config
from ....console import Command, production_confirmed
from ..seeders import DEFAULT_SEEDER, SeederRunner


class SeederCommand(Command):
    """Base dei comandi dei seeder: l'opzione ``--path``."""

    def __init__(self, runner: SeederRunner, config: Config) -> None:
        self.runner = runner
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--path", metavar="CARTELLA", help="cartella dei seeder (default: SEEDERS_PATH)")

    def handle(self, args: argparse.Namespace) -> int:
        if args.path:
            self.runner.path = Path(args.path)
        return self.run(args)

    def run(self, args: argparse.Namespace) -> int:
        raise NotImplementedError


class SeedCommand(SeederCommand):
    name = "db:seed"
    help = "Riempie il database con i seeder (DatabaseSeeder o --class)"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        super().configure(parser)
        parser.add_argument(
            "--class", dest="seeder", metavar="CLASSE", default=DEFAULT_SEEDER, help="il seeder da eseguire"
        )
        parser.add_argument("--force", action="store_true", help="non chiedere conferma in produzione")

    def run(self, args: argparse.Namespace) -> int:
        if not args.force and not production_confirmed(self.config):
            print("Comando annullato.")
            return 1
        for name in self.runner.seed(args.seeder):
            print(f"Seeder eseguito: {name}")
        return 0


class MakeSeederCommand(SeederCommand):
    name = "make:seeder"
    help = "Crea il file di un nuovo seeder"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("nome", help="il nome della classe, es. UtentiSeeder")
        parser.add_argument(
            "--from-table",
            action="append",
            dest="tables",
            metavar="TABELLA",
            help="con le righe di questa tabella (si può ripetere)",
        )
        super().configure(parser)

    def run(self, args: argparse.Namespace) -> int:
        print(f"Creato: {self.runner.make(args.nome, args.tables)}")
        return 0


SEEDER_COMMANDS: tuple[type[Command], ...] = (SeedCommand, MakeSeederCommand)
