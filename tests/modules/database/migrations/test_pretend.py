"""``--pretend``: the SQL the migrations would run, without touching the database."""

from __future__ import annotations

import sqlite3
import textwrap

import pytest

from remige import MigrationError
from remige.modules.database import Connection

from .helpers import CREATE_USERS, EMAIL, USERS, Project, migration_source

#: a migration with parameters: in the SQL file they become literals.
DATA = migration_source(
    "Data",
    'db.insert("users", [{"id": 1, "name": "O\'Brien"}])\n'
    'db.execute("UPDATE users SET name = ? WHERE id = ?", ("Ada is here", 1))',
    'db.execute("DELETE FROM users")',
)


def test_pretend_migrate_shows_the_sql_and_runs_nothing(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        assert project.migrator().pretend_migrate() == [
            (USERS, ["CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)"])
        ]
    assert project.tables() == []  # not even the migrations table
    with project.app.scope():
        assert project.migrator().pending() == [USERS]


def test_pretend_on_sqlite_uses_the_schema_without_the_data(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
        db = project.app.resolve(Connection)
        db.execute("INSERT INTO users (name) VALUES ('Ada')")
        db.commit()
    body = (
        'assert db.fetch_all("SELECT * FROM users") == []\n'
        'db.execute("""\n    UPDATE users\n    SET name = ?\n""", ("Grace",))\n'
        "db.commit()\ndb.rollback()\ndb.close()"
    )
    project.write(EMAIL, migration_source("Update", body))
    with project.app.scope():
        [(_, sql)] = project.migrator().pretend_migrate()
        assert project.app.resolve(Connection).fetch_all("SELECT name FROM users") == [{"name": "Ada"}]
    assert sql == ["SELECT * FROM users", "UPDATE users\nSET name = ?  -- parameters: ('Grace',)"]


def test_pretend_without_sqlite_only_records(fake_project: Project) -> None:
    body = (
        'assert db.fetch_all("SELECT * FROM users") == []\n'
        'assert db.fetch_one("SELECT 1") is None\n'
        'db.execute("CREATE TABLE users (id INTEGER)")\n'
        "db.commit()\ndb.rollback()\ndb.close()"
    )
    fake_project.write(EMAIL, migration_source("Update", body))
    with fake_project.app.scope():
        [(_, sql)] = fake_project.migrator().pretend_migrate()
    assert sql == ["SELECT * FROM users", "SELECT 1", "CREATE TABLE users (id INTEGER)"]


def test_pretend_rollback(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
        assert project.migrator().pretend_rollback() == [(USERS, ["DROP TABLE users"])]
        assert project.migrator().pretend_rollback(steps=5) == [(USERS, ["DROP TABLE users"])]
    assert project.tables() == ["users"]  # still there


def test_pretend_with_a_migration_that_fails(project: Project) -> None:
    project.write(USERS, migration_source("Broken", 'raise RuntimeError("boom")'))
    with project.app.scope(), pytest.raises(MigrationError, match="boom"):
        project.migrator().pretend_migrate()


def test_pretend_rollback_with_the_deleted_file(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
    (project.folder / f"{USERS}.py").unlink()
    with project.app.scope(), pytest.raises(MigrationError, match="no longer exists"):
        project.migrator().pretend_rollback()


# -- --pretend --output: the SQL file ----------------------------------------------------


def test_migrate_script_on_sqlite(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
    project.write(EMAIL, DATA)
    with project.app.scope():
        sql = project.migrator().migrate_script()
    assert sql == textwrap.dedent(f"""\
        -- remige: dialect=sqlite
        -- remige migrate --pretend --output: 1 migration.

        PRAGMA foreign_keys = OFF;
        BEGIN;
        CREATE TABLE IF NOT EXISTS migrations (migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL);

        -- {EMAIL}
        INSERT INTO "users" ("id", "name") VALUES (1, 'O''Brien');
        UPDATE users SET name = 'Ada is here' WHERE id = 1;
        INSERT INTO migrations (migration, batch) VALUES ('{EMAIL}', 2);

        COMMIT;
        PRAGMA foreign_keys = ON;
        """)
    with project.app.scope():
        assert project.migrator().pending() == [EMAIL]  # the file hasn't run

    # run with sqlite3, it does what migrate would have done
    db = sqlite3.connect(project.folder.parent / "test.db")
    db.executescript(sql)
    db.close()
    with project.app.scope():
        assert project.migrator().ran() == {USERS: 1, EMAIL: 2}
        assert project.app.resolve(Connection).fetch_all("SELECT * FROM users") == [
            {"id": 1, "name": "Ada is here"}
        ]


def test_migrate_script_with_nothing_to_migrate(project: Project) -> None:
    with project.app.scope():
        sql = project.migrator().migrate_script("sqlite")
    assert "-- remige migrate --pretend --output: 0 migrations." in sql
    assert sql.endswith(
        "BEGIN;\nCREATE TABLE IF NOT EXISTS migrations "
        "(migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL);\n\n"
        "COMMIT;\nPRAGMA foreign_keys = ON;\n"
    )


def test_migrate_script_for_another_database_contains_all_the_migrations(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
    project.write(EMAIL, DATA)
    with project.app.scope():
        sql = project.migrator().migrate_script("postgresql")
    assert sql == textwrap.dedent(f"""\
        -- remige: dialect=postgresql
        -- remige migrate --pretend --output: 2 migrations.

        BEGIN;
        CREATE TABLE IF NOT EXISTS migrations (migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL);

        -- {USERS}
        CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT);
        INSERT INTO migrations (migration, batch) VALUES ('{USERS}', 1);

        -- {EMAIL}
        INSERT INTO "users" ("id", "name") VALUES (1, 'O''Brien');
        UPDATE users SET name = 'Ada is here' WHERE id = 1;
        INSERT INTO migrations (migration, batch) VALUES ('{EMAIL}', 1);

        COMMIT;
        """)
    assert "PRAGMA" not in sql


def test_migrate_script_for_sqlite_from_another_database_starts_empty(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()  # users is already in the real database
        migrator = project.migrator()
        monkeypatch.setattr(migrator.database, "scheme", "postgresql")
        sql = migrator.migrate_script("sqlite")
    assert "-- remige: dialect=sqlite\n" in sql
    assert "PRAGMA foreign_keys = OFF;" in sql
    # in the empty copy the CREATE TABLE succeeds, and is recorded in the first batch
    assert (
        f"CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT);\n"
        f"INSERT INTO migrations (migration, batch) VALUES ('{USERS}', 1);" in sql
    )


def test_pretend_migrate_for_another_database(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
    project.write(EMAIL, DATA)
    with project.app.scope():
        assert project.migrator().pretend_migrate() == [
            (
                EMAIL,
                [
                    'INSERT INTO "users" ("id", "name") VALUES (?, ?)  -- parameters: [1, "O\'Brien"]',
                    "UPDATE users SET name = ? WHERE id = ?  -- parameters: ('Ada is here', 1)",
                ],
            )
        ]
        other = project.migrator().pretend_migrate("postgresql")
    assert [name for name, _ in other] == [USERS, EMAIL]
    assert (
        other[1][1][0] == 'INSERT INTO "users" ("id", "name") VALUES (%s, %s)  -- parameters: [1, "O\'Brien"]'
    )
    assert project.tables() == ["users"]


def test_rollback_script(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    project.write(EMAIL, DATA)
    with project.app.scope():
        project.migrator().migrate()
        assert project.migrator().rollback_script(steps=1) == textwrap.dedent(f"""\
            -- remige: dialect=sqlite
            -- remige migrate:rollback --pretend --output: 1 migration.

            PRAGMA foreign_keys = OFF;
            BEGIN;

            -- {EMAIL}
            DELETE FROM users;
            DELETE FROM migrations WHERE migration = '{EMAIL}';

            COMMIT;
            PRAGMA foreign_keys = ON;
            """)
        sql = project.migrator().rollback_script()
    assert "2 migrations." in sql
    assert sql.index(f"-- {EMAIL}") < sql.index(f"-- {USERS}")
    db = sqlite3.connect(project.folder.parent / "test.db")
    db.executescript(sql)
    db.close()
    assert project.tables() == []
    with project.app.scope():
        assert project.migrator().ran() == {}
