"""The SQLiteDialect (with TableRebuilder): creating, direct changes and rebuilding tables."""

from __future__ import annotations

import enum
import sqlite3
from datetime import date, datetime, time
from decimal import Decimal

import pytest

from remige import MigrationError
from remige.modules.database import Expression, IntegrityError, NotNullViolation, Schema, UniqueViolation

from ...conftest import Recorder, definition


@pytest.fixture
def products(schema: Schema) -> Schema:
    with schema.create("products") as table:
        table.id()
        table.integer("a")
        table.big_integer("b")
        table.small_integer("c")
        table.boolean("d").default(True)
        table.string("e", 50).nullable()
        table.char("f", 2).default("it")
        table.text("g").nullable().comment("ignored")
        table.decimal("h", 10, 2).default(Decimal("1.50"))
        table.float("i").default(0.5)
        table.date("j").default(date(2026, 1, 2))
        table.time("k").default(time(9, 30))
        table.datetime("l").use_current()
        table.datetime_tz("m").default(datetime(2026, 1, 2, 3, 4, 5))
        table.json("n").default({"a": [1, 2]})
        table.uuid("o").nullable()
        table.binary("p").default(b"\x00\xff")
        table.foreign_id("q").nullable()
        table.comment("ignored: SQLite has no comments")
    return schema


def test_create_writes_the_table(products: Schema, db: Recorder) -> None:
    assert definition(db, "products") == (
        'CREATE TABLE "products" (\n'
        '    "id" INTEGER PRIMARY KEY AUTOINCREMENT,\n'
        '    "a" INTEGER NOT NULL,\n'
        '    "b" BIGINT NOT NULL,\n'
        '    "c" SMALLINT NOT NULL,\n'
        '    "d" BOOLEAN NOT NULL DEFAULT 1,\n'
        '    "e" VARCHAR(50),\n'
        "    \"f\" CHAR(2) NOT NULL DEFAULT 'it',\n"
        '    "g" TEXT,\n'
        '    "h" NUMERIC(10, 2) NOT NULL DEFAULT 1.50,\n'
        '    "i" REAL NOT NULL DEFAULT 0.5,\n'
        "    \"j\" DATE NOT NULL DEFAULT '2026-01-02',\n"
        "    \"k\" TIME NOT NULL DEFAULT '09:30:00',\n"
        '    "l" DATETIME NOT NULL DEFAULT (CURRENT_TIMESTAMP),\n'
        "    \"m\" DATETIME NOT NULL DEFAULT '2026-01-02 03:04:05',\n"
        '    "n" TEXT NOT NULL DEFAULT \'{"a": [1, 2]}\',\n'
        '    "o" CHAR(36),\n'
        "    \"p\" BLOB NOT NULL DEFAULT X'00ff',\n"
        '    "q" BIGINT\n'
        ")"
    )
    db.execute("INSERT INTO products (a, b, c) VALUES (1, 2, 3)")
    row = db.fetch_one("SELECT d, f, h, i, j, n, p FROM products")
    assert row == {
        "d": 1,
        "f": "it",
        "h": 1.5,
        "i": 0.5,
        "j": "2026-01-02",
        "n": '{"a": [1, 2]}',
        "p": b"\x00\xff",
    }


class Status(enum.Enum):
    DRAFT = "draft"


@pytest.mark.parametrize(
    ("value", "literal"),
    [
        ("it's", "'it''s'"),
        (None, "NULL"),
        (False, "0"),
        (-3, "-3"),
        (Status.DRAFT, "'draft'"),
        ([1], "'[1]'"),
        (Expression("1 + 1"), "(1 + 1)"),
    ],
)
def test_defaults(schema: Schema, db: Recorder, value: object, literal: str) -> None:
    with schema.create("t") as table:
        table.text("x").nullable().default(value)
    assert f'"x" TEXT DEFAULT {literal}' in definition(db, "t")


@pytest.mark.parametrize("value", [float("nan"), Decimal("Infinity"), object()])
def test_defaults_that_cannot_be_written(schema: Schema, value: object) -> None:
    with (
        pytest.raises(MigrationError, match="Invalid value|Don't know how to write"),
        schema.create("t") as table,
    ):
        table.text("x").default(value)


