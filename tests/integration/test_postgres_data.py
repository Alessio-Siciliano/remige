"""Import, export and schema reading on a real PostgreSQL, also from and to SQLite.

Every test works in a PostgreSQL schema of its own (``search_path``), dropped at the end.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, MigrationError
from remige.modules.database import (
    AsyncConnection,
    Connection,
    Database,
    DataExporter,
    DataImporter,
    Expression,
    ForeignKeyViolation,
    Migrator,
    Schema,
    reflect,
)

psycopg = pytest.importorskip("psycopg")


@pytest.fixture
def pg_url(postgres_url: str) -> Iterator[str]:
    """The URL of a new, empty PostgreSQL schema, dropped at the end of the test."""
    name = f"remige_{uuid.uuid4().hex[:8]}"
    admin = psycopg.connect(postgres_url, autocommit=True)
    admin.execute(f'CREATE SCHEMA "{name}"')
    separator = "&" if "?" in postgres_url else "?"
    try:
        yield f"{postgres_url}{separator}options=-csearch_path%3D{name}"
    finally:
        admin.execute(f'DROP SCHEMA "{name}" CASCADE')
        admin.close()


@pytest.fixture
def pg(pg_url: str) -> Iterator[Connection]:
    db = Database(pg_url).connect()
    yield db
    db.rollback()
    db.raw.close()


def empty_sqlite() -> Connection:
    """An in-memory SQLite (with the foreign keys on, like every Remige connection)."""
    return Database("sqlite:///:memory:").connect()


def create_tables(schema: Schema, collation: str) -> None:
    """Tables with a bit of everything: types, defaults, constraints, indexes, keys, circular ones too."""
    with schema.create("teams") as table:
        table.id()
        table.string("name", 80).unique()
        table.big_integer("leader_id").nullable()
    with schema.create("users") as table:
        table.id()
        table.string("email", 120).unique()
        table.enum("status", ["active", "suspended"]).default("active")
        table.decimal("credit", 10, 2).default(0)
        table.boolean("admin").default(False)
        table.json("preferences").nullable()
        table.binary("avatar").nullable()
        table.big_integer("team_id").nullable().references("teams").null_on_delete()
        table.datetime("seen").use_current()
        table.string("name").collation(collation)
        table.timestamps()
    with schema.table("teams") as table:
        table.foreign("leader_id").references("users")
    with schema.create("posts") as table:
        table.id()
        table.big_integer("user_id").references("users").cascade_on_delete()
        table.string("title")
        table.integer("votes").default(0)
        table.string("slug").stored_as("lower(title)")
        table.index(["title", "votes"])
        table.index("title", "posts_popular", where="votes > 10")
        table.index(Expression("lower(title)"), "posts_title_lower")
        table.check("votes >= 0", "votes_positive")
    with schema.create("tags") as table:
        table.string("name", 40)
        table.big_integer("post_id").references("posts")
        table.primary(["name", "post_id"])


def fill(db: Connection) -> None:
    db.insert("teams", {"id": 1, "name": "Analysts"})
    db.insert(
        "users",
        [
            {"id": 1, "email": "ada@x.io", "admin": True, "avatar": b"\x00\xff", "team_id": 1, "name": "Ada"},
            {"id": 2, "email": "bob@x.io", "status": "suspended", "credit": 1.5, "name": "O'Brien"},
        ],
    )
    db.update("teams", {"leader_id": 1}, {"id": 1})
    db.insert("posts", {"id": 1, "user_id": 1, "title": "Hello; world", "votes": 12})
    db.insert("tags", {"name": "intro", "post_id": 1})
    db.commit()


USERS = "SELECT id, email, status, credit, admin, avatar, team_id, name FROM users ORDER BY id"


def test_insert_update_delete_with_the_postgresql_placeholders(pg: Connection) -> None:
    pg.execute("CREATE TABLE notes (id SERIAL PRIMARY KEY, body TEXT, done BOOLEAN DEFAULT FALSE)")
    assert pg.insert("notes", [{"body": "a"}, {"body": "b"}, {"body": None}]) == 3
    assert pg.update("notes", {"done": True}, {"body": ["a", "b"]}) == 2
    assert pg.delete("notes", {"body": None}) == 1
    assert pg.fetch_all("SELECT body, done FROM notes ORDER BY id") == [
        {"body": "a", "done": True},
        {"body": "b", "done": True},
    ]


async def test_async_insert_update_delete(pg_url: str) -> None:
    db: AsyncConnection = Database(pg_url).connect_async()
    try:
        await db.execute("CREATE TABLE notes (id SERIAL PRIMARY KEY, body TEXT)")
        assert await db.insert("notes", {"body": "a"}) == 1
        assert await db.update("notes", {"body": "b"}, {"id": 1}) == 1
        assert await db.fetch_value("SELECT body FROM notes") == "b"
        assert await db.delete("notes", {"id": 1}) == 1
    finally:
        await db.rollback()
        await db.aclose()


def test_inspect_and_reflect_create_the_same_tables_again(pg: Connection, pg_url: str) -> None:
    schema = Schema(pg, "postgresql")
    create_tables(schema, "C")
    with schema.table("users") as table:
        table.comment("The users")
    pg.commit()
    copy_name = f"copy_{uuid.uuid4().hex[:8]}"
    copy = Database(pg_url).connect()
    copy.execute(f'CREATE SCHEMA "{copy_name}"')
    copy.execute(f'SET search_path TO "{copy_name}"')
    try:
        target = Schema(copy, "postgresql")
        for name in ("teams", "users", "posts", "tags"):
            table = reflect(schema.inspect(name), schema.dialect)
            if name == "teams":  # circular reference: the key to users comes later
                table.operations = [o for o in table.operations if o.kind != "foreign"]
            target.dialect.create(table)
        with target.table("teams") as blueprint:
            blueprint.foreign("leader_id").references("users")
        for name in ("teams", "users", "posts", "tags"):
            assert target.inspect(name) == schema.inspect(name)
        info = schema.inspect("users")
        assert info.comment == "The users"
        assert info.column("status").default == "'active'::character varying"
        assert schema.dialect.abstract_type(info.column("id")) == ("big_increments", {})
    finally:
        copy.rollback()
        copy.execute(f'DROP SCHEMA IF EXISTS "{copy_name}" CASCADE')
        copy.commit()
        copy.raw.close()


def test_from_sqlite_to_postgresql_and_back(pg: Connection) -> None:
    lite = empty_sqlite()
    create_tables(Schema(lite, "sqlite"), "NOCASE")
    fill(lite)
    sql = "\n".join(DataExporter(lite, "sqlite").export(dialect="postgresql"))
    assert sql.startswith("-- remige: dialect=postgresql")

    DataImporter(pg, "postgresql").run(sql)
    expected = [
        {"id": 1, "email": "ada@x.io", "status": "active", "credit": Decimal("0.00"), "admin": True,
         "avatar": b"\x00\xff", "team_id": 1, "name": "Ada"},
        {"id": 2, "email": "bob@x.io", "status": "suspended", "credit": Decimal("1.50"), "admin": False,
         "avatar": None, "team_id": None, "name": "O'Brien"},
    ]  # fmt: skip
    assert pg.fetch_all(USERS) == expected
    assert pg.fetch_value("SELECT slug FROM posts") == "hello; world"
    pg.insert("users", {"email": "new@x.io", "name": "New"})  # the counter starts again from 3
    assert pg.fetch_value("SELECT max(id) FROM users") == 3
    pg.commit()

    back = "\n".join(DataExporter(pg, "postgresql").export(dialect="sqlite"))
    copy = empty_sqlite()
    DataImporter(copy, "sqlite").run(back)
    rows = copy.fetch_all(USERS)
    assert [row["email"] for row in rows] == ["ada@x.io", "bob@x.io", "new@x.io"]
    assert rows[0]["admin"] == 1 and rows[0]["avatar"] == b"\x00\xff"
    copy.insert("users", {"email": "other@x.io", "name": "Other"})
    assert copy.fetch_value("SELECT max(id) FROM users") == 4
    with pytest.raises(ForeignKeyViolation):  # the constraints made it all the way here
        copy.insert("posts", {"user_id": 99, "title": "x"})
    lite.raw.close()
    copy.raw.close()


def test_one_file_per_table_with_circular_keys(pg: Connection) -> None:
    """teams and users refer to each other: on PostgreSQL the keys come in the last file."""
    lite = empty_sqlite()
    create_tables(Schema(lite, "sqlite"), "NOCASE")
    fill(lite)
    file = [
        (name, "\n".join(lines)) for name, lines in DataExporter(lite, "sqlite").export_files("postgresql")
    ]
    assert [name for name, _ in file][-1] == "005_foreign_keys.sql"
    DataImporter(pg, "postgresql").run_scripts(file)
    assert pg.fetch_value("SELECT leader_id FROM teams") == 1
    with pytest.raises(ForeignKeyViolation):
        pg.insert("posts", {"user_id": 99, "title": "x"})
    pg.rollback()

    back = DataExporter(pg, "postgresql").export_files("sqlite")
    copy = empty_sqlite()
    DataImporter(copy, "sqlite").run_scripts([(name, "\n".join(lines)) for name, lines in back])
    assert copy.fetch_value("SELECT leader_id FROM teams") == 1
    lite.raw.close()
    copy.raw.close()


def test_import_for_another_database_stops(pg: Connection) -> None:
    lite = empty_sqlite()
    lite.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    sql = "\n".join(DataExporter(lite, "sqlite").export())
    with pytest.raises(Exception, match="SQL for sqlite, but the database is postgresql"):
        DataImporter(pg, "postgresql").run(sql)
    assert not Schema(pg, "postgresql").has_table("t")
    lite.raw.close()


def project(url: str, folder: Path) -> Application:
    config = Config(
        {
            "DATABASE_URL": url,
            "MIGRATIONS_PATH": str(folder / "migrations"),
            "SEEDERS_PATH": str(folder / "seeders"),
        }
    )
    return Application(providers=[DatabaseProvider], config=config)


MIGRATION = """\
from remige.modules.database import Connection, Migration


