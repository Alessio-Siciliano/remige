"""DataImporter: an SQL file run in a single transaction, only on the database it is written for."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from remige import DataTransferError
from remige.modules.database import Connection, Database
from remige.modules.database.data import DataImporter

from .conftest import create_tables

FILE = """\
-- remige: dialect=sqlite
PRAGMA foreign_keys = OFF;
BEGIN;
CREATE TABLE t (a INTEGER);
INSERT INTO t VALUES (1);
INSERT INTO t VALUES (2);
COMMIT;
PRAGMA foreign_keys = ON;
"""


def _tables(db: Connection) -> list[str]:
    rows = db.fetch_all("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")
    return [row["name"] for row in rows]


def test_runs_and_counts_the_statements(empty: Connection) -> None:
    assert DataImporter(empty, "sqlite").run(FILE) == 3  # without transaction and PRAGMA
    assert empty.fetch_all("SELECT a FROM t") == [{"a": 1}, {"a": 2}]
    empty.rollback()  # already committed
    assert empty.fetch_value("SELECT count(*) FROM t") == 2


def test_an_error_rolls_back_everything(empty: Connection) -> None:
    sql = "CREATE TABLE t (a INTEGER);\nINSERT INTO t VALUES (1);\nINSERT INTO missing VALUES (1);"
    with pytest.raises(DataTransferError, match=r"Import of data\.sql failed \(statement 3\): .*missing"):
        DataImporter(empty, "sqlite").run(sql, source="data.sql")
    assert _tables(empty) == []


def test_file_for_another_database(empty: Connection) -> None:
    sql = FILE.replace("dialect=sqlite", "dialect=postgresql")
    with pytest.raises(
        DataTransferError, match=r"x\.sql is SQL for postgresql, but the database is sqlite"
    ) as e:
        DataImporter(empty, "sqlite").run(sql, source="x.sql")
    assert "--dialect sqlite" in str(e.value)
    assert _tables(empty) == []  # stopped before running


def test_dialect_from_the_command_line_wins_over_the_header(empty: Connection) -> None:
    sql = FILE.replace("dialect=sqlite", "dialect=postgresql")
    assert DataImporter(empty, "sqlite").run(sql, dialect="sqlite") == 3
    with pytest.raises(DataTransferError, match="SQL for postgresql"):
        DataImporter(empty, "sqlite").run(FILE, dialect="postgres")


def test_unknown_database(empty: Connection) -> None:
    with pytest.raises(DataTransferError, match=r"SQL: unknown database 'mysql' \(available: postgres,"):
        DataImporter(empty, "sqlite").run("SELECT 1", dialect="mysql")


def test_without_a_header_it_runs(empty: Connection) -> None:
    assert DataImporter(empty, "sqlite").run("CREATE TABLE t (a INTEGER)") == 1
    assert _tables(empty) == ["t"]


def test_other_databases_without_foreign_key_check(empty: Connection) -> None:
    """Outside SQLite the foreign keys aren't suspended (the database here is just any SQLite)."""
    sql = FILE.replace("dialect=sqlite", "dialect=postgresql")
    assert DataImporter(empty, "postgresql").run(sql) == 3
    assert empty.fetch_value("SELECT count(*) FROM t") == 2


@pytest.fixture
def with_foreign_keys() -> Iterator[Connection]:
    """SQLite (foreign keys on, the default) with the teams/users tables, empty."""
    db = Database("sqlite:///:memory:").connect()
    create_tables(db)
    db.commit()
    yield db
    db.close()


def test_foreign_keys_suspended_during_the_import(with_foreign_keys: Connection) -> None:
    db = with_foreign_keys
    # the user before its team: with the check on it would fail right away
    sql = (
        "INSERT INTO users (id, name, points, team_id) VALUES (1, 'Ada', 1, 7);\n"
        "INSERT INTO teams (id, name) VALUES (7, 'Blue');"
    )
    assert DataImporter(db, "sqlite").run(sql) == 2
    assert db.fetch_value("PRAGMA foreign_keys") == 1  # restored
    assert db.fetch_value("SELECT team_id FROM users") == 7