def test_create_with_indexes_and_keys(schema: Schema, db: Recorder) -> None:
    with schema.create("teams") as table:
        table.id()
    with schema.create("lines") as table:
        table.integer("order_id").primary()
        table.foreign_id("team_id").references("teams").cascade_on_delete()
        table.string("code").unique()
        table.string("name").index("lines_by_name")
        table.integer("a")
        table.integer("b")
        table.unique(["a", "b"])
        table.index("a")
        table.foreign(["a", "b"], "double_key").references("other", ["x", "y"]).on_update("cascade")
    assert definition(db, "lines") == (
        'CREATE TABLE "lines" (\n'
        '    "order_id" INTEGER NOT NULL,\n'
        '    "team_id" BIGINT NOT NULL,\n'
        '    "code" VARCHAR(255) NOT NULL,\n'
        '    "name" VARCHAR(255) NOT NULL,\n'
        '    "a" INTEGER NOT NULL,\n'
        '    "b" INTEGER NOT NULL,\n'
        '    CONSTRAINT "lines_pkey" PRIMARY KEY ("order_id"),\n'
        '    CONSTRAINT "lines_team_id_foreign" FOREIGN KEY ("team_id") '
        'REFERENCES "teams" ("id") ON DELETE CASCADE,\n'
        '    CONSTRAINT "double_key" FOREIGN KEY ("a", "b") '
        'REFERENCES "other" ("x", "y") ON UPDATE CASCADE\n'
        ")"
    )
    indexes = db.fetch_all("SELECT name, sql FROM sqlite_master WHERE type = 'index' ORDER BY name")
    assert [i["sql"] for i in indexes if i["sql"]] == [
        'CREATE UNIQUE INDEX "lines_a_b_unique" ON "lines" ("a", "b")',
        'CREATE INDEX "lines_a_index" ON "lines" ("a")',
        'CREATE INDEX "lines_by_name" ON "lines" ("name")',
        'CREATE UNIQUE INDEX "lines_code_unique" ON "lines" ("code")',
    ]


def test_create_with_a_primary_key_on_several_columns(schema: Schema, db: Recorder) -> None:
    with schema.create("lines") as table:
        table.integer("order_id")
        table.integer("line")
        table.primary(["order_id", "line"], "pk_lines")
    assert 'CONSTRAINT "pk_lines" PRIMARY KEY ("order_id", "line")' in definition(db, "lines")


def test_wrong_creates(schema: Schema) -> None:
    with pytest.raises(MigrationError, match="has no columns"), schema.create("t"):
        pass
    with pytest.raises(MigrationError, match="change"), schema.create("t") as table:
        table.integer("x").change()
    with pytest.raises(MigrationError, match="references"), schema.create("t") as table:
        table.integer("x")
        table.foreign("x")
    with pytest.raises(MigrationError, match="Type 'geometry'"), schema.create("t") as table:
        table.column("x", "geometry")


def test_an_error_in_the_block_creates_nothing(schema: Schema) -> None:
    with pytest.raises(RuntimeError), schema.create("t") as table:
        table.integer("x")
        raise RuntimeError("interrupted")
    assert not schema.has_table("t")


# --- reading, dropping, renaming -----------------------------------------------------------


def test_reading_dropping_and_renaming(schema: Schema, db: Recorder) -> None:
    assert not schema.has_table("users") and schema.columns("users") == []
    with schema.create("users") as table:
        table.id()
        table.string("email")
    assert schema.has_table("USERS")  # SQLite is case-insensitive
    assert schema.columns("users") == ["id", "email"]
    assert schema.has_column("users", "EMAIL") and not schema.has_column("users", "name")
    with schema.table("users") as table:
        table.rename("people")
    assert schema.has_table("people") and not schema.has_table("users")
    with schema.table("people") as table:
        table.drop()
    with schema.table("people") as table:
        table.drop_if_exists()
    with pytest.raises(sqlite3.OperationalError), schema.table("people") as table:
        table.drop()


# --- direct changes (ALTER TABLE) ---------------------------------------------------------


@pytest.fixture
def users(schema: Schema, db: Recorder) -> Schema:
    with schema.create("teams") as table:
        table.id()
    with schema.create("users") as table:
        table.id()
        table.string("email").unique()
        table.string("name").nullable()
    db.execute("INSERT INTO teams DEFAULT VALUES")
    db.execute("INSERT INTO users (email, name) VALUES ('ada@example.com', 'Ada')")
    db.sql.clear()
    return schema


