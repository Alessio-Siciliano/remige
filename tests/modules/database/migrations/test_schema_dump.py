"""``schema:dump``: the schema in a file, loaded by ``migrate`` on an empty database.

SQLite really runs (in a temporary file); for PostgreSQL ``pg_dump`` and ``psql`` are
simulated: the tests check how they are called, without a server.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from remige import MigrationError
from remige.modules.database import Connection, Schema
from remige.modules.database.connection import Params
from remige.modules.database.migrations import MigrationRepository

from .helpers import CREATE_ORDERS, CREATE_USERS, ORDERS, USERS, Project


def test_dump_saves_schema_and_migrations_that_ran(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
        file, deleted = project.migrator().dump()
    assert file.name == "sqlite-schema.sql"
    content = file.read_text()
    assert "CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT);" in content
    assert "CREATE TABLE migrations" in content
    assert f"INSERT INTO migrations (migration, batch) VALUES ('{USERS}', 1);" in content
    assert deleted == []
    assert (project.folder / f"{USERS}.py").exists()


def test_prune_deletes_only_the_migrations_that_ran(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
    project.write(ORDERS, CREATE_ORDERS)  # pending: it stays
    with project.app.scope():
        _, deleted = project.migrator().dump(prune=True)
    assert deleted == [USERS]
    assert [f.stem for f in project.folder.glob("*.py")] == [ORDERS]


def test_on_an_empty_database_migrate_loads_the_schema_and_then_the_new_ones(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
        project.migrator().dump(prune=True)
    project.write(ORDERS, CREATE_ORDERS)
    with project.app.scope():
        migrator = project.migrator()
        dropped, ran = migrator.fresh()  # empty database, as for a new colleague
        assert migrator.loaded_schema == migrator.schema_file
        assert ran == [ORDERS]
        assert migrator.ran() == {USERS: 1, ORDERS: 2}
    assert project.tables() == ["orders", "users"]
    with project.app.scope():
        migrator = project.migrator()
        assert migrator.migrate() == []
        assert migrator.loaded_schema is None  # the database isn't empty: the schema isn't loaded again


def test_a_broken_schema_leaves_nothing(project: Project) -> None:
    with project.app.scope():
        migrator = project.migrator()
        migrator.schema_path.mkdir()
        migrator.schema_file.write_text("CREATE TABLE a (x INTEGER);\nNOT SQL;\n")
        with pytest.raises(MigrationError, match="Could not load the schema"):
            migrator.migrate()
    assert project.tables() == []


def test_file_name_per_database() -> None:
    assert Schema.database_name("sqlite") == "sqlite"
    assert Schema.database_name("postgres") == "postgresql"
    assert Schema.database_name("postgresql") == "postgresql"
    assert Schema.database_name("mysql") == "mysql"  # no dialect: the name in the URL


# -- PostgreSQL and other databases: no server ----------------------------------------------


class FakeConnection(Connection):
    def __init__(self) -> None:
        self.query: list[str] = []
        self.commits = 0

    def fetch_value(self, sql: str, params: Params = ()) -> Any:
        self.query.append(sql)
        return "public" if "current_schema" in sql else 1

    def commit(self) -> None:
        self.commits += 1


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Replaces ``subprocess.run``: records the commands and answers like pg_dump."""
    log: list[dict[str, Any]] = []

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        log.append({"command": command, **options})
        return subprocess.CompletedProcess(command, 0, stdout="CREATE TABLE public.users ();\n", stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    return log


def test_dump_postgres_uses_pg_dump_with_the_password_in_the_environment(calls: list[dict[str, Any]]) -> None:
    url = "postgresql://user:s%40cret@db:5432/app"
    content = Schema(FakeConnection(), "postgresql").dump(url, "migrations", {"2026_x": 3})
    [call] = calls
    assert call["command"][0] == "pg_dump"
    assert "--schema-only" in call["command"]
    assert call["command"][-2:] == ["--dbname", "postgresql://user@db:5432/app"]  # no password
    assert call["env"]["PGPASSWORD"] == "s@cret"
    assert "CREATE TABLE public.users ();" in content
    assert """INSERT INTO "public"."migrations" (migration, batch) VALUES ('2026_x', 3);""" in content


def test_load_postgres_uses_psql_in_a_transaction(calls: list[dict[str, Any]]) -> None:
    db = FakeConnection()
    Schema(db, "postgres").load("postgres://db/app", "...", "schema.sql")
    [call] = calls
    assert call["command"][0] == "psql"
    assert {"--single-transaction", "ON_ERROR_STOP=1", "schema.sql"} <= set(call["command"])
    assert call["command"][-2:] == ["--dbname", "postgres://db/app"]
    assert db.commits == 1  # the reading transaction is closed before psql


def test_without_the_postgres_client(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError("pg_dump")

    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(MigrationError, match="postgresql-client"):
        Schema(FakeConnection(), "postgresql").dump("postgresql://db/app", "migrations", {})


def test_postgres_client_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fails(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="server version mismatch\n")

    monkeypatch.setattr(subprocess, "run", fails)
    with pytest.raises(MigrationError, match="'pg_dump' failed: server version mismatch"):
        Schema(FakeConnection(), "postgresql").dump("postgresql://db/app", "migrations", {})


def test_existing_table_on_postgres() -> None:
    db = FakeConnection()
    assert MigrationRepository(db, "postgresql", "migrations").exists()
    assert "pg_tables" in db.query[0]


def test_other_databases(tmp_path: Path) -> None:
    db = FakeConnection()
    assert MigrationRepository(db, "mysql", "migrations").exists()
    assert "information_schema.tables" in db.query[0]
    with pytest.raises(MigrationError, match="schema:dump is not supported"):
        Schema(db, "mysql").dump("mysql://db/app", "migrations", {})
    with pytest.raises(MigrationError, match="is not supported"):
        Schema(db, "mysql").load("mysql://db/app", "...", "schema.sql")


def test_a_dialect_without_dump(monkeypatch: pytest.MonkeyPatch) -> None:
    """A database with a dialect but without ``dump_schema``: the dialect says so."""
    from remige.modules.database import Dialect

    class MyDialect(Dialect):
        name = "mydb"

    monkeypatch.setitem(Schema.dialects, "mydb", MyDialect)
    db = FakeConnection()
    with pytest.raises(MigrationError, match="schema:dump is not supported for the database 'mydb'"):
        Schema(db, "mydb").dump("mydb://x", "migrations", {})
    with pytest.raises(MigrationError, match="Loading the schema is not supported for the database 'mydb'"):
        Schema(db, "mydb").load("mydb://x", "", "schema.sql")
    assert MyDialect(db, db).schema_table("migrations") == "migrations"
