"""The Migrator: running in batches, rollback, refresh/fresh and errors."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, DatabaseProvider, MigrationError
from remige.modules.database import Connection, Database, Migrator, Params, PostgresDialect, Schema
from remige.modules.database.connection import quote

from .helpers import (
    ADD_EMAIL,
    CREATE_ORDERS,
    CREATE_USERS,
    EMAIL,
    ORDERS,
    USERS,
    Project,
    migration_source,
)

# -- running and rolling back ---------------------------------------------------------


def test_migrate_runs_in_order_and_only_once(project: Project) -> None:
    project.write(EMAIL, ADD_EMAIL)  # depends on the first one: the order matters
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        assert project.migrator().migrate() == [USERS, EMAIL]
        assert project.migrator().migrate() == []  # nothing new
        assert project.migrator().ran() == {USERS: 1, EMAIL: 1}
    assert project.tables() == ["users"]


def test_each_migrate_creates_a_batch_and_rollback_undoes_the_last(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
    project.write(ORDERS, CREATE_ORDERS)
    with project.app.scope():
        project.migrator().migrate()
        assert project.migrator().ran() == {USERS: 1, ORDERS: 2}
    assert project.tables() == ["orders", "users"]

    with project.app.scope():
        assert project.migrator().rollback() == [ORDERS]
        assert project.migrator().pending() == [ORDERS]
    assert project.tables() == ["users"]


def test_rollback_with_step_undoes_the_last_n_migrations(project: Project) -> None:
    """``--step N`` counts migrations, not batches."""
    project.write(USERS, CREATE_USERS)
    project.write(EMAIL, ADD_EMAIL)
    project.write(ORDERS, CREATE_ORDERS)
    with project.app.scope():
        project.migrator().migrate()  # all in batch 1
        assert project.migrator().rollback(steps=2) == [ORDERS, EMAIL]
        assert project.migrator().ran() == {USERS: 1}
        with pytest.raises(ValueError, match="at least 1"):
            project.migrator().rollback(steps=0)


def test_migrate_with_step_puts_each_migration_in_its_own_batch(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    project.write(ORDERS, CREATE_ORDERS)
    with project.app.scope():
        project.migrator().migrate(step=True)
        assert project.migrator().ran() == {USERS: 1, ORDERS: 2}
        assert project.migrator().rollback() == [ORDERS]  # the last batch is a single migration


def test_reset_and_refresh(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
    project.write(ORDERS, CREATE_ORDERS)
    with project.app.scope():
        project.migrator().migrate()
        assert project.migrator().refresh() == ([ORDERS, USERS], [USERS, ORDERS])
        assert project.migrator().ran() == {USERS: 1, ORDERS: 1}
        assert project.migrator().refresh(steps=1) == ([ORDERS], [ORDERS])
        assert project.migrator().reset() == [ORDERS, USERS]
        assert project.migrator().reset() == []
    assert project.tables() == []


def test_fresh_drops_all_the_tables_without_using_down(project: Project) -> None:
    broken_down = migration_source(
        "CreateUsers",
        'db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")',
        'raise RuntimeError("never")',
    )
    project.write(USERS, broken_down)
    with project.app.scope():
        project.migrator().migrate()
        db = project.app.resolve(Connection)
        db.execute("CREATE TABLE temporary (id INTEGER)")  # created by hand, outside the migrations
        db.commit()
        dropped, ran = project.migrator().fresh()
    assert {"users", "temporary", project.table} <= set(dropped)
    assert ran == [USERS]
    assert project.tables() == ["users"]


def test_failed_migration_undoes_its_changes_and_stops_the_next_ones(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    create_and_fail = 'db.execute("CREATE TABLE temporary (id INTEGER)")\nraise RuntimeError("boom")'
    project.write("2026_01_02_000000_broken", migration_source("Broken", create_and_fail))
    project.write(ORDERS, CREATE_ORDERS)
    with project.app.scope(), pytest.raises(MigrationError) as error:
        project.migrator().migrate()
    assert str(error.value) == "The migration '2026_01_02_000000_broken' (up) failed: boom"
    # the first one stays, the failed migration's table doesn't, the third one didn't start
    assert project.tables() == ["users"]
    with project.app.scope():
        assert project.migrator().pending() == ["2026_01_02_000000_broken", ORDERS]


@pytest.mark.parametrize(
    ("change", "error", "hint"),
    [
        (
            'table.integer("age")',
            "Missing required value in users.age.",
            "The rows already in the table need a value: give a new column a default(...) or"
            " nullable(); before making a column required with change(), fill in the rows where"
            " it's empty.",
        ),
        (
            'table.unique("name")',
            "Duplicate value in users.name.",
            "If you're adding a unique constraint or a primary key, the rows already in the table"
            " have repeated values: fix them before adding the constraint.",
        ),
        (
            'table.check("length(name) > 3", name="name_length")',
            "Integrity constraint violated in table users (constraint name_length).",
            "If you're adding a constraint, the rows already in the table break it: fix them before"
            " adding the constraint.",
        ),
    ],
    ids=["not null", "unique", "check"],
)
def test_a_constraint_the_rows_break_says_what_to_do(
    project: Project, change: str, error: str, hint: str
) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
        db = project.app.resolve(Connection)
        db.execute("INSERT INTO users (name) VALUES ('Ada'), ('Ada')")
        db.commit()
    project.write(
        "2026_01_02_000000_constraint",
        migration_source("Constraint", f'with self.schema.table("users") as table:\n    {change}'),
    )
    with project.app.scope(), pytest.raises(MigrationError) as caught:
        project.migrator().migrate()
    prefix = "The migration '2026_01_02_000000_constraint' (up) failed: "
    assert str(caught.value) == f"{prefix}{error} {hint}"


def test_status(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
    project.write(ORDERS, CREATE_ORDERS)
    with project.app.scope():
        statuses = {s.name: (s.ran, s.batch) for s in project.migrator().status()}
    assert statuses == {USERS: (True, 1), ORDERS: (False, None)}


# -- errors -----------------------------------------------------------------------------


def test_missing_folder_is_not_an_error(project: Project) -> None:
    with project.app.scope():
        assert project.migrator().migrate() == []
        assert project.migrator().status() == []


def test_invalid_files(project: Project) -> None:
    project.write("_helper", "X = 1")  # ignored: starts with "_"
    project.write("2026_01_01_000000_empty", "X = 1")
    with project.app.scope(), pytest.raises(MigrationError, match="exactly one subclass"):
        project.migrator().migrate()
    (project.folder / "2026_01_01_000000_empty.py").unlink()
    project.write("2026-01-01 with spaces", CREATE_USERS)
    with project.app.scope(), pytest.raises(MigrationError, match="Invalid migration name"):
        project.migrator().migrate()


@pytest.mark.parametrize(
    ("up", "down", "operation"),
    [("super().up(db)", "pass", "migrate"), ("pass", "super().down(db)", "rollback")],
)
def test_migration_without_up_or_down(project: Project, up: str, down: str, operation: str) -> None:
    project.write("2026_01_01_000000_incomplete", migration_source("Incomplete", up, down))
    with project.app.scope():
        if operation == "rollback":
            project.migrator().migrate()
        with pytest.raises(MigrationError, match="up|down"):
            getattr(project.migrator(), operation)()


def test_file_deleted_after_running(project: Project) -> None:
    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
    (project.folder / f"{USERS}.py").unlink()
    with project.app.scope(), pytest.raises(MigrationError, match="no longer exists"):
        project.migrator().rollback()


def test_table_with_an_invalid_name(tmp_path: Path) -> None:
    config = Config(
        {"DATABASE_URL": "sqlite:///:memory:", "MIGRATIONS_TABLE": "migrations; DROP TABLE users"}
    )
    app = Application(providers=[DatabaseProvider], config=config)
    with app.scope(), pytest.raises(MigrationError, match="MIGRATIONS_TABLE"):
        app.resolve(Migrator)


def test_fresh_on_an_unsupported_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = Config({"DATABASE_URL": f"sqlite:///{tmp_path / 'x.db'}"})
    app = Application(providers=[DatabaseProvider], config=config)
    with app.scope():
        migrator = app.resolve(Migrator)
        monkeypatch.setattr(migrator.database, "scheme", "mysql")
        with pytest.raises(MigrationError, match="isn't supported"):
            migrator.fresh()


def test_fresh_that_fails_undoes_everything(project: Project) -> None:
    class BrokenConnection(Connection):
        def execute(self, sql: str, params: Params = ()) -> Any:
            if sql.startswith("DROP"):
                raise RuntimeError("permission denied")
            return super().execute(sql, params)

    project.write(USERS, CREATE_USERS)
    with project.app.scope():
        project.migrator().migrate()
        migrator = project.migrator()
        migrator.db = BrokenConnection(migrator.db.raw)
        with pytest.raises(MigrationError, match="permission denied"):
            migrator.fresh()
    assert project.tables() == ["users"]


def test_fresh_on_postgres_uses_pg_tables_and_cascade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The PostgreSQL branch of ``fresh()``, with a fake connection: no real server."""

    class FakeConnection(Connection):
        def __init__(self) -> None:
            self.executed: list[str] = []

        def fetch_all(self, sql: str, params: Params = (), *, into: Any = None) -> Any:
            self.executed.append(sql)
            return [{"tablename": "users"}, {"tablename": 'odd"name'}] if "pg_tables" in sql else []

        def execute(self, sql: str, params: Params = ()) -> Any:
            self.executed.append(sql)

        def commit(self) -> None:
            self.executed.append("COMMIT")

    app = Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": "sqlite:///:memory:"}))
    with app.scope():
        migrator = app.resolve(Migrator)
    monkeypatch.setattr(migrator.database, "scheme", "postgresql")
    fake = FakeConnection()
    migrator.db = fake
    monkeypatch.setattr(migrator, "migrate", lambda: [])

    assert migrator.fresh() == (["users", 'odd"name'], [])
    assert fake.executed[1:] == ['DROP TABLE IF EXISTS "users", "odd""name" CASCADE', "COMMIT"]