def test_add_columns_without_rebuilding(users: Schema, db: Recorder) -> None:
    with users.table("users") as table:
        table.integer("age").nullable().index()
        table.boolean("active").default(True)
        table.foreign_id("team_id").nullable().references("teams").null_on_delete()
        table.string("code").nullable().unique("users_code")
    assert [sql for sql in db.sql if not sql.startswith("SELECT")] == [
        'ALTER TABLE "users" ADD COLUMN "age" INTEGER',
        'CREATE INDEX "users_age_index" ON "users" ("age")',
        'ALTER TABLE "users" ADD COLUMN "active" BOOLEAN NOT NULL DEFAULT 1',
        'ALTER TABLE "users" ADD COLUMN "team_id" BIGINT CONSTRAINT "users_team_id_foreign" '
        'REFERENCES "teams" ("id") ON DELETE SET NULL',
        'ALTER TABLE "users" ADD COLUMN "code" VARCHAR(255)',
        'CREATE UNIQUE INDEX "users_code" ON "users" ("code")',
    ]
    assert db.fetch_one("SELECT age, active FROM users") == {"age": None, "active": 1}
    [key] = db.fetch_all("SELECT * FROM pragma_foreign_key_list('users')")
    assert (key["table"], key["from"], key["on_delete"]) == ("teams", "team_id", "SET NULL")


def test_rename_columns_and_indexes(users: Schema, db: Recorder) -> None:
    db.execute("CREATE INDEX IF NOT EXISTS main.users_by_name ON users (name)")
    with users.table("users") as table:
        table.rename_column("email", "mail")
        table.rename_index("users_email_unique", "users_mail_unique")
        table.rename_index("users_by_name", "by_name")
        table.index(["name", "mail"])
        table.drop_index(["name", "mail"])
        table.drop_unique("users_mail_unique")
    assert users.columns("users") == ["id", "mail", "name"]
    assert definition(db, "by_name") == 'CREATE INDEX "by_name" ON users (name)'
    assert definition(db, "users_mail_unique") == "None"
    assert not any("__remige_tmp" in sql for sql in db.sql)  # no rebuilds


def test_renaming_an_index_that_cannot_be_renamed(users: Schema, db: Recorder) -> None:
    with pytest.raises(MigrationError, match="doesn't exist"), users.table("users") as table:
        table.rename_index("missing", "new")
    db.execute("CREATE TABLE codes (code TEXT UNIQUE)")
    with pytest.raises(MigrationError, match="constraint"), users.table("codes") as table:
        table.rename_index("sqlite_autoindex_codes_1", "new")


# --- rebuild -------------------------------------------------------------------------------


def test_add_columns_that_need_a_rebuild(users: Schema, db: Recorder) -> None:
    with users.table("users") as table:
        table.datetime("created_at").use_current()
        table.integer("email_length").stored_as("length(email)")
        table.integer("number").default(0)
    assert any(sql.startswith('CREATE TABLE "__remige_tmp_users"') for sql in db.sql)
    row = db.fetch_one("SELECT email, name, email_length, number, created_at IS NOT NULL AS c FROM users")
    assert row == {"email": "ada@example.com", "name": "Ada", "email_length": 15, "number": 0, "c": 1}


def test_a_not_null_column_without_default_on_a_full_table_fails(users: Schema) -> None:
    with pytest.raises(NotNullViolation) as caught, users.table("users") as table:
        table.integer("required")
    # the real table, not the temporary one of the rebuild: as on PostgreSQL
    assert str(caught.value) == "Missing required value in users.required."
    assert (caught.value.table, caught.value.columns) == ("users", ("required",))
    assert caught.value.__cause__ is None  # the driver's one isn't chained: it may have the values


def test_a_primary_key_on_repeated_values_names_the_table(users: Schema, db: Recorder) -> None:
    db.execute("INSERT INTO users (email, name) VALUES ('bob@example.com', 'Ada')")
    with pytest.raises(UniqueViolation) as caught, users.table("users") as table:
        table.drop_primary()
        table.primary(["name"])
    assert (caught.value.table, caught.value.columns) == ("users", ("name",))


