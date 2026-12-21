"""How to open connections: :class:`Database` and the drivers for each kind of SQL database."""

from __future__ import annotations

import importlib
import importlib.util
import logging
import sqlite3
import sys
import threading
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, ClassVar, cast
from urllib.parse import urlsplit

from ...exceptions import ConfigError

if TYPE_CHECKING:
    import asyncio
from .connection import AsyncConnection, AsyncCursor, AsyncDBAPIConnection, Connection, DBAPIConnection
from .pool import (
    AsyncPool,
    AsyncPoolDriver,
    Pool,
    PoolDriver,
    PoolSettings,
    pool_postgres,
    pool_postgres_async,
)

#: a function that receives the database URL and opens a DB-API connection.
Driver = Callable[[str], DBAPIConnection]
#: the async version: it receives the URL and returns (with ``await``) an async connection.
AsyncDriver = Callable[[str], Awaitable[AsyncDBAPIConnection]]


class Database:
    """Knows how to open connections to the database given by the URL.

    It checks right away that there is a driver for the URL and that its package is installed:
    a configuration error stops the application at startup, not at the first request.

    With ``pool`` the connections come from a pool (see :mod:`.pool`), created at first use:
    :meth:`connect` lends one and :meth:`Connection.close` gives it back. The pool is closed
    with the application (``app.shutdown()`` / ``await app.shutdown_async()``).
    """

    #: available drivers, by URL scheme (``sqlite://...``).
    drivers: ClassVar[dict[str, Driver]] = {}
    #: async drivers, by URL scheme: :class:`AsyncConnection` uses them.
    async_drivers: ClassVar[dict[str, AsyncDriver]] = {}
    #: the Python package each driver needs, with the command to install it.
    requirements: ClassVar[dict[str, tuple[str, str]]] = {}
    #: connection pools, by URL scheme (``DB_POOL=true``).
    pool_drivers: ClassVar[dict[str, PoolDriver]] = {}
    #: async pools, by URL scheme: :class:`AsyncConnection` uses them.
    async_pool_drivers: ClassVar[dict[str, AsyncPoolDriver]] = {}
    #: the package the pool needs, with the command to install it.
    pool_requirements: ClassVar[dict[str, tuple[str, str]]] = {}
    #: the parameter placeholder of each driver, for ``db.insert``/``update``/``delete``.
    placeholders: ClassVar[dict[str, str]] = {}

    def __init__(self, url: str, pool: PoolSettings | None = None) -> None:
        self.url = url
        scheme = urlsplit(url).scheme
        if scheme not in self.drivers:
            available = ", ".join(sorted(self.drivers)) or "none"
            raise ConfigError(
                f"No driver for the database '{scheme}' (DATABASE_URL={without_password(url)}). "
                f"Available: {available}."
            )
        if scheme in self.requirements:
            package, install = self.requirements[scheme]
            if not _installed(package):
                raise ConfigError(
                    f"DATABASE_URL={without_password(url)} needs the '{package}' package: "
                    f"install it with `{install}`."
                )
        if pool is not None:
            if scheme not in self.pool_drivers:
                raise ConfigError(
                    f"DB_POOL=true isn't available for the database '{scheme}': "
                    "the included pool is PostgreSQL's."
                )
            if scheme in self.pool_requirements:
                package, install = self.pool_requirements[scheme]
                if not _installed(package):
                    raise ConfigError(
                        f"DB_POOL=true needs the '{package}' package: install it with `{install}`."
                    )
        self.scheme = scheme
        self.pool_settings = pool
        self._driver = self.drivers[scheme]
        self._pool: Pool | None = None
        self._pool_lock = threading.Lock()
        self._async_pool: AsyncPool | None = None
        self._async_pool_task: asyncio.Future[AsyncPool] | None = None  # opens the async pool

    @classmethod
    def register_driver(
        cls,
        scheme: str,
        driver: Driver,
        *,
        async_driver: AsyncDriver | None = None,
        requires: tuple[str, str] | None = None,
        pool: PoolDriver | None = None,
        async_pool: AsyncPoolDriver | None = None,
        pool_requires: tuple[str, str] | None = None,
        placeholder: str = "?",
    ) -> None:
        """Adds a driver: ``driver(url)`` must return a DB-API connection.

        Args:
            scheme: the URL scheme, e.g. ``"mysql"`` for ``mysql://...``.
            driver: the function that opens the connection.
            async_driver: the async version, for :class:`AsyncConnection` (optional).
            requires: ``(package, command to install it)``, checked at startup.
            pool: creates the connection pool, for ``DB_POOL=true`` (optional).
            async_pool: the async version of the pool (optional).
            pool_requires: the package the pool needs, checked at startup.
            placeholder: the driver's parameter placeholder (PEP 249 ``paramstyle``):
                ``"?"`` (``qmark``, e.g. sqlite3, pyodbc) or ``"%s"`` (``format``, e.g. psycopg, pymysql).
        """
        cls.drivers[scheme] = driver
        cls.placeholders[scheme] = placeholder
        if async_driver is not None:
            cls.async_drivers[scheme] = async_driver
        if requires is not None:
            cls.requirements[scheme] = requires
        if pool is not None:
            cls.pool_drivers[scheme] = pool
        if async_pool is not None:
            cls.async_pool_drivers[scheme] = async_pool
        if pool_requires is not None:
            cls.pool_requirements[scheme] = pool_requires

    def connect(self) -> Connection:
        """Opens a new connection or, with the pool, borrows one."""
        placeholder = self.placeholder
        if self.pool_settings is None:
            return Connection(self._driver(self.url), placeholder=placeholder)
        pool = self._sync_pool()
        return Connection(pool.getconn(), release=pool.putconn, placeholder=placeholder)

    @property
    def placeholder(self) -> str:
        """The driver's parameter placeholder: ``?`` (SQLite) or ``%s`` (PostgreSQL)."""
        return self.placeholders.get(self.scheme, "?")

    def connect_async(self) -> AsyncConnection:
        """An async connection, which connects at the first ``await``.

        Raises:
            ConfigError: if the database has no async driver.
        """
        async_driver = self.async_drivers.get(self.scheme)
        if async_driver is None:
            raise ConfigError(f"The database '{self.scheme}' has no async driver: use Connection.")
        if self.pool_settings is not None and self.scheme in self.async_pool_drivers:
            return AsyncConnection(
                self._borrow_async, release=self._give_back_async, placeholder=self.placeholder
            )
        url = self.url
        return AsyncConnection(lambda: async_driver(url), placeholder=self.placeholder)

    def close(self) -> None:
        """Closes the pool, if there is one: ``app.shutdown()`` calls it.

        The async pool is closed only by ``await app.shutdown_async()``.
        """
        with self._pool_lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.close()
        if self._async_pool is not None:
            logging.getLogger("remige").warning(
                "Remige: the database's async pool is closed with `await app.shutdown_async()`.",
                extra={"event.name": "remige.service.not_closed", "remige.service.name": "database"},
            )

    async def aclose(self) -> None:
        """Closes the pools, sync and async: ``await app.shutdown_async()`` calls it."""
        async_pool, self._async_pool, self._async_pool_task = self._async_pool, None, None
        if async_pool is not None:
            await async_pool.close()
        self.close()

    # -- pool ----------------------------------------------------------------

    def _sync_pool(self) -> Pool:
        with self._pool_lock:  # several threads can ask for the first connection at once
            if self._pool is None:
                assert self.pool_settings is not None
                self._pool = self.pool_drivers[self.scheme](self.url, self.pool_settings)
            return self._pool

    async def _borrow_async(self) -> AsyncDBAPIConnection:
        import asyncio

        pool = self._async_pool
        if pool is None:
            # requests that arrive together wait for the same pool, they don't open one each
            task = self._async_pool_task
            if task is None:
                assert self.pool_settings is not None
                driver = self.async_pool_drivers[self.scheme]
                task = self._async_pool_task = asyncio.ensure_future(driver(self.url, self.pool_settings))
            try:
                # shield: if this request is cancelled, the opening goes on for the others
                pool = await asyncio.shield(task)
            except Exception:
                self._async_pool_task = None  # opening failed: the next request tries again
                raise
            self._async_pool = pool
        return await pool.getconn()

    async def _give_back_async(self, conn: AsyncDBAPIConnection) -> None:
        if self._async_pool is None:  # the pool is already closed: close the connection
            await conn.close()
        else:
            await self._async_pool.putconn(conn)


