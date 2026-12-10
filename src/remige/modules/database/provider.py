"""Il provider del modulo database."""

from __future__ import annotations

from ...config import Config
from ...provider import ServiceProvider
from .connection import AsyncConnection, Connection
from .drivers import Database
from .migrations import MIGRATION_COMMANDS
from .pool import PoolSettings
from .seeders import SEEDER_COMMANDS


class DatabaseProvider(ServiceProvider):
    """Registra :class:`Database` (singleton), :class:`Connection` e :class:`AsyncConnection`
    (una per richiesta) e i comandi delle migrazioni e dei seeder (``migrate``, ``db:seed``, ...)."""

    def register(self) -> None:
        self.app.singleton(Database, _database_from_config)
        self.app.scoped(Connection, _connection_from_database)
        # per il codice async (endpoint `async def`): si collega al primo await
        self.app.scoped(AsyncConnection, _async_connection_from_database)

    def boot(self) -> None:
        # Controlla subito DATABASE_URL e il driver: un errore ferma l'avvio, non la prima richiesta.
        # Non apre connessioni: il database potrebbe non essere ancora raggiungibile.
        self.app.resolve(Database)
        self.app.console.add(*MIGRATION_COMMANDS, *SEEDER_COMMANDS)


def _database_from_config(config: Config) -> Database:
    return Database(
        config.get_str("DATABASE_URL", "sqlite:///database.sqlite3"),
        pool=PoolSettings.from_config(config),
    )


def _connection_from_database(database: Database) -> Connection:
    return database.connect()


def _async_connection_from_database(database: Database) -> AsyncConnection:
    return database.connect_async()
