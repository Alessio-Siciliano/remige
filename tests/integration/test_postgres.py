"""Remige on a real PostgreSQL: connections, transactions, pools and migrations."""

from __future__ import annotations

import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, MigrationError, transactional
from remige.modules.database import (
    AsyncConnection,
    Connection,
    Database,
    Expression,
    Migrator,
    Schema,
    escape_like,
)


class PostgresUser:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def create(self, table_name: str, name: str) -> None:
        self.db.execute(f"INSERT INTO {table_name} (name) VALUES (%s)", (name,))

    @transactional(Connection)
    def create_and_fail(self, table_name: str, name: str) -> None:
        self.create(table_name, name)  # nested transaction: it joins this one
        raise ValueError("error after the insert")


@pytest.fixture
def postgres_app(postgres_url: str) -> Application:
    """An application connected to the test PostgreSQL."""
    return Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": postgres_url}))


@pytest.fixture
def table_name(postgres_app: Application) -> Iterator[str]:
    """A table with a unique name, created for the test and dropped at the end."""
    name = f"users_{uuid.uuid4().hex[:8]}"
    with postgres_app.scope():
        db = postgres_app.resolve(Connection)
        db.execute(f"CREATE TABLE {name} (id SERIAL PRIMARY KEY, name TEXT)")
        db.commit()
    yield name
    with postgres_app.scope():
        db = postgres_app.resolve(Connection)
        db.execute(f"DROP TABLE {name}")
        db.commit()


def test_commit_rollback_and_rows_as_dictionaries(postgres_app: Application, table_name: str) -> None:
    with postgres_app.scope():
        service = postgres_app.resolve(PostgresUser)
        service.create(table_name, "Ada")
        with pytest.raises(ValueError, match="error after the insert"):
            service.create_and_fail(table_name, "Bob")
    with postgres_app.scope():  # new request, new connection
        db = postgres_app.resolve(Connection)
        assert db.fetch_all(f"SELECT id, name FROM {table_name}") == [{"id": 1, "name": "Ada"}]
        assert db.fetch_value(f"SELECT count(*) FROM {table_name} WHERE name LIKE 'A%'") == 1
        assert db.fetch_one(f"SELECT name FROM {table_name} WHERE id = %s", (99,)) is None


async def test_async_connection(postgres_app: Application, table_name: str) -> None:
    async with postgres_app.scope_async():
        db = postgres_app.resolve(AsyncConnection)
        await db.execute(f"INSERT INTO {table_name} (name) VALUES (%s)", ("Ada",))
        await db.commit()
    async with postgres_app.scope_async():
        db = postgres_app.resolve(AsyncConnection)
        assert await db.fetch_all(f"SELECT name FROM {table_name}") == [{"name": "Ada"}]


def test_pool_reuses_the_connections(postgres_url: str) -> None:
    config = Config({"DATABASE_URL": postgres_url, "DB_POOL": "true", "DB_POOL_MAX": "2"})
    app = Application(providers=[DatabaseProvider], config=config)
    pid: list[int] = []
    for _ in range(6):
        with app.scope():
            pid.append(app.resolve(Connection).fetch_value("SELECT pg_backend_pid()"))
    app.shutdown()
    assert len(set(pid)) <= 2  # 6 requests, at most DB_POOL_MAX server connections


async def test_async_pool(postgres_url: str) -> None:
    config = Config({"DATABASE_URL": postgres_url, "DB_POOL": "true", "DB_POOL_MAX": "2"})
    app = Application(providers=[DatabaseProvider], config=config)
    pid: list[int] = []
    for _ in range(6):
        async with app.scope_async():
            pid.append(await app.resolve(AsyncConnection).fetch_value("SELECT pg_backend_pid()"))
    await app.shutdown_async()
    assert len(set(pid)) <= 2
    assert app.resolve(Database)._async_pool is None  # pyright: ignore[reportPrivateUsage]