def _date_as_text(value: date) -> str:
    return value.isoformat()


def _datetime_as_text(value: datetime) -> str:
    return value.isoformat(" ")


# SQLite has no type for dates: it stores them as text. The default sqlite3 adapters that do
# this are deprecated since Python 3.12 (a DeprecationWarning for every date written); these
# write the same text, so existing databases read as before. sqlite3 has no per-connection
# adapters: they apply to the whole process, with the same result as the default ones.
sqlite3.register_adapter(date, _date_as_text)
sqlite3.register_adapter(datetime, _datetime_as_text)


def connect_sqlite(url: str) -> sqlite3.Connection:
    """SQLite driver: ``sqlite:///relative.db``, ``sqlite:////absolute.db``, ``sqlite:///:memory:``."""
    path = url.split("://", 1)[1]
    path = path[1:] if path.startswith("/") else path  # sqlite:///x.db -> x.db, sqlite:////x.db -> /x.db
    # check_same_thread=False: with web servers the connection may be created in one thread
    # and closed by Remige in another, at the end of the request. It still belongs to one request.
    # Foreign keys on: SQLite ignores them unless asked on every connection. The PRAGMA has
    # no effect inside a transaction, so it must run before one is opened.
    # autocommit=False: there is always an open transaction, even for CREATE/ALTER TABLE, so
    # rollback() also undoes schema changes (migrations need this).
    conn = sqlite3.connect(path or ":memory:", check_same_thread=False, autocommit=True)
    try:
        identifiers_only(conn)
        conn.execute("PRAGMA foreign_keys = ON")
        if path not in ("", ":memory:"):
            _use_wal(conn)
        conn.autocommit = False
    except BaseException:
        conn.close()  # a connection never handed to anyone: whoever opened it closes it
        raise
    return conn


