"""Tests of the connection: one per request, rows as dictionaries, transactions and rollback."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, ConfigError, DatabaseProvider, transactional
from remige.modules.database import Connection, Database
from remige.modules.database.connection import quote as connection_quote
from remige.modules.database.schema.dialects import SQLiteDialect


class UserRepository:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def create(self, name: str) -> None:
        self.db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT)")
        self.db.execute("INSERT INTO users (name) VALUES (?)", (name,))

    @transactional(Connection)
    def create_and_fail(self, name: str) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (name,))
        raise ValueError("error after the insert")

    def all(self) -> list[dict[str, Any]]:
        return self.db.fetch_all("SELECT id, name FROM users ORDER BY id")


@pytest.fixture
def sqlite_app(tmp_path: Path) -> Application:
    """An application with the database on a temporary SQLite file."""
    url = f"sqlite:///{tmp_path / 'test.db'}"
    return Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": url}))


def test_queries_with_rows_as_dictionaries(sqlite_app: Application) -> None:
    with sqlite_app.scope():
        sqlite_app.resolve(UserRepository).create("Ada")
    with sqlite_app.scope():  # new request, new connection: the data was saved
        repo = sqlite_app.resolve(UserRepository)
        assert repo.all() == [{"id": 1, "name": "Ada"}]
        assert repo.db.fetch_one("SELECT name FROM users WHERE id = ?", (1,)) == {"name": "Ada"}
        assert repo.db.fetch_one("SELECT name FROM users WHERE id = ?", (99,)) is None
        assert repo.db.fetch_value("SELECT count(*) FROM users") == 1


def test_rollback_undoes_the_changes(sqlite_app: Application) -> None:
    with sqlite_app.scope():
        repo = sqlite_app.resolve(UserRepository)
        repo.create("Ada")
        with pytest.raises(ValueError, match="error after the insert"):
            repo.create_and_fail("Bob")
        assert [u["name"] for u in repo.all()] == ["Ada"]


def test_one_connection_per_scope_closed_at_the_end(sqlite_app: Application) -> None:
    with sqlite_app.scope():
        first = sqlite_app.resolve(Connection)
        assert first is sqlite_app.resolve(Connection)
    with sqlite_app.scope():
        assert sqlite_app.resolve(Connection) is not first
    with pytest.raises(sqlite3.ProgrammingError):  # the first request's connection is closed
        first.execute("SELECT 1")


def test_in_memory_url() -> None:
    db = Database("sqlite:///:memory:").connect()
    assert db.fetch_value("SELECT 1 + 1") == 2
    db.close()


def test_query_without_parameters_with_a_percent_sign() -> None:
    db = Database("sqlite:///:memory:").connect()
    assert db.fetch_value("SELECT 'discount 10%'") == "discount 10%"
    db.close()


def test_configuration_errors_stop_the_startup() -> None:
    with pytest.raises(ConfigError, match="mysql"):
        Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": "mysql://db/app"}))


# -- insert, update and delete without SQL --------------------------------------


@pytest.fixture
def db() -> Iterator[Connection]:
    """An in-memory SQLite connection with the ``settings`` table."""
    conn = Database("sqlite:///:memory:").connect()
    conn.execute('CREATE TABLE settings (id INTEGER PRIMARY KEY, "key" TEXT, value TEXT)')
    yield conn
    conn.close()


def _rows(db: Connection) -> list[dict[str, Any]]:
    return db.fetch_all('SELECT "key", value FROM settings ORDER BY id')


def test_insert_one_row_or_a_list(db: Connection) -> None:
    assert db.insert("settings", {"key": "language", "value": "it"}) == 1
    assert db.insert("settings", [{"key": "theme", "value": "dark"}, {"key": "timezone"}]) == 2
    assert db.insert("settings", []) == 0  # no rows: no query
    assert _rows(db) == [
        {"key": "language", "value": "it"},
        {"key": "theme", "value": "dark"},
        {"key": "timezone", "value": None},  # rows with different columns: each with its own
    ]


def test_insert_of_a_row_without_columns(db: Connection) -> None:
    with pytest.raises(ValueError, match="a row without columns"):
        db.insert("settings", [{"key": "a"}, {}])


def test_update_and_delete_return_the_rows_changed(db: Connection) -> None:
    db.insert(
        "settings", [{"key": "language", "value": "it"}, {"key": "theme"}, {"key": "timezone", "value": "x"}]
    )
    assert db.update("settings", {"value": "en"}, where={"key": "language"}) == 1
    assert db.update("settings", {"value": "light"}, where={"value": None}) == 1  # IS NULL
    assert db.update("settings", {"value": "?"}, where={"key": "none"}) == 0
    assert _rows(db) == [
        {"key": "language", "value": "en"},
        {"key": "theme", "value": "light"},
        {"key": "timezone", "value": "x"},
    ]
    assert db.delete("settings", where={"key": ["language", "theme"], "value": ("en", "light")}) == 2
    assert db.delete("settings", where={"key": {"timezone"}}) == 1
    assert _rows(db) == []


def test_empty_where_and_values_are_errors(db: Connection) -> None:
    with pytest.raises(ValueError, match="Empty where"):
        db.delete("settings", where={})
    with pytest.raises(ValueError, match="Empty where"):
        db.update("settings", {"value": "x"}, where={})
    with pytest.raises(ValueError, match="the list of 'key' is empty"):
        db.delete("settings", where={"key": []})
    with pytest.raises(ValueError, match="no columns to update"):
        db.update("settings", {}, where={"key": "language"})


class FakeCursor:
    def __init__(self, log: list[tuple[str, Any]]) -> None:
        self.log = log
        self.rowcount = 7

    def execute(self, sql: str, params: Any = None) -> None:
        self.log.append((sql, params))


class FakeRaw:
    """A DB-API connection that records the queries instead of running them."""

    def __init__(self) -> None:
        self.queries: list[tuple[str, Any]] = []

    def cursor(self) -> FakeCursor:
        return FakeCursor(self.queries)

    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def close(self) -> None: ...


def test_sql_with_the_driver_placeholder_and_quoted_names() -> None:
    raw = FakeRaw()
    db = Connection(raw, placeholder="%s")
    assert db.insert('ta"b', {"a": 1, 'b"c': 2}) == 1
    assert db.update("t", {"a": 1}, where={"b": 2, "c": None, "d": [3, 4]}) == 7  # the driver's rowcount
    assert db.delete("t", where={"a": (1,)}) == 7
    assert raw.queries == [
        ('INSERT INTO "ta""b" ("a", "b""c") VALUES (%s, %s)', [1, 2]),
        ('UPDATE "t" SET "a" = %s WHERE "b" = %s AND "c" IS NULL AND "d" IN (%s, %s)', [1, 2, 3, 4]),
        ('DELETE FROM "t" WHERE "a" IN (%s)', [1]),
    ]


# -- SQLite: read and then write while another connection writes (#46) ---------------------------


class CountedConnection(sqlite3.Connection):
    """sqlite3's connection, counting the rollbacks: to see whether Remige retried."""

    rollbacks = 0

    def rollback(self) -> None:
        CountedConnection.rollbacks += 1
        super().rollback()


