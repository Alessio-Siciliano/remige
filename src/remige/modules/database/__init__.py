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
    ``IMPORTS_PATH``   cartella dei file SQL da importare (default ``database/imports``)
    ``EXPORTS_PATH``   cartella dei file SQL esportati (default ``database/exports``)
    ``MIGRATIONS_TABLE``  tabella che registra le migrazioni eseguite (default ``migrations``)
    ``STUBS_PATH``        modelli propri di ``make:migration``/``make:seeder`` (default ``stubs``)

Il pacchetto (struttura completa in ``docs/it/database/internals.md``):

- ``provider.py``: :class:`DatabaseProvider`;
- ``database.py``: :class:`Database`, che sa *come* connettersi (``singleton``), e i driver;
- ``connection.py``: :class:`Connection` e :class:`AsyncConnection`, la connessione di una
  richiesta (``scoped``), sincrona o asincrona;
- ``errors.py``: gli errori di integrità, uguali con ogni database (:class:`IntegrityError`,
  :class:`UniqueViolation`, :class:`ForeignKeyViolation`, :class:`NotNullViolation`);
- ``query.py``: il query builder, ``db.table("users").where(...).get()`` (:class:`Query`,
  :class:`AsyncQuery`, :class:`Page`);
- ``pool.py``: il pool di connessioni (``DB_POOL=true``), per PostgreSQL;
- ``schema/``: lo schema builder (:class:`Schema`, :class:`Table`, i dialetti dei database),
  la lettura delle tabelle esistenti (:class:`TableInfo`, :func:`reflect`) e lo schema in un
  file (``schema:dump``);
- ``migrations/``: :class:`Migration`, :class:`Migrator`, :class:`MigrationRepository`,
  :class:`MigrationCreator`, :class:`MigrationGenerator` (``schema:import``) e i modelli di
  ``make:migration``;
- ``seeders/``: :class:`Seeder`, :class:`SeederRunner`, :class:`SeederGenerator`
  (``make:seeder --from-table``) e i modelli di ``make:seeder``;
- ``data/``: schema e dati in SQL, per un database a scelta: :class:`DataExporter`
  (``db:export``) e :class:`DataImporter` (``db:import``);
- ``commands/``: i comandi ``migrate``, ``make:migration``, ``schema:dump``, ``db:seed``, ...

Driver inclusi: SQLite (libreria standard) e PostgreSQL, che richiede l'extra
``pip install "remige[postgres]"``. L'SQL arriva al driver così com'è: i segnaposto
dei parametri sono quelli del driver (``?`` per SQLite, ``%s`` per PostgreSQL).
"""

from __future__ import annotations

from .commands import (
    DATA_COMMANDS,
    DATABASE_COMMANDS,
    MIGRATION_COMMANDS,
    SEEDER_COMMANDS,
    DataCommand,
    DbExportCommand,
    DbImportCommand,
    MakeMigrationCommand,
    MakeSeederCommand,
    MigrateCommand,
    MigrateFreshCommand,
    MigrateRefreshCommand,
    MigrateResetCommand,
    MigrateRollbackCommand,
    MigrateStatusCommand,
    MigrationCommand,
    SchemaDumpCommand,
    SchemaImportCommand,
    SeedCommand,
    SeederCommand,
)
from .connection import (
    AsyncConnection,
    AsyncCursor,
    AsyncDBAPIConnection,
    Connection,
    DBAPIConnection,
    Params,
)
from .data import DataExporter, DataImporter, SqlRecorder
from .database import (
    AsyncDriver,
    Database,
    Driver,
    connect_postgres,
    connect_postgres_async,
    connect_sqlite,
    connect_sqlite_async,
)
from .errors import ForeignKeyViolation, IntegrityError, NotNullViolation, UniqueViolation
from .migrations import (
    Migration,
    MigrationCreator,
    MigrationGenerator,
    MigrationRepository,
    MigrationStatus,
    Migrator,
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
from .query import AsyncQuery, BaseQuery, Conditions, Page, Query
from .schema import (
    Column,
    Dialect,
    Expression,
    ForeignKey,
    Operation,
    PostgresDialect,
    Schema,
    SQLiteDialect,
    Table,
    TableInfo,
    reflect,
)
from .seeders import DEFAULT_SEEDER, Seeder, SeederGenerator, SeederRunner

__all__ = [
    "AsyncConnection",
    "AsyncCursor",
    "AsyncDBAPIConnection",
    "AsyncDriver",
    "AsyncQuery",
    "BaseQuery",
    "Conditions",
    "Page",
    "Query",
    "connect_sqlite_async",
    "connect_postgres_async",
    "Connection",
    "DBAPIConnection",
    "IntegrityError",
    "UniqueViolation",
    "ForeignKeyViolation",
    "NotNullViolation",
    "Params",
    "Database",
    "Driver",
    "connect_sqlite",
    "connect_postgres",
    "Migration",
    "MigrationCreator",
    "MigrationGenerator",
    "MigrationRepository",
    "MigrationStatus",
    "Migrator",
    "DATABASE_COMMANDS",
    "DATA_COMMANDS",
    "Schema",
    "TableInfo",
    "reflect",
    "Table",
    "Operation",
    "Column",
    "ForeignKey",
    "Expression",
    "Dialect",
    "SQLiteDialect",
    "PostgresDialect",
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
    "SchemaImportCommand",
    "DataExporter",
    "DataImporter",
    "SqlRecorder",
    "DataCommand",
    "DbExportCommand",
    "DbImportCommand",
    "Seeder",
    "SeederGenerator",
    "SeederRunner",
    "DEFAULT_SEEDER",
    "SEEDER_COMMANDS",
    "SeedCommand",
    "MakeSeederCommand",
    "SeederCommand",
]
