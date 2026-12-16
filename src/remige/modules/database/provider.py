"""The provider of the database module."""

from __future__ import annotations

from ...config import Config
from ...provider import ServiceProvider
from .commands import DATABASE_COMMANDS
from .connection import AsyncConnection, Connection
from .database import Database
from .pool import PoolSettings
from .schema import Schema


class DatabaseProvider(ServiceProvider):
    """Registers :class:`Database` (singleton), :class:`Connection`, :class:`AsyncConnection` and
    :class:`Schema` (one per request) and the migration and seeder commands
    (``migrate``, ``db:seed``, ...)."""

    def register(self) -> None:
        self.app.singleton(Database, _database_from_config)
        self.app.scoped(Connection, _connection_from_database)
        # for async code (`async def` endpoints): it connects at the first await
        self.app.scoped(AsyncConnection, _async_connection_from_database)
        # the schema builder on the request's connection (seeders, commands, code)
        self.app.scoped(Schema, _schema_from_connection)

    def boot(self) -> None:
        # Checks DATABASE_URL and the driver right away: an error stops the startup, not the first
        # request. It opens no connections: the database may not be reachable yet.
        self.app.resolve(Database)
        self.app.console.add(*DATABASE_COMMANDS)


def _database_from_config(config: Config) -> Database:
    return Database(
        config.get_str("DATABASE_URL", "sqlite:///database.sqlite3"),
        pool=PoolSettings.from_config(config),
    )


def _connection_from_database(database: Database) -> Connection:
    return database.connect()


def _async_connection_from_database(database: Database) -> AsyncConnection:
    return database.connect_async()


def _schema_from_connection(database: Database, db: Connection) -> Schema:
    return Schema(db, database.scheme)
