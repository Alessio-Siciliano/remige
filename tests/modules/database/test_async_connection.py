"""AsyncConnection: the connection for async code, which doesn't block the event loop.

It runs on SQLite (sqlite3 in a thread); PostgreSQL is faked. On a real PostgreSQL:
``tests/integration``.
"""

from __future__ import annotations

import asyncio
import sqlite3
import sys
import threading
import types
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from remige import Application, AsyncResourceError, Config, ConfigError, DatabaseProvider, transactional
from remige.modules.database import AsyncConnection, Database


class UserRepository:
    def __init__(self, db: AsyncConnection) -> None:
        self.db = db

    @transactional(AsyncConnection)
    async def create(self, table: str, name: str, placeholder: str) -> None:
        await self.db.execute(f"INSERT INTO {table} (name) VALUES ({placeholder})", (name,))

    @transactional(AsyncConnection)
    async def create_and_fail(self, table: str, name: str, placeholder: str) -> None:
        await self.create(table, name, placeholder)  # nested: it joins this transaction
        raise ValueError("error after the insert")

    @transactional(AsyncConnection)
    def sync_method(self) -> None:
        raise AssertionError("must not run: the connection is async")


@dataclass
class Setup:
    app: Application
    table: str
    placeholder: str


@pytest.fixture
def setup(tmp_path: Path) -> Iterator[Setup]:
    url = f"sqlite:///{tmp_path / 'test.db'}"
    app = Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": url}))
    table = f"users_{uuid.uuid4().hex[:8]}"
    _run(app, f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, name TEXT)")
    yield Setup(app, table, "?")
    _run(app, f"DROP TABLE {table}")


def _run(app: Application, sql: str) -> None:
    """Prepares the database with a sync connection."""
    db = app.resolve(Database).connect()
    db.execute(sql)
    db.commit()
    db.close()


async def test_query_commit_and_rollback(setup: Setup) -> None:
    table, s = setup.table, setup.placeholder
    async with setup.app.scope_async():
        repo = setup.app.resolve(UserRepository)
        await repo.create(table, "Ada", s)
        with pytest.raises(ValueError, match="error after the insert"):
            await repo.create_and_fail(table, "Bob", s)

    async with setup.app.scope_async():  # new request, new connection: Ada is there, Bob isn't
        db = setup.app.resolve(AsyncConnection)
        assert await db.fetch_all(f"SELECT id, name FROM {table}") == [{"id": 1, "name": "Ada"}]
        assert await db.fetch_one(f"SELECT name FROM {table} WHERE id = {s}", (1,)) == {"name": "Ada"}
        assert await db.fetch_one(f"SELECT name FROM {table} WHERE id = {s}", (99,)) is None
        assert await db.fetch_value(f"SELECT count(*) FROM {table} WHERE name LIKE 'A%'") == 1
        assert await db.fetch_value(f"SELECT name FROM {table} WHERE id = {s}", (99,)) is None


async def test_opened_at_first_use_and_closed_at_the_end_of_the_scope(setup: Setup) -> None:
    async with setup.app.scope_async():
        db = setup.app.resolve(AsyncConnection)
        assert db is setup.app.resolve(AsyncConnection)  # one per request
        assert db._raw is None  # pyright: ignore[reportPrivateUsage]  # no connection until needed
        await db.commit()  # without an open connection they do nothing
        await db.rollback()
        assert await db.fetch_value("SELECT 1") == 1
        assert db._raw is not None  # pyright: ignore[reportPrivateUsage]
    assert db._raw is None  # pyright: ignore[reportPrivateUsage]  # closed by scope_async
    await db.aclose()  # already closed: does nothing


def test_in_a_sync_method_it_raises_a_clear_error(setup: Setup) -> None:
    with setup.app.scope(), pytest.raises(AsyncResourceError):
        setup.app.resolve(UserRepository).sync_method()


def test_database_without_an_async_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Database, "async_drivers", {})
    with pytest.raises(ConfigError, match="has no async driver"):
        Database("sqlite:///:memory:").connect_async()


async def test_async_postgres_uses_psycopg(monkeypatch: pytest.MonkeyPatch) -> None:
    """psycopg faked: ``AsyncConnection.connect(url)`` receives the URL, no real server."""
    calls: list[str] = []

    class FakeAsyncConnection:
        @staticmethod
        async def connect(url: str) -> FakeAsyncConnection:
            calls.append(url)
            return FakeAsyncConnection()

        async def close(self) -> None:
            calls.append("close")

    fake = types.ModuleType("psycopg")
    fake.AsyncConnection = FakeAsyncConnection  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg", fake)
    db = Database("postgresql://db/app").connect_async()
    assert isinstance(await db.raw(), FakeAsyncConnection)
    await db.aclose()
    assert calls == ["postgresql://db/app", "close"]