def test_broken_references_at_the_end_roll_back_the_import(with_foreign_keys: Connection) -> None:
    db = with_foreign_keys
    sql = (
        "INSERT INTO teams (id, name) VALUES (1, 'Blue');\n"
        "INSERT INTO users (name, points, team_id) VALUES ('Ada', 1, 9);"
    )
    # the final check isn't a statement: no number
    with pytest.raises(DataTransferError, match=r"^Import of SQL failed: 1 broken reference"):
        DataImporter(db, "sqlite").run(sql)
    assert db.fetch_value("SELECT count(*) FROM teams") == 0
    assert db.fetch_value("PRAGMA foreign_keys") == 1


def test_error_before_any_statement_without_a_number(with_foreign_keys: Connection) -> None:
    """References already broken and a file without statements: the final check fails, not a statement."""
    db = with_foreign_keys
    db.raw.autocommit = True  # type: ignore[attr-defined]
    db.execute("PRAGMA foreign_keys = OFF")
    db.execute("INSERT INTO users (name, points, team_id) VALUES ('Ada', 1, 9)")
    db.execute("PRAGMA foreign_keys = ON")
    db.raw.autocommit = False  # type: ignore[attr-defined]
    with pytest.raises(DataTransferError, match=r"^Import of SQL failed: 1 broken reference"):
        DataImporter(db, "sqlite").run("-- only a comment\nBEGIN;\nCOMMIT;")


def test_several_files_in_a_single_transaction(with_foreign_keys: Connection) -> None:
    db = with_foreign_keys
    file = [
        ("001_teams.sql", "INSERT INTO teams (id, name) VALUES (1, 'Blue');"),
        (
            "002_users.sql",
            "INSERT INTO users (name, points, team_id) VALUES ('Ada', 1, 1);\nINSERT INTO x VALUES (1);",
        ),
    ]
    with pytest.raises(DataTransferError, match=r"^Import of 002_users\.sql failed \(statement 2\)"):
        DataImporter(db, "sqlite").run_scripts(file, name="export")
    assert db.fetch_value("SELECT count(*) FROM teams") == 0  # not even the first file stays

    file[1] = ("002_users.sql", "INSERT INTO users (name, points, team_id) VALUES ('Ada', 1, 9);")
    with pytest.raises(DataTransferError, match=r"^Import of export failed: 1 broken reference"):
        DataImporter(db, "sqlite").run_scripts(file, name="export")

    file[1] = ("002_users.sql", "-- remige: dialect=postgresql\nSELECT 1;")
    with pytest.raises(DataTransferError, match=r"002_users\.sql is SQL for postgresql"):
        DataImporter(db, "sqlite").run_scripts(file)
    assert db.fetch_value("SELECT count(*) FROM teams") == 0  # checked before running the first one


def test_every_way_of_writing_commit_is_skipped(empty: Connection) -> None:
    # before, COMMIT TRANSACTION ran: the first row stayed, and the error was "no transaction is active"
    sql = (
        "CREATE TABLE t (a INTEGER);\nINSERT INTO t VALUES (1);\nCOMMIT TRANSACTION;\n"
        "INSERT INTO t VALUES (2);\nINSERT INTO missing VALUES (3);"
    )
    with pytest.raises(DataTransferError, match=r"Import of data\.sql failed \(statement 4\): .*missing"):
        DataImporter(empty, "sqlite").run(sql, source="data.sql")
    assert _tables(empty) == []  # nothing left: one transaction


def test_a_rollback_in_the_file_is_refused_before_running(empty: Connection) -> None:
    sql = "CREATE TABLE t (a INTEGER);\nINSERT INTO t VALUES (1);\nROLLBACK;\nINSERT INTO t VALUES (2);"
    with pytest.raises(DataTransferError, match=r"data\.sql: 'ROLLBACK' can't be in a file to import"):
        DataImporter(empty, "sqlite").run(sql, source="data.sql")
    assert _tables(empty) == []  # refused before running anything
