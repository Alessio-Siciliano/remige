"""Connection pool (``DB_POOL=true``): borrowing and giving back, settings and closing.

No real server: the pools are fake, and for the PostgreSQL pool ``psycopg_pool`` is
faked. On a real PostgreSQL: ``tests/integration``.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import sys
import threading
import types
from collections.abc import Iterator
from typing import Any, cast

import pytest

from remige import Application, Config, ConfigError, DatabaseProvider
from remige.modules.database import AsyncConnection, Connection, Database, PoolSettings
from remige.modules.database.connection import AsyncDBAPIConnection, DBAPIConnection
from remige.modules.database.database import connect_sqlite, connect_sqlite_async
from remige.modules.database.pool import pool_postgres, pool_postgres_async

#: the SQLite connections opened by the fakes in this file: the fixture closes them at the end of
#: the test (since Python 3.13 a connection left open raises a ResourceWarning).
OPENED: list[sqlite3.Connection] = []


def new_connection(url: str = "") -> sqlite3.Connection:
    conn = connect_sqlite("sqlite:///:memory:")
    OPENED.append(conn)
    return conn


async def new_async_connection(url: str = "") -> AsyncDBAPIConnection:
    conn = await connect_sqlite_async("sqlite:///:memory:")
    OPENED.append(cast(Any, conn)._raw)  # the sqlite3 connection inside the async one
    return conn


class FakePool:
    """A sync pool that keeps count of loans, returns and closing."""

    created = 0

    def __init__(self, url: str, settings: PoolSettings) -> None:
        type(self).created += 1
        self.settings = settings
        self.free: list[DBAPIConnection] = []
        self.lent = 0
        self.closed = False

    def getconn(self) -> DBAPIConnection:
        self.lent += 1
        return self.free.pop() if self.free else new_connection()

    def putconn(self, conn: DBAPIConnection) -> None:
        self.lent -= 1
        self.free.append(conn)

    def close(self) -> None:
        self.closed = True


class FakeAsyncPool:
    """The async version, opened with ``await`` like ``AsyncConnectionPool``."""

    openings = 0
    fail = False

    def __init__(self) -> None:
        self.free: list[AsyncDBAPIConnection] = []
        self.lent = 0
        self.closed = False

    @classmethod
    async def open(cls, url: str, settings: PoolSettings) -> FakeAsyncPool:
        cls.openings += 1
        await asyncio.sleep(0.01)  # requests that arrived together wait here
        if cls.fail:
            raise OSError("database unreachable")
        return cls()

    async def getconn(self) -> AsyncDBAPIConnection:
        self.lent += 1
        return self.free.pop() if self.free else await new_async_connection()

    async def putconn(self, conn: AsyncDBAPIConnection) -> None:
        self.lent -= 1
        self.free.append(conn)

    async def close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def fake_driver(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The ``fake://`` scheme with the fake pools; the registries go back as they were at the end."""
    for registry in ("drivers", "async_drivers", "pool_drivers", "async_pool_drivers", "pool_requirements"):
        monkeypatch.setattr(Database, registry, dict(getattr(Database, registry)))
    monkeypatch.setattr(FakePool, "created", 0)
    monkeypatch.setattr(FakeAsyncPool, "openings", 0)
    monkeypatch.setattr(FakeAsyncPool, "fail", False)
    Database.register_driver(
        "fake",
        new_connection,
        async_driver=new_async_connection,
        pool=FakePool,
        async_pool=FakeAsyncPool.open,
    )
    yield
    while OPENED:
        OPENED.pop().close()


def with_pool(**settings: str) -> Application:
    config = Config({"DATABASE_URL": "fake://db", "DB_POOL": "true", **settings})
    return Application(providers=[DatabaseProvider], config=config)


def pool_of(app: Application) -> FakePool:
    return cast(FakePool, app.resolve(Database)._pool)  # pyright: ignore[reportPrivateUsage]


# -- settings ---------------------------------------------------------------------------


def test_without_db_pool_there_is_no_pool() -> None:
    assert PoolSettings.from_config(Config({})) is None
    assert PoolSettings.from_config(Config({"DB_POOL": "false"})) is None


def test_pool_settings() -> None:
    config = Config({"DB_POOL": "true", "DB_POOL_MIN": "2", "DB_POOL_MAX": "20", "DB_POOL_TIMEOUT": "5"})
    assert PoolSettings.from_config(config) == PoolSettings(min_size=2, max_size=20, timeout=5.0)
    assert PoolSettings.from_config(Config({"DB_POOL": "1"})) == PoolSettings(1, 10, 30.0)