def identifiers_only(conn: sqlite3.Connection) -> sqlite3.Connection:
    """Makes ``"name"`` always a column or a table on this SQLite connection, never a string.

    By default SQLite reads a double-quoted name that doesn't exist as a string: with an unknown
    column, ``WHERE "nosuchcol" = 'nosuchcol'`` is true for every row, and an ``update`` or a
    ``delete`` changes the whole table. Off, the same query raises ``no such column``, as on
    PostgreSQL. Strings are written between single quotes (``'text'``).
    """
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DDL, False)
    return conn


#: how long to keep trying to switch a new file to WAL mode, if another connection is doing it
_WAL_WAIT = 5.0


def _use_wal(conn: sqlite3.Connection) -> None:
    """Puts the file in WAL mode: readers don't block writers.

    Without it, the always-open transaction of a connection that has only read prevents the
    commit of another: for example the database queue, which saves the job with its own
    connection (#44), or the worker and the scheduler writing while the API reads. It's a
    setting of the file: it stays for whoever opens it later, so it's usually already there and
    nothing is written.

    Changing mode needs the file all to itself, and SQLite doesn't wait: if two connections open
    a new file together (API, worker and scheduler starting together, or the health checks in
    parallel), one gets "database is locked" right away. So it tries again until the file is in
    WAL, changed by itself or by the other one.
    """
    import time

    deadline = time.monotonic() + _WAL_WAIT
    while True:
        try:
            if conn.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