def test_migrations(postgres_url: str, tmp_path: Path) -> None:
    """``migrate``, ``rollback`` and ``fresh`` with PostgreSQL's SQL (transactional DDL, CASCADE)."""
    table_name = f"users_{uuid.uuid4().hex[:8]}"
    log_table = f"migrations_{uuid.uuid4().hex[:8]}"
    (tmp_path / "2026_01_01_000000_create.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Create(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        db.execute("CREATE TABLE {table_name} (id SERIAL PRIMARY KEY)")\n\n'
        "    def down(self, db: Connection) -> None:\n"
        f'        db.execute("DROP TABLE {table_name}")\n',
        encoding="utf-8",
    )
    (tmp_path / "2026_01_02_000000_broken.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Broken(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        db.execute("CREATE TABLE {table_name}_tmp (id INTEGER)")\n'
        '        raise RuntimeError("boom")\n',
        encoding="utf-8",
    )
    config = Config(
        {"DATABASE_URL": postgres_url, "MIGRATIONS_PATH": str(tmp_path), "MIGRATIONS_TABLE": log_table}
    )
    app = Application(providers=[DatabaseProvider], config=config)
    exists = f"SELECT count(*) FROM pg_tables WHERE tablename LIKE '{table_name}%'"
    try:
        with app.scope():
            migrator = app.resolve(Migrator)
            with pytest.raises(MigrationError, match="boom"):
                migrator.migrate()
            assert migrator.db.fetch_value(exists) == 1  # the failed migration's table doesn't stay
            (tmp_path / "2026_01_02_000000_broken.py").unlink()
            assert migrator.rollback() == ["2026_01_01_000000_create"]
            assert migrator.db.fetch_value(exists) == 0
    finally:
        with app.scope():
            db = app.resolve(Connection)
            db.execute(f"DROP TABLE IF EXISTS {table_name}, {table_name}_tmp, {log_table}")
            db.commit()


def test_required_column_on_a_table_with_rows_says_what_to_do(postgres_url: str, tmp_path: Path) -> None:
    """The same message as SQLite, which rebuilds the table instead (#32)."""
    table_name = f"users_{uuid.uuid4().hex[:8]}"
    log_table = f"migrations_{uuid.uuid4().hex[:8]}"
    (tmp_path / "2026_01_01_000000_age.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Age(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        with self.schema.table("{table_name}") as table:\n'
        '            table.integer("age")\n',
        encoding="utf-8",
    )
    config = Config(
        {"DATABASE_URL": postgres_url, "MIGRATIONS_PATH": str(tmp_path), "MIGRATIONS_TABLE": log_table}
    )
    app = Application(providers=[DatabaseProvider], config=config)
    try:
        with app.scope():
            db = app.resolve(Connection)
            db.execute(f"CREATE TABLE {table_name} (id SERIAL PRIMARY KEY)")
            db.execute(f"INSERT INTO {table_name} DEFAULT VALUES")
            db.commit()
            with pytest.raises(MigrationError) as caught:
                app.resolve(Migrator).migrate()
        assert str(caught.value) == (
            f"The migration '2026_01_01_000000_age' (up) failed: Missing required value in"
            f" {table_name}.age. The rows already in the table need a value: give a new column a"
            " default(...) or nullable(); before making a column required with change(), fill in the"
            " rows where it's empty."
        )
    finally:
        with app.scope():
            db = app.resolve(Connection)
            db.execute(f"DROP TABLE IF EXISTS {table_name}, {log_table}")
            db.commit()


@pytest.mark.skipif(shutil.which("pg_dump") is None, reason="needs the PostgreSQL client (pg_dump, psql)")
def test_schema_dump_and_load(postgres_url: str, tmp_path: Path) -> None:
    """``schema:dump --prune`` with pg_dump, then ``migrate:fresh`` loads the schema again with psql."""
    table_name = f"products_{uuid.uuid4().hex[:8]}"
    log_table = f"migrations_{uuid.uuid4().hex[:8]}"
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "2026_01_01_000000_create.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Create(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        db.execute("CREATE TABLE {table_name} (id SERIAL PRIMARY KEY, name TEXT)")\n',
        encoding="utf-8",
    )
    config = Config(
        {
            "DATABASE_URL": postgres_url,
            "MIGRATIONS_PATH": str(migrations),
            "MIGRATIONS_TABLE": log_table,
            "SCHEMA_PATH": str(tmp_path / "schema"),
        }
    )
    app = Application(providers=[DatabaseProvider], config=config)
    try:
        with app.scope():
            migrator = app.resolve(Migrator)
            migrator.migrate()
            file, pruned = migrator.dump(prune=True)
            assert pruned == ["2026_01_01_000000_create"]
            assert f"CREATE TABLE public.{table_name}" in file.read_text()
            db = migrator.db
            db.execute(f"DROP TABLE {table_name}")
            db.execute(f"DROP TABLE {log_table}")
            db.commit()
            assert migrator.migrate() == []  # loads the schema: the table and the log table come back
            assert migrator.loaded_schema == file
            assert migrator.ran() == {"2026_01_01_000000_create": 1}
            db.execute(f"INSERT INTO {table_name} (name) VALUES (%s)", ("chair",))
            assert db.fetch_value(f"SELECT id FROM {table_name}") == 1  # the SERIAL sequence is there too
            db.rollback()
    finally:
        with app.scope():
            db = app.resolve(Connection)
            db.execute(f"DROP TABLE IF EXISTS {table_name}, {log_table}")
            db.commit()