class CreateStates(Migration):
    def up(self, db: Connection) -> None:
        with self.schema.create("states") as table:
            table.id()
            table.string("name", 40).unique()
            table.boolean("final").default(False)
        db.insert("states", [{"name": "draft"}, {"name": "published", "final": True}])

    def down(self, db: Connection) -> None:
        with self.schema.table("states") as table:
            table.drop()
"""


def test_install_script_from_sqlite_for_postgresql(pg_url: str, tmp_path: Path) -> None:
    (tmp_path / "migrations").mkdir()
    (tmp_path / "migrations" / "2026_01_01_000000_create_states.py").write_text(MIGRATION, encoding="utf-8")
    development = project(f"sqlite:///{tmp_path / 'dev.db'}", tmp_path)
    assert development.console.run(["migrate"]) == 0
    file = tmp_path / "install.sql"
    command = ["migrate", "--pretend", "--output", str(file), "--dialect", "postgresql"]
    assert development.console.run(command) == 0
    assert 'INSERT INTO "states" ("name", "final") VALUES (\'published\', TRUE)' in file.read_text()

    production = project(pg_url, tmp_path)
    assert production.console.run(["db:import", str(file)]) == 0
    with production.scope():
        migrator = production.resolve(Migrator)
        assert migrator.ran() == {"2026_01_01_000000_create_states": 1}
        assert migrator.db.fetch_all("SELECT name, final FROM states ORDER BY id") == [
            {"name": "draft", "final": False},
            {"name": "published", "final": True},
        ]
        rollback = tmp_path / "rollback.sql"
    assert production.console.run(["migrate:rollback", "--pretend", "--output", str(rollback)]) == 0
    assert 'DROP TABLE "states";' in rollback.read_text()


def test_schema_import_from_the_database_and_from_a_file(pg_url: str, pg: Connection, tmp_path: Path) -> None:
    create_tables(Schema(pg, "postgresql"), "C")
    pg.commit()
    app = project(pg_url, tmp_path)
    with app.scope():
        migrator = app.resolve(Migrator)
        file, tables, recorded = migrator.generate("create_tables")
        assert tables == ["teams", "users", "posts", "tags"] and recorded
        source = file.read_text()
        assert 'table.foreign("leader_id").references("users")' in source
        assert 'table.string("slug").stored_as("lower((title)::text)")' not in source

        sql = tmp_path / "legacy.sql"
        sql.write_text(
            "CREATE TABLE products (id bigserial PRIMARY KEY, name text NOT NULL DEFAULT 'x', "
            "price numeric(8,2) CHECK (price > 0), created timestamptz DEFAULT now());\n"
            "CREATE INDEX products_name ON products USING hash (name);\n",
            encoding="utf-8",
        )
        file, tables, recorded = migrator.generate("create_products", file=sql)
        assert (tables, recorded) == (["products"], False)
        source = file.read_text()
        assert 'table.index("name", name="products_name", algorithm="hash")' in source
        assert 'table.datetime_tz("created").nullable().use_current()' in source
        assert not Schema(migrator.db, "postgresql").has_table(
            "products"
        )  # the file doesn't touch the database

        sql.write_text("CREATE TABLE broken (", encoding="utf-8")
        with pytest.raises(MigrationError, match="legacy.sql"):
            migrator.generate("broken", file=sql)


def test_seeder_from_the_rows_of_a_table(pg_url: str, tmp_path: Path) -> None:
    (tmp_path / "migrations").mkdir()
    (tmp_path / "migrations" / "2026_01_01_000000_create_states.py").write_text(MIGRATION, encoding="utf-8")
    app = project(pg_url, tmp_path)
    assert app.console.run(["migrate"]) == 0
    assert app.console.run(["make:seeder", "StatesSeeder", "--from-table", "states"]) == 0
    source = (tmp_path / "seeders" / "states_seeder.py").read_text()
    assert '{"id": 2, "name": "published", "final": True}' in source

    with app.scope():
        db = app.resolve(Connection)
        db.execute("DELETE FROM states")
        db.commit()
    assert app.console.run(["db:seed", "--class", "StatesSeeder"]) == 0
    with app.scope():
        db = app.resolve(Connection)
        db.insert("states", {"name": "archived"})  # sync_auto_increment: the counter is past 2
        assert db.fetch_value("SELECT id FROM states WHERE name = 'archived'") == 3
        db.commit()


@pytest.mark.parametrize("conforming", ["on", "off"])
def test_backslashes_read_the_same_with_any_string_setting(pg: Connection, conforming: str) -> None:
    # 'C:\\new' is read differently when standard_conforming_strings is off: E'...' never is
    source = empty_sqlite()
    source.execute("CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT, data BLOB)")
    source.insert("files", {"id": 1, "path": "C:\\new\\table 'x'", "data": b"\\\x00\xff"})
    source.commit()
    sql = "\n".join(DataExporter(source, "sqlite").export(dialect="postgresql"))
    pg.execute(f"SET standard_conforming_strings = {conforming}")
    pg.commit()
    DataImporter(pg, "postgresql").run(sql)
    row = pg.fetch_one("SELECT path, data FROM files")
    assert row is not None
    assert (row["path"], bytes(row["data"])) == ("C:\\new\\table 'x'", b"\\\x00\xff")


def test_schema_import_commit_work_doesnt_escape(pg_url: str, tmp_path: Path) -> None:
    # before, COMMIT WORK ran: the temporary schema and its tables stayed in the database
    file = tmp_path / "legacy.sql"
    file.write_text("-- remige: dialect=postgresql\nCREATE TABLE kept (id INTEGER);\nCOMMIT WORK;\n")
    config = Config({"DATABASE_URL": pg_url, "MIGRATIONS_PATH": str(tmp_path / "migrations")})
    app = Application(providers=[DatabaseProvider], config=config)
    with app.scope():
        app.resolve(Migrator).generate("legacy", file=file)
        db = app.resolve(Connection)
        found = db.fetch_value("SELECT count(*) FROM pg_namespace WHERE nspname = 'remige_schema_import'")
    assert found == 0