@pytest.mark.parametrize(
    ("settings", "error"),
    [
        ({"DB_POOL_MIN": "5", "DB_POOL_MAX": "2"}, "Invalid pool: DB_POOL_MIN"),
        ({"DB_POOL_MAX": "0"}, "DB_POOL_MAX"),
        ({"DB_POOL_MIN": "-1"}, "DB_POOL_MIN"),
        ({"DB_POOL_TIMEOUT": "0"}, "DB_POOL_TIMEOUT must be greater than zero"),
        ({"DB_POOL_MAX": "many"}, "must be an integer"),
    ],
)
def test_wrong_settings_stop_the_startup(settings: dict[str, str], error: str) -> None:
    with pytest.raises(ConfigError, match=error):
        with_pool(**settings)


def test_database_without_a_pool() -> None:
    config = Config({"DATABASE_URL": "sqlite:///:memory:", "DB_POOL": "true"})
    with pytest.raises(ConfigError, match="isn't available for the database 'sqlite'"):
        Application(providers=[DatabaseProvider], config=config)


def test_the_pool_package_is_checked_at_startup() -> None:
    Database.pool_requirements["fake"] = ("missing_package", "pip install missing-package")
    with pytest.raises(ConfigError, match="pip install missing-package"):
        with_pool()


# -- sync pool --------------------------------------------------------------------------


def test_requests_reuse_the_connections() -> None:
    app = with_pool()
    connections: list[DBAPIConnection] = []
    for _ in range(3):
        with app.scope():
            db = app.resolve(Connection)
            assert db.fetch_value("SELECT 1") == 1
            connections.append(db.raw)
    assert connections[0] is connections[1] is connections[2]  # always the same, never closed
    pool = pool_of(app)
    assert FakePool.created == 1
    assert pool.lent == 0
    assert pool.settings == PoolSettings()


def test_uncommitted_changes_do_not_pass_to_the_next_request() -> None:
    app = with_pool()
    with app.scope():
        db = app.resolve(Connection)
        db.execute("CREATE TABLE t (x INTEGER)")
        db.commit()
        db.execute("INSERT INTO t VALUES (1)")  # no commit
    with app.scope():
        assert app.resolve(Connection).fetch_value("SELECT count(*) FROM t") == 0


async def test_async_also_rolls_back_before_giving_back() -> None:
    app = with_pool()
    async with app.scope_async():
        db = app.resolve(AsyncConnection)
        await db.execute("CREATE TABLE t (x INTEGER)")
        await db.commit()
        await db.execute("INSERT INTO t VALUES (1)")
    async with app.scope_async():
        assert await app.resolve(AsyncConnection).fetch_value("SELECT count(*) FROM t") == 0


def test_a_broken_connection_still_goes_back_to_the_pool() -> None:
    app = with_pool()
    db = app.resolve(Database).connect()
    db.raw.close()  # the rollback will fail
    db.close()
    assert pool_of(app).lent == 0


async def test_a_broken_async_connection_still_goes_back_to_the_pool() -> None:
    database = with_pool().resolve(Database)
    db = database.connect_async()
    raw = await db.raw()
    await raw.close()
    await db.aclose()
    pool = cast(FakeAsyncPool, database._async_pool)  # pyright: ignore[reportPrivateUsage]
    assert pool.lent == 0


def test_two_requests_at_once_have_different_connections() -> None:
    app = with_pool()
    with app.scope():
        first = app.resolve(Connection).raw
        with app.scope():
            assert app.resolve(Connection).raw is not first
            assert pool_of(app).lent == 2
    assert pool_of(app).lent == 0


def test_close_gives_back_only_once() -> None:
    app = with_pool()
    db = app.resolve(Database).connect()
    db.close()
    db.close()
    assert pool_of(app).lent == 0
    assert len(pool_of(app).free) == 1