def test_schema_builder(postgres_url: str, tmp_path: Path) -> None:
    """The schema builder on PostgreSQL: create, change types and identity, keys, rollback and --pretend."""
    suffix = uuid.uuid4().hex[:8]
    teams, users, log_table = f"teams_{suffix}", f"users_{suffix}", f"migrations_{suffix}"
    (tmp_path / "2026_01_01_000000_createte.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Create(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        with self.schema.create("{teams}") as table:\n'
        "            table.id()\n"
        '            table.string("name").unique().comment("the name")\n'
        f'        with self.schema.create("{users}") as table:\n'
        '            table.big_integer("id")\n'
        f'            table.foreign_id("team_id").references("{teams}").cascade_on_delete()\n'
        '            table.text("price").nullable()\n'
        '            table.json("data").default({"a": 1})\n'
        "            table.timestamps()\n"
        f"        db.execute(\"INSERT INTO {teams} (name) VALUES ('a')\")\n"
        f"        db.execute(\"INSERT INTO {users} (id, team_id, price) VALUES (7, 1, ' 12 ')\")\n\n"
        "    def down(self, db: Connection) -> None:\n"
        f'        with self.schema.table("{users}") as table:\n'
        "            table.drop()\n"
        f'        with self.schema.table("{teams}") as table:\n'
        "            table.drop()\n",
        encoding="utf-8",
    )
    (tmp_path / "2026_01_02_000000_change.py").write_text(
        "from remige.modules.database import Connection, Migration\n\n\n"
        "class Change(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        f'        with self.schema.table("{users}") as table:\n'
        "            table.id().change()\n"
        '            table.integer("price").nullable().change().using("trim(price)::integer")\n'
        '            table.rename_column("data", "extra")\n'
        f'            table.drop_foreign(["team_id"])\n'
        "            table.drop_timestamps()\n"
        '            table.string("nick", 20).nullable().unique()\n\n'
        "    def down(self, db: Connection) -> None:\n"
        f'        with self.schema.table("{users}") as table:\n'
        '            table.big_integer("id").change()\n'
        '            table.text("price").nullable().change()\n'
        '            table.rename_column("extra", "data")\n'
        '            table.drop_column("nick")\n'
        "            table.timestamps()\n"
        f'            table.foreign("team_id").references("{teams}")\n',
        encoding="utf-8",
    )
    config = Config(
        {"DATABASE_URL": postgres_url, "MIGRATIONS_PATH": str(tmp_path), "MIGRATIONS_TABLE": log_table}
    )
    app = Application(providers=[DatabaseProvider], config=config)
    try:
        with app.scope():
            migrator = app.resolve(Migrator)
            [(_, create), (_, change)] = migrator.pretend_migrate()
            assert create[0].startswith(f'CREATE TABLE "{teams}"')
            assert f'ALTER TABLE "{users}" RENAME COLUMN "data" TO "extra"' in change
            assert migrator.migrate(step=True) == ["2026_01_01_000000_createte", "2026_01_02_000000_change"]
            db = migrator.db
            db.execute(f"INSERT INTO {users} (team_id, nick) VALUES (99, 'x')")  # foreign key dropped
            assert db.fetch_all(f"SELECT id, price, extra FROM {users} ORDER BY id") == [
                {"id": 7, "price": 12, "extra": {"a": 1}},
                {"id": 8, "price": None, "extra": {"a": 1}},  # the identity starts again after 7
            ]
            db.execute(f"DELETE FROM {users} WHERE id = 8")
            db.commit()
            assert app.resolve(Migrator).rollback() == ["2026_01_02_000000_change"]
            columns = db.fetch_all(
                "SELECT column_name, data_type, is_identity FROM information_schema.columns "
                f"WHERE table_name = '{users}' ORDER BY ordinal_position"
            )
            assert [(c["column_name"], c["data_type"], c["is_identity"]) for c in columns] == [
                ("id", "bigint", "NO"),
                ("team_id", "bigint", "NO"),
                ("price", "text", "NO"),
                ("data", "jsonb", "NO"),
                ("created_at", "timestamp without time zone", "NO"),
                ("updated_at", "timestamp without time zone", "NO"),
            ]
            assert app.resolve(Migrator).rollback() == ["2026_01_01_000000_createte"]
    finally:
        with app.scope():
            db = app.resolve(Connection)
            db.execute(f"DROP TABLE IF EXISTS {users}, {teams}, {log_table}")
            db.commit()


