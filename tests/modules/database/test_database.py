"""Tests of the drivers: the ``Database`` registry, required packages and PostgreSQL with a fake psycopg."""

from __future__ import annotations

import sqlite3
import sys
import threading
import types
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from remige import Application, Config, ConfigError, DatabaseProvider
from remige.modules.database import Database, ForeignKeyViolation
from remige.modules.database import database as database_module
from remige.modules.database.database import connect_postgres


@pytest.fixture
def without_psycopg(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fakes the ``remige[postgres]`` extra not installed: ``None`` in sys.modules makes the import fail."""
    monkeypatch.setitem(cast(dict[str, Any], sys.modules), "psycopg", None)


@pytest.fixture
def isolated_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """The drivers registered in the test disappear at the end: it works on copies of the registries."""
    monkeypatch.setattr(Database, "drivers", dict(Database.drivers))
    monkeypatch.setattr(Database, "requirements", dict(Database.requirements))


def test_unknown_driver() -> None:
    with pytest.raises(ConfigError, match="mysql") as error:
        Database("mysql://user:secret@localhost/app")
    assert "secret" not in str(error.value)  # the password doesn't end up in the logs
    with pytest.raises(ConfigError, match="mysql://localhost/app"):
        Database("mysql://localhost/app")  # without a password the URL is shown in full


@pytest.mark.usefixtures("isolated_registry")
def test_the_driver_package_is_checked_without_importing_it() -> None:
    Database.register_driver("probe", lambda url: sqlite3.connect(":memory:"), requires=("json", "-"))
    with pytest.MonkeyPatch.context() as mp:  # on exit json goes back into sys.modules
        mp.delitem(sys.modules, "json", raising=False)
        Database("probe://db")
        assert "json" not in sys.modules

    Database.requirements["probe"] = ("missing_package", "pip install missing-package")
    with pytest.raises(ConfigError, match="pip install missing-package"):
        Database("probe://db")


# --- PostgreSQL without a server: psycopg is faked -------------------------------------------


@pytest.mark.parametrize("url", ["postgresql://u:p@db:5432/app", "postgres://db/app"])
def test_uses_psycopg_with_the_url(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    fake_psycopg = types.ModuleType("psycopg")
    calls: list[str] = []

    def connect(url: str) -> sqlite3.Connection:
        calls.append(url)
        return sqlite3.connect(":memory:")

    fake_psycopg.connect = connect  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg", fake_psycopg)

    db = Database(url).connect()
    assert db.fetch_value("SELECT 1") == 1
    db.close()
    assert calls == [url]


@pytest.mark.usefixtures("without_psycopg")
def test_without_the_extra_it_says_what_to_install() -> None:
    with pytest.raises(ConfigError, match=r"remige\[postgres\]") as error:
        connect_postgres("postgresql://user:secret@db/app")
    assert "secret" not in str(error.value)


@pytest.mark.usefixtures("without_psycopg")
def test_without_the_extra_the_application_does_not_start() -> None:
    config = Config({"DATABASE_URL": "postgresql://user:secret@db/app"})
    with pytest.raises(ConfigError, match=r"remige\[postgres\]") as error:
        Application(providers=[DatabaseProvider], config=config)
    assert "secret" not in str(error.value)


def test_sqlite_writes_dates_without_warnings() -> None:
    """sqlite3's date adapters are deprecated since Python 3.12: Remige has its own, which
    write the same text, so databases already written read as before."""
    db = Database("sqlite:///:memory:").connect()
    db.execute("CREATE TABLE events (day DATE, at DATETIME, at_utc DATETIME)")
    # in Remige's tests every warning is an error (filterwarnings in pyproject.toml): with the
    # deprecated adapters this insert would fail
    db.insert(
        "events",
        {
            "day": date(2026, 12, 14),
            "at": datetime(2026, 12, 14, 9, 30, 0, 123456),
            "at_utc": datetime(2026, 12, 14, 9, 30, tzinfo=UTC),
        },
    )
    assert db.fetch_one("SELECT * FROM events") == {
        "day": "2026-12-14",
        "at": "2026-12-14 09:30:00.123456",
        "at_utc": "2026-12-14 09:30:00+00:00",
    }
    db.close()


def test_sqlite_in_a_file_uses_wal(tmp_path: Path) -> None:
    """An SQLite file switches to WAL mode; in memory it isn't needed (and isn't possible)."""
    db = Database(f"sqlite:///{tmp_path / 'app.sqlite3'}").connect()
    assert db.fetch_value("PRAGMA journal_mode") == "wal"
    db.close()
    memory = Database("sqlite:///:memory:").connect()
    assert memory.fetch_value("PRAGMA journal_mode") == "memory"
    memory.close()


def open_together(database: Database, count: int) -> list[object]:
    """Opens ``count`` connections at the same moment, each in its own thread: the journal mode
    each one sees, or the error it got."""
    together = threading.Barrier(count)
    outcomes: list[object] = []

    def open_one() -> None:
        together.wait()
        try:
            db = database.connect()
            outcomes.append(db.fetch_value("PRAGMA journal_mode"))
            db.close()
        except sqlite3.Error as error:
            outcomes.append(error)

    threads = [threading.Thread(target=open_one) for _ in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return outcomes


def test_sqlite_connections_opened_together_on_a_new_file(tmp_path: Path) -> None:
    """Switching to WAL needs the file all to itself, and SQLite doesn't wait: without retrying, one
    of the connections opened together on a new file got "database is locked" (API, worker and
    scheduler starting together; the health checks, which run in parallel)."""
    for number in range(20):
        database = Database(f"sqlite:///{tmp_path / f'new-{number}.sqlite3'}")
        assert open_together(database, 6) == ["wal"] * 6


def busy_file(path: Path) -> sqlite3.Connection:
    """A file in the classic journal mode, with a read in progress: nobody can change its mode."""
    reader = sqlite3.connect(path, autocommit=False, check_same_thread=False)
    reader.execute("CREATE TABLE t (x INTEGER)")
    reader.commit()
    reader.execute("SELECT * FROM t").fetchall()  # the read transaction stays open
    return reader


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[sqlite3.Connection]:
    """The connections opened by the driver, with SQLite's wait cut to 10 ms: so it's Remige's
    driver that retries, and the test doesn't wait the default 5 seconds."""
    connections: list[sqlite3.Connection] = []
    connect = sqlite3.connect

    def record(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connections.append(connect(*args, **{**kwargs, "timeout": 0.01}))
        return connections[-1]

    monkeypatch.setattr(sqlite3, "connect", record)
    return connections


def test_sqlite_waits_for_the_file_to_be_free_to_switch_to_wal(
    tmp_path: Path, opened: list[sqlite3.Connection]
) -> None:
    reader = busy_file(tmp_path / "app.sqlite3")
    threading.Timer(0.1, reader.close).start()  # the read ends shortly

    db = Database(f"sqlite:///{tmp_path / 'app.sqlite3'}").connect()

    assert db.fetch_value("PRAGMA journal_mode") == "wal"
    db.close()


def test_sqlite_if_the_file_stays_busy_the_connection_is_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opened: list[sqlite3.Connection]
) -> None:
    reader = busy_file(tmp_path / "app.sqlite3")
    monkeypatch.setattr(database_module, "_WAL_WAIT", 0.05)

    with pytest.raises(sqlite3.OperationalError, match="locked"):
        Database(f"sqlite:///{tmp_path / 'app.sqlite3'}").connect()

    connection = opened[-1]  # the driver's (the first is the reader)
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):  # closed, not left to the garbage collector
        connection.execute("SELECT 1")
    reader.close()