async def test_async_postgres_without_the_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "psycopg", types.ModuleType("psycopg"))
    db = Database("postgresql://user:secret@db/app")  # the package is there: the check passes
    monkeypatch.setitem(sys.modules, "psycopg", None)  # ... but then the import fails
    with pytest.raises(ConfigError, match=r"remige\[postgres\]") as error:
        await db.connect_async().fetch_value("SELECT 1")
    assert "secret" not in str(error.value)


async def test_insert_update_delete_without_sql(setup: Setup) -> None:
    table = setup.table
    async with setup.app.scope_async():
        db = setup.app.resolve(AsyncConnection)
        assert await db.insert(table, {"name": "Ada"}) == 1
        assert await db.insert(table, [{"name": "Bob"}, {"id": 10}]) == 2
        assert await db.insert(table, []) == 0
        assert await db.update(table, {"name": "Eva"}, where={"name": None}) == 1
        assert await db.delete(table, where={"name": ["Ada", "Bob"]}) == 2
        assert await db.fetch_all(f"SELECT id, name FROM {table}") == [{"id": 10, "name": "Eva"}]
        with pytest.raises(ValueError, match="Empty where"):
            await db.delete(table, where={})
        with pytest.raises(ValueError, match="no columns"):
            await db.update(table, {}, where={"id": 10})


async def test_insert_update_delete_with_the_driver_placeholder() -> None:
    """A fake async connection records the SQL: the placeholder is the driver's."""
    queries: list[tuple[str, object]] = []

    class FakeCursor:
        description = None
        rowcount = 3

        async def fetchall(self) -> list[object]:
            return []

        async def fetchone(self) -> object:
            return None

    class FakeRaw:
        async def execute(self, sql: str, params: object = None) -> FakeCursor:
            queries.append((sql, params))
            return FakeCursor()

        async def commit(self) -> None: ...
        async def rollback(self) -> None: ...
        async def close(self) -> None: ...

    async def open_raw() -> FakeRaw:
        return FakeRaw()

    db = AsyncConnection(open_raw, placeholder="%s")
    assert await db.insert('t"x', [{"a": 1}, {"b": 2}]) == 2
    assert await db.update("t", {"a": 1}, where={"b": None, "c": {5}}) == 3
    assert await db.delete("t", where={"a": 1}) == 3
    assert queries == [
        ('INSERT INTO "t""x" ("a") VALUES (%s)', [1]),
        ('INSERT INTO "t""x" ("b") VALUES (%s)', [2]),
        ('UPDATE "t" SET "a" = %s WHERE "b" IS NULL AND "c" IN (%s)', [1, 5]),
        ('DELETE FROM "t" WHERE "a" = %s', [1]),
    ]


async def test_read_then_write_while_another_connection_writes(tmp_path: Path) -> None:
    """As with Connection (#46): the transaction that has only read starts again, instead of failing."""
    database = Database(f"sqlite:///{tmp_path / 'app.sqlite3'}")
    setup = database.connect()
    setup.execute("CREATE TABLE t (x INTEGER)")
    setup.commit()
    setup.close()
    a, b = database.connect_async(), database.connect_async()

    await a.fetch_value("SELECT count(*) FROM t")
    await b.insert("t", {"x": 1})
    await b.commit()  # SQLITE_BUSY_SNAPSHOT for a, without the restart
    await a.insert("t", {"x": 2})
    await a.commit()

    await a.fetch_value("SELECT count(*) FROM t")
    await b.insert("t", {"x": 3})  # b holds the lock: SQLITE_BUSY for a, without the restart
    timer = threading.Timer(0.02, lambda: asyncio.run(b.commit()))
    timer.start()
    await a.insert("t", {"x": 4})
    await a.commit()
    timer.join()

    assert await a.fetch_value("SELECT count(*) FROM t") == 4
    await a.aclose()
    await b.aclose()


async def test_if_the_other_keeps_the_lock_the_error_comes_after_the_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connect = sqlite3.connect

    def fast(*args: Any, **kwargs: Any) -> sqlite3.Connection:  # 50 ms instead of 5 s
        connection: sqlite3.Connection = connect(*args, **{**kwargs, "timeout": 0.05})
        return connection

    monkeypatch.setattr(sqlite3, "connect", fast)
    database = Database(f"sqlite:///{tmp_path / 'app.sqlite3'}")
    setup = database.connect()
    setup.execute("CREATE TABLE t (x INTEGER)")
    setup.commit()
    setup.close()
    a, b = database.connect_async(), database.connect_async()
    await a.fetch_value("SELECT count(*) FROM t")
    await b.insert("t", {"x": 1})  # and keeps the lock

    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        await a.insert("t", {"x": 2})

    await b.rollback()
    await a.aclose()
    await b.aclose()