# -- generate (schema:import) ---------------------------------------------------------

NOW = datetime(2026, 5, 6, 7, 8, 9)
TABLES = (
    "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, email VARCHAR(80) NOT NULL);\n"
    "CREATE TABLE posts (id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id BIGINT NOT NULL, title TEXT, CONSTRAINT posts_user_id_foreign "
    "FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE);\n"
)


def create_tables(project: Project, sql: str = TABLES) -> None:
    with project.app.scope():
        db = project.app.resolve(Connection)
        for statement in sql.split(";\n"):
            if statement.strip():
                db.execute(statement)
        db.commit()


def test_generate_from_the_database_records_it_as_ran(project: Project) -> None:
    project.write(USERS, CREATE_ORDERS)
    with project.app.scope():
        project.migrator().migrate()
    create_tables(project)
    with project.app.scope():
        file, tables, recorded = project.migrator().generate(now=NOW)
        assert file == project.folder / "2026_05_06_070809_import_schema.py"
        assert tables == ["orders", "users", "posts"]  # posts after users, which it references
        assert recorded
        assert project.migrator().ran() == {USERS: 1, file.stem: 2}
        assert project.migrator().pending() == []
    code = file.read_text()
    assert '"""The tables orders, users, posts: generated by `remige schema:import`."""' in code
    assert "class ImportSchema(Migration):" in code
    assert 'table.big_integer("user_id").references("users").cascade_on_delete()' in code
    assert '"migrations"' not in code

    # the migration creates the tables again as they were
    with project.app.scope():
        before = {t: Schema(project.app.resolve(Connection), "sqlite").inspect(t) for t in tables}
    project.folder.joinpath(f"{USERS}.py").unlink()
    with project.app.scope():
        assert project.migrator().fresh()[1] == [file.stem]
        after = {t: Schema(project.app.resolve(Connection), "sqlite").inspect(t) for t in tables}
    assert after == before


