"""Database SQL: una connessione per richiesta, pronta per ``@transactional``, e le migrazioni.

Funziona con qualsiasi database SQL che abbia un driver DB-API 2.0 (PEP 249):
SQLite e PostgreSQL sono inclusi, gli altri (MySQL, SQL Server, ...) si aggiungono
con :meth:`Database.register_driver`. I database NoSQL (MongoDB, Redis, ...) non
passano da qui: hanno interfacce diverse e avranno moduli propri.

Attivalo con :class:`DatabaseProvider` e chiedi una :class:`Connection` nel
costruttore dei tuoi servizi::

    class UtenteRepository:
        def __init__(self, db: Connection) -> None:
            self.db = db

        def tutti(self) -> list[dict[str, Any]]:
            return self.db.fetch_all("SELECT id, name FROM users")

        @transactional(Connection)
        def crea(self, nome: str) -> None:
            self.db.execute("INSERT INTO users (name) VALUES (?)", (nome,))

Impostazioni (variabili d'ambiente o ``.env``):

    ``DATABASE_URL``      ``sqlite:///database.sqlite3`` (default), ``sqlite:///:memory:``,
                          ``postgresql://utente:password@host:5432/nome``
    ``DB_POOL``           ``true`` per un pool di connessioni (PostgreSQL); ``DB_POOL_MIN``,
                          ``DB_POOL_MAX``, ``DB_POOL_TIMEOUT`` (default 1, 10, 30 secondi)
    ``MIGRATIONS_PATH``   cartella delle migrazioni (default ``database/migrations``)
    ``SEEDERS_PATH``      cartella dei seeder (default ``database/seeders``)
    ``SCHEMA_PATH``       cartella del file dello schema (default ``database/schema``)
    ``MIGRATIONS_TABLE``  tabella che registra le migrazioni eseguite (default ``migrations``)

Il pacchetto è diviso in:

- ``connection``: :class:`Connection` e :class:`AsyncConnection`, la connessione di una
  richiesta (``scoped``), sincrona o asincrona;
- ``drivers``: :class:`Database`, che sa *come* connettersi (``app_singleton``), e i driver;
- ``pool``: il pool di connessioni (``DB_POOL=true``), per PostgreSQL;
- ``migrations/``: le migrazioni: :class:`Migration`, :class:`Migrator` e i
  comandi ``migrate``, ``make:migration``, ``schema:dump``, ...;
- ``seeders/``: i seeder (:class:`Seeder`) e i comandi ``db:seed`` e ``make:seeder``;
- ``provider``: :class:`DatabaseProvider`.

Driver inclusi: SQLite (libreria standard) e PostgreSQL, che richiede l'extra
``pip install "remige[postgres]"``. L'SQL arriva al driver così com'è: i segnaposto
dei parametri sono quelli del driver (``?`` per SQLite, ``%s`` per PostgreSQL).
"""

from __future__ import annotations

from .connection import (
    AsyncConnection,
    AsyncCursor,
    AsyncDBAPIConnection,
    Connection,
    DBAPIConnection,
    Params,
)
from .drivers import (
    AsyncDriver,
    Database,
    Driver,
    connect_postgres,
    connect_postgres_async,
    connect_sqlite,
    connect_sqlite_async,
)
from .migrations import (
    MIGRATION_COMMANDS,
    MakeMigrationCommand,
    MigrateCommand,
    MigrateFreshCommand,
    MigrateRefreshCommand,
    MigrateResetCommand,
    MigrateRollbackCommand,
    MigrateStatusCommand,
    Migration,
    MigrationCommand,
    MigrationStatus,
    Migrator,
    SchemaDumpCommand,
)
from .pool import (
    AsyncPool,
    AsyncPoolDriver,
    Pool,
    PoolDriver,
    PoolSettings,
    pool_postgres,
    pool_postgres_async,
)
from .provider import DatabaseProvider
from .seeders import (
    DEFAULT_SEEDER,
    SEEDER_COMMANDS,
    MakeSeederCommand,
    SeedCommand,
    Seeder,
    SeederCommand,
    SeederRunner,
)

__all__ = [
    "AsyncConnection",
    "AsyncCursor",
    "AsyncDBAPIConnection",
    "AsyncDriver",
    "connect_sqlite_async",
    "connect_postgres_async",
    "Connection",
    "DBAPIConnection",
    "Params",
    "Database",
    "Driver",
    "connect_sqlite",
    "connect_postgres",
    "Migration",
    "MigrationStatus",
    "Migrator",
    "DatabaseProvider",
    "Pool",
    "AsyncPool",
    "PoolDriver",
    "AsyncPoolDriver",
    "PoolSettings",
    "pool_postgres",
    "pool_postgres_async",
    "MIGRATION_COMMANDS",
    "MakeMigrationCommand",
    "MigrateCommand",
    "MigrateStatusCommand",
    "MigrateRollbackCommand",
    "MigrateResetCommand",
    "MigrateRefreshCommand",
    "MigrateFreshCommand",
    "MigrationCommand",
    "SchemaDumpCommand",
    "Seeder",
    "SeederRunner",
    "DEFAULT_SEEDER",
    "SEEDER_COMMANDS",
    "SeedCommand",
    "MakeSeederCommand",
    "SeederCommand",
]