async def connect_sqlite_async(url: str) -> AsyncDBAPIConnection:
    """Async SQLite driver: sqlite3 run in a thread, so the event loop doesn't block.

    The standard library has no async SQLite driver; for SQLite, which works on a local file,
    a thread per operation is the recommended solution (it's what aiosqlite does).
    """
    import asyncio  # only here: asyncio is heavy at startup

    return _ThreadedConnection(await asyncio.to_thread(connect_sqlite, url))


class _ThreadedConnection:
    """A sync DB-API connection made async by running each operation in a thread."""

    def __init__(self, raw: DBAPIConnection) -> None:
        self._raw = raw

    async def execute(self, query: Any, params: Any = None) -> AsyncCursor:
        import asyncio

        def run() -> Any:
            cursor = self._raw.cursor()
            if params:
                cursor.execute(query, params)
            else:
                cursor.execute(query)
            return cursor

        return _ThreadedCursor(await asyncio.to_thread(run))

    async def commit(self) -> None:
        import asyncio

        await asyncio.to_thread(self._raw.commit)

    async def rollback(self) -> None:
        import asyncio

        await asyncio.to_thread(self._raw.rollback)

    async def close(self) -> None:
        import asyncio

        await asyncio.to_thread(self._raw.close)


class _ThreadedCursor:
    def __init__(self, cursor: Any) -> None:
        self._cursor = cursor

    @property
    def description(self) -> Any:
        return self._cursor.description

    @property
    def rowcount(self) -> int:
        return int(self._cursor.rowcount)

    async def fetchall(self) -> list[Any]:
        import asyncio

        return cast(list[Any], await asyncio.to_thread(self._cursor.fetchall))

    async def fetchone(self) -> Any:
        import asyncio

        return await asyncio.to_thread(self._cursor.fetchone)


def connect_postgres(url: str) -> DBAPIConnection:
    """PostgreSQL driver (psycopg 3): ``postgresql://user:password@host:5432/name``.

    It needs the extra ``pip install "remige[postgres]"``.
    """
    try:
        psycopg = importlib.import_module("psycopg")
    except ImportError:
        raise ConfigError(
            f"DATABASE_URL={without_password(url)} needs the PostgreSQL driver: "
            'install it with `pip install "remige[postgres]"`.'
        ) from None
    return cast(DBAPIConnection, psycopg.connect(url))


async def connect_postgres_async(url: str) -> AsyncDBAPIConnection:
    """Async PostgreSQL driver (``psycopg.AsyncConnection``). It needs the ``postgres`` extra."""
    try:
        psycopg = importlib.import_module("psycopg")
    except ImportError:
        raise ConfigError(
            f"DATABASE_URL={without_password(url)} needs the PostgreSQL driver: "
            'install it with `pip install "remige[postgres]"`.'
        ) from None
    return cast(AsyncDBAPIConnection, await psycopg.AsyncConnection.connect(url))


def _installed(package: str) -> bool:
    """``True`` if ``package`` can be imported, without importing it (psycopg is heavy at startup)."""
    if package in sys.modules:
        return sys.modules.get(package) is not None  # None: import blocked on purpose
    return importlib.util.find_spec(package) is not None


def without_password(url: str) -> str:
    """The URL without the password, to show in error messages."""
    parts = urlsplit(url)
    if parts.password is None:
        return url
    return parts._replace(netloc=parts.netloc.replace(f":{parts.password}@", ":***@", 1)).geturl()


_POSTGRES = ("psycopg", 'pip install "remige[postgres]"')
_POSTGRES_POOL = ("psycopg_pool", 'pip install "remige[postgres]"')

Database.register_driver("sqlite", connect_sqlite, async_driver=connect_sqlite_async)
for _scheme in ("postgresql", "postgres"):
    Database.register_driver(
        _scheme,
        connect_postgres,
        async_driver=connect_postgres_async,
        requires=_POSTGRES,
        pool=pool_postgres,
        async_pool=pool_postgres_async,
        pool_requires=_POSTGRES_POOL,
        placeholder="%s",
    )