def test_generate_only_some_tables(project: Project) -> None:
    create_tables(project)
    with project.app.scope():
        file, tables, _ = project.migrator().generate("create_users_table", ["USERS"], now=NOW)
    assert tables == ["users"]
    assert file.name == "2026_05_06_070809_create_users_table.py"
    assert "class CreateUsersTable(Migration):" in file.read_text()
    assert "posts" not in file.read_text()


def test_generate_with_tables_that_dont_exist(project: Project) -> None:
    with project.app.scope(), pytest.raises(MigrationError, match="There are no tables"):
        project.migrator().generate()
    create_tables(project)
    with project.app.scope(), pytest.raises(MigrationError, match="The table 'orders' doesn't exist"):
        project.migrator().generate(tables=["users", "orders"])
    assert not project.folder.exists()


def test_generate_from_an_sql_file(project: Project, tmp_path: Path) -> None:
    file = tmp_path / "legacy.sql"
    file.write_text("-- remige: dialect=sqlite\n" + TABLES + "INSERT INTO users (email) VALUES ('a');\n")
    with project.app.scope():
        migration, tables, recorded = project.migrator().generate("legacy", file=file, now=NOW)
        assert (tables, recorded) == (["users", "posts"], False)
        assert project.migrator().pending() == [migration.stem]
    assert project.tables() == []  # the database wasn't touched
    with project.app.scope():
        assert project.migrator().migrate() == [migration.stem]
    assert project.tables() == ["posts", "users"]