def test_schema_builder_types_constraints_and_indexes(postgres_app: Application) -> None:
    """Enum, CHECK, partial/expression/full-text indexes, counters and options on a real server."""
    articles = f"articles_{uuid.uuid4().hex[:8]}"
    with postgres_app.scope():
        db = postgres_app.resolve(Connection)
        schema = Schema(db, "postgresql")
        try:
            with schema.create(articles) as table:
                table.unlogged()
                table.id().starting_value(100)
                table.enum("status", ["draft", "published"]).default("draft")
                table.string("title")
                table.text("body").nullable()
                table.decimal("price").default(0)
                table.ip_address("ip").nullable()
                table.mac_address("mac").nullable()
                table.datetime_tz("created", precision=3).use_current()
                table.custom("tag", "TEXT[]").nullable()
                table.soft_deletes()
                table.check("price >= 0", f"{articles}_price_positive")
                table.unique("title", where="deleted_at IS NULL")
                table.index(Expression("lower(title)"), f"{articles}_title_lower")
                table.index("tag", algorithm="gin")
                table.fulltext(["title", "body"], language="english")
            with schema.create(articles) as table:  # already there: does nothing
                table.if_not_exists()
                table.integer("x")
            db.commit()
            db.execute(f"INSERT INTO {articles} (title, ip) VALUES ('Hello world', '10.0.0.1')")
            assert db.fetch_value(f"SELECT id FROM {articles}") == 100
            with pytest.raises(Exception, match="check"):
                db.execute(f"INSERT INTO {articles} (title, status) VALUES ('b', 'other')")
            db.rollback()

            db.execute(f"INSERT INTO {articles} (title, ip) VALUES ('Hello world', '10.0.0.1')")
            with schema.table(articles) as table:
                table.enum("status", ["draft", "published", "archived"]).default("draft").change()
                table.drop_check(f"{articles}_price_positive")
                table.check("price < 1000", f"{articles}_price_max")
            db.execute(f"UPDATE {articles} SET status = 'archived', price = -1")
            found = db.fetch_value(
                f"SELECT count(*) FROM {articles} "
                "WHERE to_tsvector('english', coalesce(title, '') || ' ' || coalesce(body, '')) "
                "@@ to_tsquery('english', 'world')"
            )
            assert found == 1
            with schema.table(articles) as table:
                table.string("status").change()  # no longer an enum: the constraint goes away
            db.execute(f"UPDATE {articles} SET status = 'anything'")
            db.commit()
            assert articles in schema.tables()
        finally:
            db.rollback()
            db.execute(f'DROP TABLE IF EXISTS "{articles}"')
            db.commit()


def test_query_builder(postgres_app: Application, table_name: str) -> None:
    """The query builder with %s placeholders, RETURNING, ilike and a hand-written %."""
    with postgres_app.scope():
        db = postgres_app.resolve(Connection)
        users = db.table(table_name)
        new_id = users.insert_get_id({"name": "Ada"})
        assert users.insert([{"name": "bruno"}, {"name": "Carla"}]) == 2
        assert new_id == 1
        assert db.table(table_name).where("name", "ilike", "B%").pluck("name") == ["bruno"]
        assert db.table(table_name).where_raw("name NOT LIKE 'C%'").where("id", ">", 0).count() == 2
        assert db.table(table_name).where_raw("name LIKE 'A%'").value("name") == "Ada"
        # escape_like: the escape is a parameter, so even standard_conforming_strings off can't change it
        users.insert([{"name": "50% off"}, {"name": "500 off"}, {"name": "back\\slash"}])
        for setting in ("on", "off"):
            db.execute(f"SET standard_conforming_strings = {setting}")
            found = db.table(table_name).where("name", "ilike", f"%{escape_like('50%')}%").pluck("name")
            assert found == ["50% off"]
            backslash = db.table(table_name).where("name", "like", f"%{escape_like('k' + chr(92) + 's')}%")
            assert backslash.pluck("name") == ["back\\slash"]
        db.execute("SET standard_conforming_strings = on")
        db.table(table_name).where("id", ">", 3).delete()
        page = db.table(table_name).order_by("id").paginate(page=2, per_page=2)
        assert ([row["name"] for row in page.items], page.total) == (["Carla"], 3)
        assert db.table(table_name).where("id", new_id).update({"name": Expression("upper(name)")}) == 1
        assert db.table(table_name).find(new_id) == {"id": 1, "name": "ADA"}
        assert db.table(table_name).where_in("id", [2, 3]).delete() == 2
        db.commit()


async def test_async_query_builder(postgres_app: Application, table_name: str) -> None:
    async with postgres_app.scope_async():
        db = postgres_app.resolve(AsyncConnection)
        new_id = await db.table(table_name).insert_get_id({"name": "Ada"})
        assert await db.table(table_name).where("id", new_id).value("name") == "Ada"
        assert await db.table(table_name).where("name", "like", "A%").count() == 1
        await db.commit()
