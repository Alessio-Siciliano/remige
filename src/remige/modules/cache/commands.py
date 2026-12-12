"""I comandi della cache: ``cache:table``, ``cache:clear`` e ``cache:prune``."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from ...config import Config
from ...console import Command, production_confirmed
from ..database.migrations import MigrationCreator
from .base import Cache, CacheError
from .memory import MemoryCache

STUBS = Path(__file__).parent / "stubs"

_MEMORY = (
    "CACHE_DRIVER=memory: la cache vive nella memoria di ogni processo dell'applicazione, "
    "non è raggiungibile da questo comando. Si svuota da sola quando il processo si riavvia."
)


class CacheTableCommand(Command):
    name = "cache:table"
    help = "Crea la migrazione della tabella della cache (CACHE_DRIVER=database)"

    def __init__(self, config: Config) -> None:
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--path", metavar="CARTELLA", help="cartella delle migrazioni (default: MIGRATIONS_PATH)"
        )

    def handle(self, args: argparse.Namespace) -> int:
        path = (
            Path(args.path) if args.path else self.config.get_path("MIGRATIONS_PATH", "database/migrations")
        )
        stub = self.config.get_path("STUBS_PATH", "stubs") / "cache.table.stub"
        template = (stub if stub.is_file() else STUBS / "cache.table.stub").read_text(encoding="utf-8")
        values = {"table": self.config.get_str("CACHE_TABLE", "cache")}
        content = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: values[m[1]], template)
        file = MigrationCreator(path).write("create_cache_table", content)
        print(f"Creato: {file}")
        print("Ora: remige migrate")
        return 0


class CacheClearCommand(Command):
    name = "cache:clear"
    help = "Svuota la cache (tutte le chiavi, anche quelle non scadute)"

    def __init__(self, cache: Cache, config: Config) -> None:
        self.cache = cache
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--force", action="store_true", help="in produzione, non chiede conferma")

    def handle(self, args: argparse.Namespace) -> int:
        if isinstance(self.cache, MemoryCache):
            print(_MEMORY)
            return 0
        if not args.force and not production_confirmed(self.config):
            print("Non ho cancellato niente.")
            return 1
        try:
            self.cache.clear()
        except CacheError as exc:
            print(exc)
            return 1
        print("Cache svuotata.")
        return 0


class CachePruneCommand(Command):
    name = "cache:prune"
    help = "Cancella dalla tabella della cache le chiavi scadute"

    def __init__(self, cache: Cache) -> None:
        self.cache = cache

    def handle(self, args: argparse.Namespace) -> int:
        if isinstance(self.cache, MemoryCache):
            print(_MEMORY)
            return 0
        try:
            removed = self.cache.prune()
        except CacheError as exc:
            print(exc)
            return 1
        print(f"Chiavi scadute cancellate: {removed}.")
        return 0


CACHE_COMMANDS: tuple[type[Command], ...] = (CacheTableCommand, CacheClearCommand, CachePruneCommand)