def test_names_from_a_file_are_never_code(project: Project, tmp_path: Path) -> None:
    # someone else's dump: table names that would close the string, or the docstring, of the
    # generated migration and run their own code (on `migrate:rollback`, or as soon as it's imported)
    spy = tmp_path / "pwned"
    names = [
        f'x") + __import__("pathlib").Path({str(spy)!r}).touch() + ("',
        f'a""" + __import__("pathlib").Path({str(spy)!r}).touch() + """b',
        "line\nbreak",
    ]
    file = tmp_path / "dump.sql"
    file.write_text("".join(f"CREATE TABLE {quote(name)} (id INTEGER PRIMARY KEY);\n" for name in names))
    with project.app.scope():
        migration, tables, _ = project.migrator().generate("dump", file=file, dialect="sqlite", now=NOW)
    assert sorted(tables) == sorted(names)
    with project.app.scope():
        project.migrator().migrate()
    assert sorted(project.tables()) == sorted(names)  # the names are the tables' names, exactly
    with project.app.scope():
        project.migrator().rollback()
    assert project.tables() == []
    assert not spy.exists()


def test_a_file_doesnt_touch_the_disk(project: Project, tmp_path: Path) -> None:
    # the file is read in an in-memory database: it can't create or change other files
    target = tmp_path / "created.sqlite3"
    file = tmp_path / "legacy.sql"
    file.write_text(TABLES + f"ATTACH DATABASE '{target}' AS outside;\nCREATE TABLE outside.t (a);\n")
    with (
        project.app.scope(),
        pytest.raises(MigrationError, match="ATTACH, DETACH and VACUUM INTO aren't allowed"),
    ):
        project.migrator().generate(file=file, dialect="sqlite")
    file.write_text(TABLES + f"VACUUM INTO '{target}';\n")  # it writes a copy of the database
    with project.app.scope(), pytest.raises(MigrationError):
        project.migrator().generate(file=file, dialect="sqlite")
    assert not target.exists()


def test_a_file_with_a_rollback(project: Project, tmp_path: Path) -> None:
    file = tmp_path / "legacy.sql"
    file.write_text(TABLES + "ROLLBACK;\n")
    with project.app.scope(), pytest.raises(MigrationError, match="'ROLLBACK' can't be in a file to import"):
        project.migrator().generate(file=file, dialect="sqlite")


def test_generate_from_a_file_without_header_with_the_dialect(project: Project, tmp_path: Path) -> None:
    file = tmp_path / "legacy.sql"
    file.write_text(TABLES)
    with project.app.scope():
        _, tables, _ = project.migrator().generate(tables=["posts"], file=file, dialect="sqlite")
    assert tables == ["posts"]