def test_the_pool_is_created_once_even_with_several_threads() -> None:
    database = with_pool().resolve(Database)
    start = threading.Barrier(8)

    def request() -> None:
        start.wait()
        database.connect().close()

    threads = [threading.Thread(target=request) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert FakePool.created == 1


def test_shutdown_closes_the_pool() -> None:
    app = with_pool()
    with app.scope():
        app.resolve(Connection)
    pool = pool_of(app)
    app.shutdown()
    assert pool.closed


# -- async pool -------------------------------------------------------------------------


async def test_async_pool_lends_and_takes_back() -> None:
    app = with_pool()
    connections: list[AsyncDBAPIConnection] = []
    for _ in range(2):
        async with app.scope_async():
            db = app.resolve(AsyncConnection)
            assert await db.fetch_value("SELECT 1") == 1
            connections.append(await db.raw())
    assert connections[0] is connections[1]
    pool = cast(FakeAsyncPool, app.resolve(Database)._async_pool)  # pyright: ignore[reportPrivateUsage]
    assert pool.lent == 0
    await app.shutdown_async()
    assert pool.closed


async def test_the_first_requests_together_open_a_single_pool() -> None:
    app = with_pool()

    async def request() -> Any:
        async with app.scope_async():
            return await app.resolve(AsyncConnection).fetch_value("SELECT 1")

    assert await asyncio.gather(*(request() for _ in range(5))) == [1] * 5
    assert FakeAsyncPool.openings == 1


async def test_if_opening_fails_the_next_request_tries_again() -> None:
    app = with_pool()
    FakeAsyncPool.fail = True
    async with app.scope_async():
        with pytest.raises(OSError, match="unreachable"):
            await app.resolve(AsyncConnection).fetch_value("SELECT 1")
    FakeAsyncPool.fail = False
    async with app.scope_async():
        assert await app.resolve(AsyncConnection).fetch_value("SELECT 1") == 1
    assert FakeAsyncPool.openings == 2


async def test_connection_given_back_after_the_pool_is_closed() -> None:
    database = with_pool().resolve(Database)
    db = database.connect_async()
    raw = await db.raw()
    await database.aclose()
    await db.aclose()  # the pool is gone: the connection is closed
    with pytest.raises(sqlite3.ProgrammingError):
        await raw.execute("SELECT 1")


async def test_sync_shutdown_warns_if_the_pool_is_async(caplog: pytest.LogCaptureFixture) -> None:
    app = with_pool()
    async with app.scope_async():
        await app.resolve(AsyncConnection).fetch_value("SELECT 1")
    with caplog.at_level(logging.WARNING, logger="remige"):
        app.resolve(Database).close()
    assert "is closed with `await app.shutdown_async()`" in caplog.text
    [warning] = [r for r in caplog.records if r.levelname == "WARNING"]
    assert warning.__dict__["event.name"] == "remige.service.not_closed"
    assert warning.__dict__["remige.service.name"] == "database"


async def test_without_an_async_pool_it_opens_normal_connections() -> None:
    del Database.async_pool_drivers["fake"]
    app = with_pool()
    async with app.scope_async():
        assert await app.resolve(AsyncConnection).fetch_value("SELECT 1") == 1
    assert FakeAsyncPool.openings == 0


# -- PostgreSQL: psycopg_pool faked -------------------------------------------------------


class FakeConnectionPool:
    """Records the arguments it's created with, like ``psycopg_pool.ConnectionPool``."""

    def __init__(self, url: str, **options: Any) -> None:
        self.url = url
        self.options = options
        self.opened = False

    @staticmethod
    def check_connection(conn: Any) -> None: ...

    async def open(self) -> None:
        self.opened = True


@pytest.fixture
def fake_psycopg(monkeypatch: pytest.MonkeyPatch) -> None:
    module = types.ModuleType("psycopg_pool")
    module.ConnectionPool = FakeConnectionPool  # type: ignore[attr-defined]
    module.AsyncConnectionPool = FakeConnectionPool  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg_pool", module)
    monkeypatch.setitem(sys.modules, "psycopg", types.ModuleType("psycopg"))


@pytest.mark.usefixtures("fake_psycopg")
async def test_postgres_pool_uses_psycopg_pool() -> None:
    settings = PoolSettings(min_size=2, max_size=8, timeout=3)
    pool = cast(FakeConnectionPool, pool_postgres("postgresql://db/app", settings))
    assert pool.url == "postgresql://db/app"
    assert pool.options["min_size"] == 2
    assert pool.options["max_size"] == 8
    assert pool.options["timeout"] == 3
    assert pool.options["check"] is FakeConnectionPool.check_connection  # discards dropped connections

    async_pool = cast(FakeConnectionPool, await pool_postgres_async("postgresql://db/app", settings))
    assert async_pool.options["open"] is False  # opened inside the event loop...
    assert async_pool.opened  # ... with await


@pytest.mark.usefixtures("fake_psycopg")
def test_postgres_with_a_pool_starts() -> None:
    config = Config({"DATABASE_URL": "postgresql://db/app", "DB_POOL": "true"})
    app = Application(providers=[DatabaseProvider], config=config)
    assert app.resolve(Database).pool_settings == PoolSettings()


@pytest.mark.usefixtures("fake_psycopg")
async def test_without_psycopg_pool_it_says_what_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(cast(dict[str, Any], sys.modules), "psycopg_pool", None)
    config = Config({"DATABASE_URL": "postgresql://db/app", "DB_POOL": "true"})
    with pytest.raises(ConfigError, match=r"needs the 'psycopg_pool' package.*remige\[postgres\]"):
        Application(providers=[DatabaseProvider], config=config)
    with pytest.raises(ConfigError, match="needs the psycopg_pool package"):
        pool_postgres("postgresql://db/app", PoolSettings())
    with pytest.raises(ConfigError, match="psycopg_pool"):
        await pool_postgres_async("postgresql://db/app", PoolSettings())


def test_closing_a_database_without_a_pool_does_nothing() -> None:
    database = Database("sqlite:///:memory:")
    database.close()
    assert database.pool_settings is None


async def test_async_shutdown_without_an_async_pool_closes_the_sync_one() -> None:
    app = with_pool()
    with app.scope():
        app.resolve(Connection)
    pool = pool_of(app)
    await app.shutdown_async()
    assert pool.closed