def shared_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wait: float) -> Database:
    """An SQLite file with the ``t`` table, to open with several connections, which wait for the
    write lock at most ``wait`` seconds."""
    connect = sqlite3.connect

    def with_wait(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection: sqlite3.Connection = connect(
            *args, **{**kwargs, "timeout": wait, "factory": CountedConnection}
        )
        return connection

    monkeypatch.setattr(sqlite3, "connect", with_wait)
    CountedConnection.rollbacks = 0
    return with_the_table(Database(f"sqlite:///{tmp_path / 'app.sqlite3'}"))


@pytest.fixture
def same_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Database:
    """The wait cut to 50 ms: a test that must fail doesn't wait the default 5 seconds."""
    return shared_file(tmp_path, monkeypatch, wait=0.05)


@pytest.fixture
def same_file_patient(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Database:
    """SQLite's normal wait, 5 seconds: for a test that must succeed. With 50 ms, on a busy
    machine (the CI) the thread that releases the lock may come after the end of the wait,
    and the test would fail without a real defect."""
    return shared_file(tmp_path, monkeypatch, wait=5.0)


def with_the_table(database: Database) -> Database:
    db = database.connect()
    db.execute("CREATE TABLE t (x INTEGER)")
    db.commit()
    db.close()
    return database


def test_read_then_write_after_another_connection_commits(same_file: Database) -> None:
    a, b = same_file.connect(), same_file.connect()
    read = a.fetch_value("SELECT count(*) FROM t")  # a's transaction stays open
    b.insert("t", {"x": 1})
    b.commit()

    a.insert("t", {"x": 2})  # before: "database is locked" (SQLITE_BUSY_SNAPSHOT)
    a.commit()

    assert read == 0  # read before b's commit: as on PostgreSQL in READ COMMITTED
    assert a.fetch_value("SELECT count(*) FROM t") == 2
    a.close()
    b.close()


def test_read_then_write_while_another_connection_writes(same_file_patient: Database) -> None:
    a, b = same_file_patient.connect(), same_file_patient.connect()
    timer = threading.Timer(0.02, b.commit)
    try:
        a.fetch_value("SELECT count(*) FROM t")
        b.insert("t", {"x": 1})  # b holds the write lock, and releases it in 20 ms
        timer.start()

        # without the retry: "database is locked" right away (SQLITE_BUSY), whatever the
        # wait, because SQLite doesn't make a transaction that has already read wait
        a.insert("t", {"x": 2})
        a.commit()

        timer.join()
        assert a.fetch_value("SELECT count(*) FROM t") == 2
    finally:
        timer.cancel()
        if timer.ident is not None:  # started: wait for it to finish before closing
            timer.join()
        a.close()
        b.close()


def test_if_the_other_keeps_the_lock_the_error_comes_after_the_wait(same_file: Database) -> None:
    a, b = same_file.connect(), same_file.connect()
    a.fetch_value("SELECT count(*) FROM t")
    b.insert("t", {"x": 1})  # b keeps the lock: the retry waits in vain too

    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        a.insert("t", {"x": 2})

    b.rollback()
    a.close()
    b.close()


def test_without_open_reads_the_finished_wait_stays_an_error(same_file: Database) -> None:
    a, b = same_file.connect(), same_file.connect()
    a.fetch_value("SELECT count(*) FROM t")
    a.commit()  # the read is closed: the next write waits its turn
    b.insert("t", {"x": 1})  # and b keeps the lock
    rollbacks_before = CountedConnection.rollbacks

    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        a.insert("t", {"x": 2})

    assert CountedConnection.rollbacks == rollbacks_before  # no retry
    b.rollback()
    a.close()
    b.close()


def test_many_connections_reading_and_writing_together(tmp_path: Path) -> None:
    """Like API, worker and scheduler: each one checks something and then writes. With SQLite's
    normal wait: whoever finds the lock taken queues up."""
    same_file = with_the_table(Database(f"sqlite:///{tmp_path / 'app.sqlite3'}"))
    together = threading.Barrier(8)
    errors: list[Exception] = []

    def work() -> None:
        db = same_file.connect()
        together.wait()
        for i in range(25):
            try:
                db.fetch_value("SELECT count(*) FROM t")
                db.insert("t", {"x": i})
                db.commit()
            except Exception as error:  # noqa: BLE001 - the test counts them
                errors.append(error)
                db.rollback()
        db.close()

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    db = same_file.connect()
    assert db.fetch_value("SELECT count(*) FROM t") == 200
    db.close()


def test_a_name_with_nul_is_refused(db: Connection) -> None:
    # no database accepts NUL in a name: a clear error instead of a driver error, or a name cut short
    for quote in (connection_quote, SQLiteDialect(db, db).quote):
        assert quote('a"b') == '"a""b"'
        with pytest.raises(ValueError, match=r"The name 'users\\x00' holds the NUL character"):
            quote("users\x00")