def test_generate_from_a_file_with_errors(project: Project, tmp_path: Path) -> None:
    file = tmp_path / "broken.sql"
    file.write_text("CREATE TABLE users (id INTEGER PRIMARY KEY);\nCREATE TABLLE x (y);\n")
    with project.app.scope(), pytest.raises(MigrationError, match=r"broken\.sql: near \"TABLLE\""):
        project.migrator().generate(file=file)
    users_only = tmp_path / "users.sql"
    users_only.write_text("CREATE TABLE users (id INTEGER PRIMARY KEY);\n")
    # reading errors come through as they are
    with project.app.scope(), pytest.raises(MigrationError, match="The table 'posts' doesn't exist"):
        project.migrator().generate(tables=["posts"], file=users_only)


def test_a_file_reads_double_quoted_names_as_names(project: Project, tmp_path: Path) -> None:
    """Like the real database: "x" is a column, never the string 'x'."""
    file = tmp_path / "legacy.sql"
    file.write_text('CREATE TABLE users (name TEXT CHECK (name <> "admin"));\n')
    with project.app.scope(), pytest.raises(MigrationError, match=r'legacy\.sql: no such column: "?admin'):
        project.migrator().generate(file=file, dialect="sqlite")


def test_generate_from_a_file_for_another_database(project: Project, tmp_path: Path) -> None:
    file = tmp_path / "pg.sql"
    file.write_text("-- remige: dialect=postgresql\nCREATE TABLE users (id BIGSERIAL PRIMARY KEY);\n")
    with project.app.scope(), pytest.raises(MigrationError, match="it can only be read on SQLite"):
        project.migrator().generate(file=file)
    file.write_text("CREATE TABLE users (id BIGSERIAL PRIMARY KEY);\n")
    with project.app.scope(), pytest.raises(MigrationError, match="pg.sql is SQL for postgresql"):
        project.migrator().generate(file=file, dialect="postgres")
    assert project.tables() == []


class RecordingPostgres(Connection):
    """A fake PostgreSQL connection for ``_load_sql``: records the SQL, can fail on a query."""

    def __init__(self, fails_on: str = "") -> None:
        super().__init__(raw=None, placeholder="%s")  # type: ignore[arg-type]
        self.sql: list[str] = []
        self.fails_on = fails_on
        self.rolled_back = False

    def execute(self, sql: str, params: Any = ()) -> Any:
        if self.fails_on and self.fails_on in sql:
            raise RuntimeError("syntax")
        self.sql.append(sql)

    def rollback(self) -> None:
        self.rolled_back = True


def postgres_migrator(db: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Migrator:
    # the connection is fake: psycopg isn't needed, even if it isn't installed (as in the CI)
    monkeypatch.setattr(Database, "requirements", {})
    database = Database("postgresql://user@localhost/db")
    return Migrator(db, Config({"MIGRATIONS_PATH": str(tmp_path)}), database)


def test_sql_for_postgresql_is_read_in_a_temporary_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = RecordingPostgres()
    sql = "BEGIN; CREATE TABLE t (id int); COMMIT;"
    with postgres_migrator(db, tmp_path, monkeypatch)._load_sql(sql, "postgres", "f.sql") as dialect:
        assert isinstance(dialect, PostgresDialect)
    assert db.sql == [
        "CREATE SCHEMA remige_schema_import",
        "SET LOCAL search_path TO remige_schema_import",
        "CREATE TABLE t (id int)",
    ]
    assert db.rolled_back  # nothing is left in the database


def test_sql_for_postgresql_with_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = RecordingPostgres(fails_on="CREATE TABLE")
    migrator = postgres_migrator(db, tmp_path, monkeypatch)
    with pytest.raises(MigrationError, match=r"f\.sql: syntax"):
        with migrator._load_sql("CREATE TABLE t (", "postgresql", "f.sql"):
            pass
    assert db.rolled_back
    with pytest.raises(MigrationError, match="already a MigrationError"):
        with migrator._load_sql("", "postgresql", "f.sql"):
            raise MigrationError("already a MigrationError")