def test_a_check_the_rows_break_names_the_table(users: Schema) -> None:
    # SQLite doesn't say the table of a CHECK: it's the one being rebuilt
    with pytest.raises(IntegrityError) as caught, users.table("users") as table:
        table.check("length(name) > 3", name="long_name")
    assert type(caught.value) is IntegrityError
    assert str(caught.value) == "Integrity constraint violated in table users (constraint long_name)."
    assert (caught.value.table, caught.value.constraint) == ("users", "long_name")


def test_add_an_auto_incrementing_key(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE notes (body TEXT)")
    db.execute("INSERT INTO notes VALUES ('a'), ('b')")
    with schema.table("notes") as table:
        table.id()
    assert db.fetch_all("SELECT id, body FROM notes ORDER BY id") == [
        {"id": 1, "body": "a"},
        {"id": 2, "body": "b"},
    ]


def test_change_keeps_everything_else(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE teams (id INTEGER PRIMARY KEY)")
    db.execute(
        """
        CREATE TABLE [users] (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            `email` TEXT NOT NULL /* a comment */ COLLATE NOCASE UNIQUE,
            "price" TEXT DEFAULT -1 CHECK (price <> '' OR price || 'x' <= 'z'),
            team_id INTEGER CONSTRAINT fk_team REFERENCES teams (id) ON DELETE CASCADE NOT DEFERRABLE,
            double INTEGER GENERATED ALWAYS AS (id * 2) VIRTUAL,
            triple AS (id * 3),
            note TEXT CONSTRAINT note_filled NOT NULL DEFAULT 'x' COLLATE BINARY,
            CHECK (length(email) > 3)
        )
        """
    )
    db.execute("CREATE INDEX users_price ON users (price) WHERE price IS NOT NULL")
    db.execute(
        "CREATE TRIGGER cleanup AFTER DELETE ON users BEGIN DELETE FROM teams WHERE id = old.team_id; END"
    )
    db.execute("CREATE VIEW mail AS SELECT email FROM users")
    db.execute("INSERT INTO teams VALUES (1)")
    db.execute("INSERT INTO users (email, price, team_id) VALUES ('ada@example.com', ' 12 ', 1)")
    db.execute("DELETE FROM users")
    db.execute("INSERT INTO users (email, price, team_id) VALUES ('ada@example.com', ' 12 ', 1)")
    with schema.table("users") as table:
        table.integer("price").nullable().change().using("trim(price)")
        table.string("note", 20).nullable().change()
        table.foreign_id("team_id").change()
    assert definition(db, "users") == (
        'CREATE TABLE "users" (\n'
        "    id INTEGER PRIMARY KEY AUTOINCREMENT,\n"
        "    `email` TEXT NOT NULL /* a comment */ COLLATE NOCASE UNIQUE,\n"
        "    \"price\" INTEGER CHECK (price <> '' OR price || 'x' <= 'z'),\n"
        '    "team_id" BIGINT NOT NULL '
        "CONSTRAINT fk_team REFERENCES teams (id) ON DELETE CASCADE NOT DEFERRABLE,\n"
        "    double INTEGER GENERATED ALWAYS AS (id * 2) VIRTUAL,\n"
        "    triple AS (id * 3),\n"
        '    "note" VARCHAR(20),\n'
        "    CHECK (length(email) > 3)\n"
        ")"
    )
    assert db.fetch_one("SELECT id, price, double, triple, note FROM users") == {
        "id": 2,
        "price": 12,
        "double": 4,
        "triple": 6,
        "note": "x",
    }
    assert definition(db, "users_price").startswith("CREATE INDEX users_price")
    assert definition(db, "cleanup").startswith("CREATE TRIGGER cleanup")
    assert db.fetch_all("SELECT * FROM mail") == [{"email": "ada@example.com"}]
    assert db.fetch_value("SELECT seq FROM sqlite_sequence WHERE name = 'users'") == 2
    db.execute("INSERT INTO users (email, team_id) VALUES ('bob@example.com', 1)")
    assert db.fetch_value("SELECT max(id) FROM users") == 3  # the counter doesn't restart


def test_change_to_an_auto_incrementing_key(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE a (id BIGINT, name TEXT, PRIMARY KEY (id ASC))")
    db.execute("CREATE TABLE b (id BIGINT PRIMARY KEY, name TEXT)")
    db.execute("CREATE TABLE c (id BIGINT, name TEXT, PRIMARY KEY (id, name))")
    for table_name in ("a", "b"):
        db.execute(f"INSERT INTO {table_name} VALUES (7, 'x')")
        with schema.table(table_name) as table:
            table.id().change()
        assert definition(db, table_name) == (
            f'CREATE TABLE "{table_name}" (\n    "id" INTEGER PRIMARY KEY AUTOINCREMENT,\n    name TEXT\n)'
        )
        db.execute(f"INSERT INTO {table_name} (name) VALUES ('y')")
        assert db.fetch_value(f"SELECT max(id) FROM {table_name}") == 8
    with (
        pytest.raises(sqlite3.OperationalError, match="more than one primary key"),
        schema.table("c") as table,
    ):
        table.id().change()


def test_the_table_options_stay(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE k (code TEXT PRIMARY KEY, amount INTEGER) WITHOUT ROWID, STRICT")
    with schema.table("k") as table:
        table.text("amount").nullable().change()
    assert definition(db, "k").endswith(") WITHOUT ROWID, STRICT")


def test_drop_column_removes_the_indexes_and_constraints_that_use_it(schema: Schema, db: Recorder) -> None:
    db.execute(
        "CREATE TABLE t (a INTEGER, b INTEGER, c INTEGER, d INTEGER, "
        "CONSTRAINT pair_unique UNIQUE (a, b), CHECK (b > 0), CONSTRAINT b CHECK (c > 0))"
    )
    db.execute("CREATE INDEX t_b ON t (b)")
    db.execute("CREATE INDEX t_partial ON t (c) WHERE b > 0")
    db.execute("CREATE INDEX t_c ON t (c)")
    db.execute("INSERT INTO t VALUES (1, 2, 3, 4)")
    with schema.table("t") as table:
        table.drop_column("b", "d")
    assert (
        definition(db, "t")
        == 'CREATE TABLE "t" (\n    a INTEGER,\n    c INTEGER,\n    CONSTRAINT b CHECK (c > 0)\n)'
    )
    indexes = db.fetch_all("SELECT name FROM sqlite_master WHERE type = 'index'")
    assert indexes == [{"name": "t_c"}]
    assert db.fetch_all("SELECT * FROM t") == [{"a": 1, "c": 3}]
    with pytest.raises(MigrationError, match="'z' doesn't exist"), schema.table("t") as table:
        table.drop_column("z")


def test_primary_keys(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE a (id INTEGER CONSTRAINT pk PRIMARY KEY AUTOINCREMENT, name TEXT)")
    db.execute("CREATE TABLE b (id INTEGER, line INTEGER, PRIMARY KEY (id, line))")
    db.execute("CREATE TABLE c (id INTEGER NOT NULL)")
    with schema.table("a") as table:
        table.drop_primary()
    with schema.table("b") as table:
        table.drop_primary()
        table.primary("line")
    assert definition(db, "a") == 'CREATE TABLE "a" (\n    id INTEGER,\n    name TEXT\n)'
    assert definition(db, "b").endswith('CONSTRAINT "b_pkey" PRIMARY KEY ("line")\n)')
    with pytest.raises(MigrationError, match="has no primary key"), schema.table("c") as table:
        table.drop_primary()


def test_foreign_keys(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE p (id INTEGER PRIMARY KEY, x INTEGER, y INTEGER, UNIQUE (x, y))")
    db.execute(
        "CREATE TABLE f (a INTEGER CONSTRAINT fa REFERENCES p, b INTEGER REFERENCES p (id), "
        "x INTEGER, y INTEGER, z INTEGER, CHECK (x > 0), "
        "CONSTRAINT fxy FOREIGN KEY (x, y) REFERENCES p (x, y), FOREIGN KEY (z) REFERENCES p (id))"
    )
    with schema.table("f") as table:
        table.drop_foreign("fa")  # inline, by name
        table.drop_foreign(["b"])  # inline, by column
        table.drop_foreign("FXY")  # table constraint, by name
        table.drop_foreign(["z"])  # table constraint, by columns
        table.foreign("x").references("p").cascade_on_delete()
    assert definition(db, "f") == (
        'CREATE TABLE "f" (\n    a INTEGER,\n    b INTEGER,\n    x INTEGER,\n    y INTEGER,\n    z INTEGER,\n'
        "    CHECK (x > 0),\n"
        '    CONSTRAINT "f_x_foreign" FOREIGN KEY ("x") REFERENCES "p" ("id") ON DELETE CASCADE\n)'
    )
    with pytest.raises(MigrationError, match="'missing' doesn't exist"), schema.table("f") as table:
        table.drop_foreign("missing")


def test_several_changes_become_a_single_rebuild(users: Schema, db: Recorder) -> None:
    with users.table("users") as table:
        table.text("name").change()
        table.drop_column("email")
        table.rename_column("name", "full_name")  # direct: it closes the first rebuild
        table.text("full_name").nullable().change()
    assert sum(sql.startswith('CREATE TABLE "__remige_tmp_users"') for sql in db.sql) == 2
    assert users.columns("users") == ["id", "full_name"]


def test_rebuilding_a_table_that_doesnt_exist(schema: Schema) -> None:
    with pytest.raises(MigrationError, match="'ghost' doesn't exist"), schema.table("ghost") as table:
        table.drop_column("x")


def test_legacy_alter_table_goes_back_as_it_was(users: Schema, db: Recorder) -> None:
    db.execute("PRAGMA legacy_alter_table = ON")
    with users.table("users") as table:
        table.string("name", 100).nullable().change()
    assert db.fetch_value("PRAGMA legacy_alter_table") == 1
    db.execute("PRAGMA legacy_alter_table = OFF")
    with users.table("users") as table:
        table.text("email").change()
    assert db.fetch_value("PRAGMA legacy_alter_table") == 0


def test_without_autoincrement_the_counter_is_left_alone(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE a (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT)")
    db.execute("CREATE TABLE b (id INTEGER PRIMARY KEY, name TEXT)")
    db.execute("INSERT INTO a (name) VALUES ('x')")
    with schema.table("b") as table:
        table.drop_column("name")
    with schema.table("a") as table:
        table.integer("id").change()  # no more AUTOINCREMENT: the counter goes away
    assert db.fetch_all("SELECT * FROM sqlite_sequence") == []
    assert (
        definition(db, "a") == 'CREATE TABLE "a" (\n    "id" INTEGER NOT NULL PRIMARY KEY,\n    name TEXT\n)'
    )


def test_collation_and_special_rebuilds(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE p (id INTEGER PRIMARY KEY)")
    db.execute("CREATE TABLE single (x INTEGER)")
    db.execute("INSERT INTO single VALUES (1)")
    with schema.table("single") as table:
        table.drop_column("x")  # no column in common: nothing to copy
        table.string("name").collation("NOCASE").default(Expression("'anonymous'"))
        table.foreign_id("p_id").default(Expression("1")).references("p")
    assert definition(db, "single") == (
        'CREATE TABLE "single" (\n'
        '    "name" VARCHAR(255) NOT NULL DEFAULT (\'anonymous\') COLLATE "NOCASE",\n'
        '    "p_id" BIGINT NOT NULL DEFAULT (1),\n'
        '    CONSTRAINT "single_p_id_foreign" FOREIGN KEY ("p_id") REFERENCES "p" ("id")\n'
        ")"
    )
    assert db.fetch_all("SELECT * FROM single") == []


def test_drop_inline_keys_next_to_other_constraints(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE p (id INTEGER PRIMARY KEY)")
    db.execute(
        "CREATE TABLE f (id INTEGER NOT NULL PRIMARY KEY, a INTEGER NOT NULL REFERENCES p, CHECK (a > 0))"
    )
    with schema.table("f") as table:
        table.drop_primary()
        table.drop_foreign(["a"])
    assert definition(db, "f") == (
        'CREATE TABLE "f" (\n    id INTEGER NOT NULL,\n    a INTEGER NOT NULL,\n    CHECK (a > 0)\n)'
    )


# -- types, enum, CHECK, table options, indexes, counters and native DROP COLUMN --


def test_types_and_enum(schema: Schema, db: Recorder) -> None:
    with schema.create("t") as table:
        table.id().starting_value(1000)
        table.tiny_integer("a").default(1)
        table.medium_text("b").nullable()
        table.long_text("c").nullable()
        table.ip_address("d").nullable()
        table.mac_address("e").nullable()
        table.year("f").nullable()
        table.datetime("g", precision=3).nullable()  # SQLite has no precision: ignored
        table.custom("h", "NUMERIC").nullable()
        table.enum("status", ["draft", "published"]).default("draft")
    assert definition(db, "t") == (
        'CREATE TABLE "t" (\n'
        '    "id" INTEGER PRIMARY KEY AUTOINCREMENT,\n'
        '    "a" TINYINT NOT NULL DEFAULT 1,\n'
        '    "b" TEXT,\n'
        '    "c" TEXT,\n'
        '    "d" VARCHAR(45),\n'
        '    "e" VARCHAR(17),\n'
        '    "f" INTEGER,\n'
        '    "g" DATETIME,\n'
        '    "h" NUMERIC,\n'
        "    \"status\" VARCHAR(255) NOT NULL DEFAULT 'draft' "
        "CONSTRAINT \"t_status_check\" CHECK (\"status\" IN ('draft', 'published'))\n"
        ")"
    )
    db.execute("INSERT INTO t (status) VALUES ('published')")
    assert db.fetch_value("SELECT id FROM t") == 1000
    with pytest.raises(IntegrityError) as caught:
        db.execute("INSERT INTO t (status) VALUES ('other')")
    assert caught.value.constraint == "t_status_check"


def test_changing_an_enum_replaces_the_constraint(schema: Schema, db: Recorder) -> None:
    with schema.create("t") as table:
        table.integer("n").nullable()
        table.enum("status", ["a", "b"])
    with schema.table("t") as table:
        table.enum("status", ["a", "b", "c"]).change()
    sql = definition(db, "t")
    assert sql.count("CHECK") == 1 and "'c'" in sql
    with schema.table("t") as table:
        table.string("status").change()  # no longer an enum: the constraint goes away
    assert "CHECK" not in definition(db, "t")


def test_options(schema: Schema, db: Recorder) -> None:
    with schema.create("k") as table:
        table.strict()
        table.without_rowid()
        table.unlogged()  # PostgreSQL only: ignored here
        table.string("code").primary()
        table.decimal("price").nullable()
        table.boolean("active").default(True)
        table.float("weight").nullable()
        table.binary("data").nullable()
        table.custom("anything", "ANY").nullable()
    assert definition(db, "k") == (
        'CREATE TABLE "k" (\n'
        '    "code" TEXT NOT NULL,\n'
        '    "price" ANY,\n'
        '    "active" INTEGER NOT NULL DEFAULT 1,\n'
        '    "weight" REAL,\n'
        '    "data" BLOB,\n'
        '    "anything" ANY,\n'
        '    CONSTRAINT "k_pkey" PRIMARY KEY ("code")\n'
        ") STRICT, WITHOUT ROWID"
    )
    with schema.table("k") as table:  # later too, the types follow the STRICT table
        table.string("note").nullable()
    assert '"note" TEXT' in definition(db, "k")


def test_temporary_and_if_not_exists(schema: Schema, db: Recorder) -> None:
    with schema.create("t") as table:
        table.temporary()
        table.integer("a")
    assert db.sql[0].startswith('CREATE TEMPORARY TABLE "t"')
    with schema.create("u") as table:
        table.if_not_exists()
        table.integer("a").index()
    db.sql.clear()
    with schema.create("u") as table:  # already there: no CREATE and no indexes
        table.if_not_exists()
        table.integer("a").index()
    assert [sql for sql in db.sql if not sql.startswith("SELECT")] == []


def test_check_and_drop_check(schema: Schema, db: Recorder) -> None:
    db.execute(
        "CREATE TABLE t (a INTEGER CONSTRAINT a_pos CHECK (a > 0), b INTEGER, CONSTRAINT b_pos CHECK (b > 0))"
    )
    with schema.create("v") as table:
        table.integer("x")
        table.check("x < 10", "x_small")
    assert 'CONSTRAINT "x_small" CHECK (x < 10)' in definition(db, "v")
    with schema.table("t") as table:
        table.check("a < b", "a_less_than_b")
        table.drop_check("b_pos")
        table.drop_check("a_pos")
    assert definition(db, "t") == (
        'CREATE TABLE "t" (\n    a INTEGER,\n    b INTEGER,\n    CONSTRAINT "a_less_than_b" CHECK (a < b)\n)'
    )
    with (
        pytest.raises(MigrationError, match="CHECK constraint 'missing' doesn't exist"),
        schema.table("t") as table,
    ):
        table.drop_check("missing")


def test_indexes(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE u (email TEXT, deleted_at TEXT)")
    with schema.table("u") as table:
        table.unique("email", where="deleted_at IS NULL")
        table.index(Expression("lower(email)"), "u_email_lower")
    assert definition(db, "u_email_unique") == (
        'CREATE UNIQUE INDEX "u_email_unique" ON "u" ("email") WHERE deleted_at IS NULL'
    )
    assert definition(db, "u_email_lower") == 'CREATE INDEX "u_email_lower" ON "u" (lower(email))'
    with pytest.raises(MigrationError, match="has no index methods"), schema.table("u") as table:
        table.index("email", algorithm="gin")
    with pytest.raises(MigrationError, match="spatial_index"), schema.table("u") as table:
        table.spatial_index("email")
    with pytest.raises(MigrationError, match="FTS5"), schema.table("u") as table:
        table.fulltext("email")


def test_native_drop_column(schema: Schema, db: Recorder) -> None:
    db.execute(
        "CREATE TABLE t (id INTEGER PRIMARY KEY, a TEXT CHECK (a <> ''), b TEXT, c TEXT, CHECK (id > 0))"
    )
    db.execute("CREATE INDEX t_b ON t (b)")
    db.execute("INSERT INTO t VALUES (1, 'x', 'y', 'z')")
    db.sql.clear()
    with schema.table("t") as table:
        table.drop_column("a", "c")  # no index or constraint uses them: ALTER TABLE ... DROP COLUMN
    executed = [sql for sql in db.sql if not sql.startswith("SELECT")]
    assert executed == ['ALTER TABLE "t" DROP COLUMN "a"', 'ALTER TABLE "t" DROP COLUMN "c"']
    assert db.fetch_all("SELECT * FROM t") == [{"id": 1, "b": "y"}]
    db.sql.clear()
    with schema.table("t") as table:
        table.drop_column("b")  # it has an index: the table is rebuilt
    assert any(sql.startswith('CREATE TABLE "__remige_tmp_t"') for sql in db.sql)


@pytest.mark.parametrize(
    "table_sql",
    [
        "CREATE TABLE t (id INTEGER, x INTEGER PRIMARY KEY)",
        "CREATE TABLE t (id INTEGER, x INTEGER UNIQUE)",
        "CREATE TABLE t (id INTEGER, x INTEGER REFERENCES p (id))",
        "CREATE TABLE t (id INTEGER, x INTEGER, CHECK (x > id))",
        "CREATE TABLE t (id INTEGER CHECK (id <> x), x INTEGER)",
    ],
)
def test_drop_column_that_needs_a_rebuild(schema: Schema, db: Recorder, table_sql: str) -> None:
    db.execute("CREATE TABLE p (id INTEGER PRIMARY KEY)")
    db.execute(table_sql)
    with schema.table("t") as table:
        table.drop_column("x")
    assert any(sql.startswith('CREATE TABLE "__remige_tmp_t"') for sql in db.sql)
    assert schema.columns("t") == ["id"]


def test_drop_column_after_a_rebuild_is_queued(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE t (a INTEGER, b INTEGER)")
    db.sql.clear()
    with schema.table("t") as table:
        table.check("b > 0", "b_pos")
        table.drop_column("b")  # the CHECK just added uses it: a single rebuild
    assert sum(sql.startswith('CREATE TABLE "__remige_tmp_t"') for sql in db.sql) == 1
    assert schema.columns("t") == ["a"]


def test_starting_value_on_an_added_column(schema: Schema, db: Recorder) -> None:
    db.execute("CREATE TABLE t (name TEXT)")
    with schema.table("t") as table:
        table.increments("id").starting_value(50)
    db.execute("INSERT INTO t (name) VALUES ('a')")
    assert db.fetch_value("SELECT id FROM t") == 50


def test_tables_and_drop_all_tables(schema: Schema, db: Recorder) -> None:
    with schema.create("b") as table:
        table.id()
    with schema.create("a") as table:
        table.integer("x")
    db.execute("CREATE VIEW v AS SELECT * FROM a")
    assert schema.tables() == ["a", "b"]  # sqlite_sequence doesn't count
    assert schema.drop_all_tables() == ["a", "b"]
    assert db.fetch_all("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'") == []


def test_minimum_version(db: Recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 34, 1))
    monkeypatch.setattr(sqlite3, "sqlite_version", "3.34.1")
    with pytest.raises(MigrationError, match=r"SQLite 3\.35 or later \(this Python has 3\.34\.1\)"):
        Schema(db, "sqlite").has_table("t")