def test_sqlite_readers_do_not_block_writers(tmp_path: Path) -> None:
    """#44: the connection that has only read keeps its transaction open (autocommit=False).

    Without WAL the commit of another connection on the same file would wait 5 seconds and
    end with "database is locked": that's what happened to the database queue, which saves
    the job with its own connection, when its caller had just read.
    """
    database = Database(f"sqlite:///{tmp_path / 'app.sqlite3'}")
    setup = database.connect()
    setup.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, payload TEXT)")
    setup.commit()
    setup.close()

    reader = database.connect()
    assert reader.fetch_value("SELECT COUNT(*) FROM jobs") == 0  # the transaction stays open
    writer = database.connect()
    writer.execute("PRAGMA busy_timeout = 100")  # if it were blocked, we'd know right away
    writer.insert("jobs", {"payload": "{}"})
    writer.commit()

    assert writer.fetch_value("SELECT COUNT(*) FROM jobs") == 1
    reader.close()
    writer.close()


def test_sqlite_a_double_quoted_name_is_never_a_string() -> None:
    """With an unknown column SQLite would compare the string 'nosuchcol': every row would match."""
    db = Database("sqlite:///:memory:").connect()
    try:
        db.execute("CREATE TABLE posts (id INTEGER PRIMARY KEY, author TEXT)")
        for author in ["ada", "bob", "eve"]:
            db.table("posts").insert({"author": author})
        posts = db.table("posts").where("nosuchcol", "nosuchcol")
        # recent SQLite versions write the name in quotes and add a hint: 'no such column: "nosuchcol" - ...'
        unknown = 'no such column: "?nosuchcol'
        with pytest.raises(sqlite3.OperationalError, match=unknown):
            posts.get()
        with pytest.raises(sqlite3.OperationalError, match=unknown):
            posts.update({"author": "mallory"})
        with pytest.raises(sqlite3.OperationalError, match=unknown):
            posts.delete()
        assert db.table("posts").order_by("id").pluck("author") == ["ada", "bob", "eve"]
        # strings between single quotes, and real columns between double quotes, work as before
        assert db.fetch_value("""SELECT COUNT(*) FROM "posts" WHERE "author" = 'ada'""") == 1
    finally:
        db.close()


def test_sqlite_turns_on_foreign_keys() -> None:
    """SQLite ignores them unless asked on every connection: Remige's driver does it."""
    db = Database("sqlite:///:memory:").connect()
    assert db.fetch_value("PRAGMA foreign_keys") == 1
    db.execute("CREATE TABLE teams (id INTEGER PRIMARY KEY)")
    db.execute("CREATE TABLE users (team_id INTEGER REFERENCES teams (id))")
    with pytest.raises(ForeignKeyViolation):
        db.execute("INSERT INTO users VALUES (9)")
    db.close()
