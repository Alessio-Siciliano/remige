"""The schema builder in migrations: ``self.schema``, ``--pretend`` and foreign keys on SQLite."""

from __future__ import annotations

from typing import Any

import pytest

from remige import MigrationError
from remige.modules.database import Connection, Migration

from .helpers import Project, migration_source

CREATE = migration_source(
    "CreateTables",
    'with self.schema.create("teams") as table:\n'
    "    table.id()\n"
    '    table.string("name")\n'
    'with self.schema.create("users") as table:\n'
    "    table.id()\n"
    '    table.foreign_id("team_id").references("teams").cascade_on_delete()\n'
    '    table.text("price").nullable()',
    'with self.schema.table("users") as table:\n'
    "                    table.drop()\n"
    '                with self.schema.table("teams") as table:\n'
    "                    table.drop()",  # down() is indented again
)
CHANGE = migration_source(
    "ChangeTables",
    'with self.schema.table("teams") as table:\n'
    '    table.string("name", 50).change()\n'
    'with self.schema.table("users") as table:\n'
    '    table.integer("price").nullable().change().using("trim(price)")',
    'with self.schema.table("users") as table:\n                    table.text("price").nullable().change()',
)
FIRST = "2026_01_01_000000_create_tables"
SECOND = "2026_01_02_000000_change_tables"


def disable_foreign_keys(db: Connection) -> None:
    raw: Any = db.raw
    raw.autocommit = True
    raw.execute("PRAGMA foreign_keys = OFF")
    raw.autocommit = False


def test_migrations_use_the_schema_builder(project: Project) -> None:
    project.write(FIRST, CREATE)
    project.write(SECOND, CHANGE)
    with project.app.scope():
        assert project.migrator().migrate() == [FIRST, SECOND]
        db = project.app.resolve(Connection)
        assert db.fetch_value("SELECT type FROM pragma_table_info('users') WHERE name = 'price'") == "INTEGER"
        assert project.migrator().rollback() == [SECOND, FIRST]
    assert project.tables() == []


def test_pretend_shows_the_rebuild_too(project: Project) -> None:
    project.write(FIRST, CREATE)
    project.write(SECOND, CHANGE)
    with project.app.scope():
        [(_, create), (_, change)] = project.migrator().pretend_migrate()  # the second sees the first
        assert create[0].startswith('CREATE TABLE "teams"')
        assert change[0].startswith('CREATE TABLE "__remige_tmp_teams"')
        copy = 'INSERT INTO "__remige_tmp_users" ("id", "team_id", "price") '
        assert copy + 'SELECT "id", "team_id", trim(price)' in "\n".join(change)
    assert project.tables() == []  # the real database wasn't touched


def test_with_foreign_keys_on_the_rebuild_does_not_cascade_deletes(project: Project) -> None:
    project.write(FIRST, CREATE)
    with project.app.scope():
        db = project.app.resolve(Connection)
        assert db.fetch_value("PRAGMA foreign_keys") == 1  # on by default
        project.migrator().migrate()
        db.execute("INSERT INTO teams (name) VALUES ('a')")
        db.execute("INSERT INTO users (team_id, price) VALUES (1, ' 3 ')")
        db.commit()
        project.write(SECOND, CHANGE)  # rebuilds teams, which users references with ON DELETE CASCADE
        project.migrator().migrate()
        assert db.fetch_all("SELECT team_id, price FROM users") == [{"team_id": 1, "price": 3}]
        assert db.fetch_value("PRAGMA foreign_keys") == 1  # on again


def test_a_migration_that_breaks_references_fails(project: Project) -> None:
    project.write(FIRST, CREATE)
    broken = migration_source("Broken", 'db.execute("INSERT INTO users (team_id) VALUES (99)")')
    project.write(SECOND, broken)
    with project.app.scope():
        db = project.app.resolve(Connection)
        with pytest.raises(MigrationError, match="1 broken reference.*'users' references 'teams'"):
            project.migrator().migrate()
        assert db.fetch_value("SELECT count(*) FROM users") == 0  # rolled back
        assert project.migrator().pending() == [SECOND]
        assert db.fetch_value("PRAGMA foreign_keys") == 1


def test_with_foreign_keys_off_no_check(project: Project) -> None:
    """Whoever turns them off on the connection finds them off: the Migrator leaves them, checks nothing."""
    project.write(FIRST, CREATE)
    project.write(SECOND, migration_source("Broken", 'db.execute("INSERT INTO users (team_id) VALUES (99)")'))
    with project.app.scope():
        db = project.app.resolve(Connection)
        disable_foreign_keys(db)
        assert project.migrator().migrate() == [FIRST, SECOND]
        assert db.fetch_value("SELECT team_id FROM users") == 99
        assert db.fetch_value("PRAGMA foreign_keys") == 0


def test_schema_is_only_there_with_the_migrator() -> None:
    with pytest.raises(MigrationError, match="only available when the Migrator runs the migration"):
        _ = Migration().schema


def test_a_database_without_a_dialect(fake_project: Project) -> None:
    fake_project.write(FIRST, CREATE)
    with (
        fake_project.app.scope(),
        pytest.raises(MigrationError, match="has no dialect for the database 'fake'"),
    ):
        fake_project.migrator().pretend_migrate()


def test_on_another_database_migrations_leave_foreign_keys_alone(fake_project: Project) -> None:
    fake_project.write(FIRST, migration_source("Create", 'db.execute("CREATE TABLE t (x INTEGER)")'))
    with fake_project.app.scope():
        assert fake_project.migrator().migrate() == [FIRST]


def test_pretend_with_a_virtual_table(project: Project) -> None:
    with project.app.scope():
        db = project.app.resolve(Connection)
        db.execute("CREATE VIRTUAL TABLE search USING fts5(body)")  # creates its internal tables on its own
        db.commit()
    project.write(FIRST, CREATE)
    with project.app.scope():
        [(_, sql)] = project.migrator().pretend_migrate()
    assert sql[0].startswith('CREATE TABLE "teams"')
