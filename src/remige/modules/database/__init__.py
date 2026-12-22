"""SQL databases: one connection per request, ready for ``@transactional``, and migrations.

It works with any SQL database that has a DB-API 2.0 driver (PEP 249): SQLite and
PostgreSQL are included, the others (MySQL, SQL Server, ...) can be added with
:meth:`Database.register_driver`. NoSQL databases (MongoDB, Redis, ...) don't go
through here: they have different interfaces and will get their own modules.

Turn it on with :class:`DatabaseProvider` and ask for a :class:`Connection` in the
constructor of your services::

    class UserRepository:
        def __init__(self, db: Connection) -> None:
            self.db = db

        def all(self) -> list[dict[str, Any]]:
            return self.db.fetch_all("SELECT id, name FROM users")

        @transactional(Connection)
        def create(self, name: str) -> None:
            self.db.execute("INSERT INTO users (name) VALUES (?)", (name,))

Settings (environment variables or ``.env``):

    ``DATABASE_URL``      ``sqlite:///database.sqlite3`` (default), ``sqlite:///:memory:``,
                          ``postgresql://user:password@host:5432/name``
    ``DB_POOL``           ``true`` for a connection pool (PostgreSQL); ``DB_POOL_MIN``,
                          ``DB_POOL_MAX``, ``DB_POOL_TIMEOUT`` (default 1, 10, 30 seconds)
    ``MIGRATIONS_PATH``   folder of the migrations (default ``database/migrations``)
    ``SEEDERS_PATH``      folder of the seeders (default ``database/seeders``)
    ``SCHEMA_PATH``       folder of the schema file (default ``database/schema``)
    ``IMPORTS_PATH``      folder of the SQL files to import (default ``database/imports``)
    ``EXPORTS_PATH``      folder of the exported SQL files (default ``exports`` in ``STORAGE_ROOT``)
    ``MIGRATIONS_TABLE``  table that records the migrations that ran (default ``migrations``)
    ``STUBS_PATH``        your own templates for ``make:migration``/``make:seeder`` (default ``stubs``)

The package (full structure in ``docs/en/database/internals.md``):

- ``provider.py``: :class:`DatabaseProvider`;
- ``database.py``: :class:`Database`, which knows *how* to connect (``singleton``), and the drivers;
- ``connection.py``: :class:`Connection` and :class:`AsyncConnection`, the connection of a
  request (``scoped``), sync or async;
- ``errors.py``: the integrity and data errors, the same with every database (:class:`IntegrityError`,
  :class:`UniqueViolation`, :class:`ForeignKeyViolation`, :class:`NotNullViolation`, :class:`DataError`);
- ``query.py``: the query builder, ``db.table("users").where(...).get()`` (:class:`Query`,
  :class:`AsyncQuery`, :class:`Page`);
- ``pool.py``: the connection pool (``DB_POOL=true``), for PostgreSQL;
- ``schema/``: the schema builder (:class:`Schema`, :class:`Table`, the database dialects),
  reading existing tables (:class:`TableInfo`, :func:`reflect`) and the schema in a
  file (``schema:dump``);
- ``migrations/``: :class:`Migration`, :class:`Migrator`, :class:`MigrationRepository`,
  :class:`MigrationCreator`, :class:`MigrationGenerator` (``schema:import``) and the templates of
  ``make:migration``;
- ``seeders/``: :class:`Seeder`, :class:`SeederRunner`, :class:`SeederGenerator`
  (``make:seeder --from-table``) and the templates of ``make:seeder``;
- ``data/``: schema and data as SQL, for a database of your choice: :class:`DataExporter`
  (``db:export``) and :class:`DataImporter` (``db:import``);
- ``commands/``: the commands ``migrate``, ``make:migration``, ``schema:dump``, ``db:seed``, ...

Included drivers: SQLite (standard library) and PostgreSQL, which needs the extra
``pip install "remige[postgres]"``. The SQL reaches the driver as it is: the parameter
placeholders are the driver's (``?`` for SQLite, ``%s`` for PostgreSQL).
"""

from __future__ import annotations

from .connection import AsyncConnection, Connection
from .data import DataExporter, DataImporter, SqlFiles, split_statements
from .database import Database
from .errors import DataError, ForeignKeyViolation, IntegrityError, NotNullViolation, UniqueViolation
from .migrations import Migration, MigrationStatus, Migrator
from .pool import PoolSettings
from .provider import DatabaseProvider
from .query import AsyncQuery, Conditions, Page, Query, escape_like
from .schema import (
    CheckInfo,
    Column,
    ColumnInfo,
    Dialect,
    Expression,
    ForeignKey,
    ForeignKeyInfo,
    IndexInfo,
    Operation,
    PostgresDialect,
    Schema,
    SQLiteDialect,
    Table,
    TableInfo,
    reflect,
)
from .schema.dialects.sqlite import foreign_keys_suspended
from .seeders import Seeder, SeederRunner

__all__ = [
    # connecting and querying
    "DatabaseProvider",
    "Database",
    "Connection",
    "AsyncConnection",
    "PoolSettings",
    "Query",
    "AsyncQuery",
    "Conditions",
    "Page",
    "Expression",
    "escape_like",
    # errors
    "IntegrityError",
    "UniqueViolation",
    "ForeignKeyViolation",
    "NotNullViolation",
    "DataError",
    # migrations and schema
    "Migration",
    "Migrator",
    "MigrationStatus",
    "Schema",
    "Table",
    "Column",
    "ForeignKey",
    "foreign_keys_suspended",
    # seeders
    "Seeder",
    "SeederRunner",
    # SQL import and export
    "DataExporter",
    "DataImporter",
    "SqlFiles",
    "split_statements",
    # adding a database
    "Dialect",
    "PostgresDialect",
    "SQLiteDialect",
    "Operation",
    "TableInfo",
    "ColumnInfo",
    "IndexInfo",
    "ForeignKeyInfo",
    "CheckInfo",
    "reflect",
]
