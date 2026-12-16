"""``reflect``: from a table read from the database to the :class:`Table` that creates it."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from remige import MigrationError
from remige.modules.database import Connection, Expression, Schema
from remige.modules.database.schema import (
    CheckInfo,
    Column,
    ColumnInfo,
    ForeignKeyInfo,
    IndexInfo,
    PostgresDialect,
    Table,
    TableInfo,
    reflect,
)
from remige.modules.database.schema.reflect import (
    default_value,
    enum_columns,
    enum_values,
    portable,
    read_tables,
)

from .conftest import FakePostgres, Recorder, definition


@pytest.fixture
def other() -> Iterator[Schema]:
    """A second in-memory SQLite, where the tables read from the first one are created again."""
    connection = Connection(sqlite3.connect(":memory:", autocommit=False))
    yield Schema(connection, "sqlite")
    connection.raw.close()


@pytest.fixture
def posts(schema: Schema) -> Schema:
    with schema.create("teams") as table:
        table.id()
        table.string("name", 80).collation("NOCASE").unique()
    with schema.create("posts") as table:
        table.id()
        table.string("title", 120)
        table.enum("status", ["draft", "published"]).default("draft")
        table.decimal("price", 10, 2).default(Decimal("1.5"))
        table.boolean("active").default(True)
        table.text("note").nullable()
        table.datetime("created").use_current()
        table.integer("double").stored_as("length(title) * 2")
        table.integer("triple").virtual_as("length(title) * 3")
        table.foreign_id("team_id").references("teams").cascade_on_delete()
        table.index(["title", "status"])
        table.index("note", "posts_note_filled", where="note IS NOT NULL")
        table.index(Expression("lower(title)"), "posts_title_lower")
        table.check("price >= 0", "price_positive")
    with schema.create("lines") as table:
        table.integer("order_id")
        table.integer("line")
        table.primary(["order_id", "line"])
    return schema


def columns(table: Table) -> dict[str, Column]:
    return {column.name: column for column in table.columns}


def operations(table: Table, kind: str) -> list[Any]:
    return [operation for operation in table.operations if operation.kind == kind]


class Unaware(PostgresDialect):
    """A dialect that recognizes no column type: everything is ``custom``."""

    def abstract_type(self, column: ColumnInfo) -> tuple[str, dict[str, Any]]:
        return "custom", {"sql_type": column.sql_type}


def unaware() -> Unaware:
    return Unaware(FakePostgres(), FakePostgres())


def test_a_table_read_and_created_elsewhere_is_identical(posts: Schema, other: Schema) -> None:
    for name in ("teams", "posts", "lines"):
        original = posts.inspect(name)
        other.dialect.create(reflect(original, posts.dialect))
        assert other.inspect(name) == original
        assert definition(other.db, name) == definition(posts.db, name)


def test_reflect_recognizes_types_defaults_and_constraints(posts: Schema) -> None:
    table = reflect(posts.inspect("posts"), posts.dialect)
    assert table.name == "posts" and table.creating
    c = columns(table)
    assert c["id"].type == "big_increments" and c["id"].auto_increment
    assert (c["title"].type, c["title"].params) == ("string", {"length": 120})
    assert (c["status"].type, c["status"].params) == ("enum", {"values": ["draft", "published"]})
    assert c["status"].default_value == "draft"
    assert c["price"].default_value == Decimal("1.5") and isinstance(c["price"].default_value, Decimal)
    assert c["active"].default_value is True
    assert c["note"].is_nullable and not c["note"].has_default
    assert c["created"].default_value == Expression("CURRENT_TIMESTAMP")
    assert c["double"].generated == ("length(title) * 2", True)
    assert c["triple"].generated == ("length(title) * 3", False)
    # enum() writes the enum's constraint again: it doesn't become a check
    assert [(o.name, o.expression) for o in operations(table, "check")] == [("price_positive", "price >= 0")]
    # automatic names aren't repeated: the schema builder generates them again
    indexes = operations(table, "index")
    assert [(o.name, o.columns, o.where) for o in indexes] == [
        ("posts_title_status_index", ["title", "status"], None),
        ("posts_note_filled", ["note"], "note IS NOT NULL"),
        ("posts_title_lower", [Expression("lower(title)")], None),
    ]
    (key,) = operations(table, "foreign")
    assert key.name is None and key.foreign.name is None
    assert (key.foreign.on_table, key.foreign.on_columns) == ("teams", ["id"])
    assert (key.foreign.delete_action, key.foreign.update_action) == ("cascade", None)
    assert operations(table, "primary") == []


def test_reflect_with_the_collation_on_the_same_database(posts: Schema) -> None:
    name = columns(reflect(posts.inspect("teams"), posts.dialect))["name"]
    assert name.collation_name == "NOCASE"


def test_reflect_for_another_database_drops_the_collation(posts: Schema) -> None:
    info = posts.inspect("posts")
    table = reflect(posts.inspect("teams"), posts.dialect, same_database=False)
    assert columns(table)["name"].collation_name is None
    # on SQLite portable_expression removes nothing
    copy = reflect(info, posts.dialect, same_database=False)
    assert columns(copy)["double"].generated == ("length(title) * 2", True)
    assert [o.expression for o in operations(copy, "check")] == ["price >= 0"]
    assert operations(copy, "index")[2].columns == [Expression("lower(title)")]


def test_reflect_composite_and_named_primary_key() -> None:
    info = TableInfo(
        "lines",
        [ColumnInfo("a", "INTEGER", nullable=False), ColumnInfo("b", "INTEGER", nullable=False)],
        primary=["a", "b"],
        primary_name="lines_key",
    )
    (primary,) = operations(reflect(info, unaware()), "primary")
    assert (primary.columns, primary.name) == (["a", "b"], "lines_key")
    info.primary_name = "lines_pkey"  # the default name isn't repeated
    (primary,) = operations(reflect(info, unaware()), "primary")
    assert primary.name is None


def test_reflect_primary_key_on_a_non_incrementing_column() -> None:
    info = TableInfo("uncles", [ColumnInfo("code", "TEXT", nullable=False)], primary=["code"])
    table = reflect(info, unaware())
    (primary,) = operations(table, "primary")
    assert primary.columns == ["code"] and primary.name is None
    assert not columns(table)["code"].is_nullable


def test_reflect_unique_indexes_named_keys_and_comments() -> None:
    info = TableInfo(
        "children",
        [
            ColumnInfo("x", "TEXT"),
            ColumnInfo("y", "TEXT", comment="the y"),
            ColumnInfo("parent", "INTEGER"),
        ],
        indexes=[
            IndexInfo("", ["x", "y"], unique=True),
            IndexInfo("children_x_unique", ["x"], unique=True),
            IndexInfo("children_y_searched", ["y"], algorithm="hash"),
        ],
        foreign_keys=[
            ForeignKeyInfo("children_to_parent", ["parent"], "parents", ["id"], on_update="cascade"),
        ],
        checks=[
            CheckInfo(None, "x <> y"),
            CheckInfo("children_x_check", "x IN (1, 2)"),  # looks like an enum, but not of strings
        ],
        comment="the children",
    )
    table = reflect(info, unaware())
    assert table.table_comment == "the children"
    c = columns(table)
    assert c["y"].comment_text == "the y" and c["x"].comment_text is None
    assert c["x"].type == "custom" and c["x"].params == {"sql_type": "TEXT"}
    assert [(o.name, o.columns) for o in operations(table, "unique")] == [
        ("children_x_y_unique", ["x", "y"]),
        ("children_x_unique", ["x"]),
    ]
    (index,) = operations(table, "index")
    assert (index.name, index.algorithm) == ("children_y_searched", "hash")
    (key,) = operations(table, "foreign")
    assert key.foreign.name == "children_to_parent" and key.foreign.update_action == "cascade"
    assert key.foreign.delete_action is None
    assert [(o.name, o.expression) for o in operations(table, "check")] == [
        ("children_check_1", "x <> y"),
        ("children_x_check", "x IN (1, 2)"),
    ]


def test_reflect_increments_on_postgres_has_no_default_or_nullable(pg: FakePostgres) -> None:
    info = TableInfo(
        "statuses",
        [ColumnInfo("id", "integer", nullable=False, default="nextval('x')", auto_increment=True)],
        primary=["id"],
    )
    table = reflect(info, PostgresDialect(pg, pg))
    column = columns(table)["id"]
    assert column.type == "increments" and column.auto_increment and not column.has_default
    assert operations(table, "primary") == []


def test_read_tables(posts: Schema) -> None:
    dialect = posts.dialect
    assert list(read_tables(dialect)) == ["lines", "posts", "teams"]
    assert list(read_tables(dialect, skip="lines")) == ["posts", "teams"]
    read = read_tables(dialect, ["TEAMS", "lines"])
    assert list(read) == ["teams", "lines"]
    assert read["teams"] == posts.inspect("teams")


def test_read_tables_missing_table(posts: Schema) -> None:
    with pytest.raises(MigrationError, match="The table 'customers' doesn't exist."):
        read_tables(posts.dialect, ["teams", "customers"])


def test_read_tables_without_tables(schema: Schema, db: Recorder) -> None:
    with pytest.raises(MigrationError, match="There are no tables in the database."):
        read_tables(schema.dialect)
    with schema.create("migrations") as table:
        table.id()
    with pytest.raises(MigrationError, match="There are no tables"):
        read_tables(schema.dialect, skip="migrations")


def test_portable_removes_postgres_casts(pg: FakePostgres) -> None:
    info = TableInfo(
        "posts",
        [
            ColumnInfo("title", "text", default="'draft'::character varying"),
            ColumnInfo("size", "integer", generated=("length((title)::text)", True)),
            ColumnInfo("key", "text", default="lower(('A'::character varying)::text)"),
            ColumnInfo("note", "text"),
        ],
        indexes=[
            IndexInfo("i1", [Expression("lower((title)::text)"), "note"], where="(note)::text <> ''::text"),
            IndexInfo("i2", ["note"]),
        ],
        checks=[CheckInfo("c", "(title)::text <> 'x::text'::text")],
    )
    copy = portable(info, PostgresDialect(pg, pg))
    assert copy.column("title").default == "'draft'::character varying"  # a literal: it stays
    assert copy.column("size").generated == ("length((title))", True)
    assert copy.column("key").default == "lower(('A'))"
    assert copy.column("note").default is None
    assert copy.indexes[0].columns == [Expression("lower((title))"), "note"]
    assert copy.indexes[0].where == "(note) <> ''"
    assert copy.indexes[1].where is None
    assert copy.checks[0].expression == "(title) <> 'x::text'"
    # the original doesn't change
    assert info.column("size").generated == ("length((title)::text)", True)
    assert info.checks[0].expression == "(title)::text <> 'x::text'::text"


@pytest.mark.parametrize(
    ("default", "kind", "expected"),
    [
        ("CURRENT_TIMESTAMP", "datetime", Expression("CURRENT_TIMESTAMP")),
        ("current_timestamp(3)", "datetime", Expression("CURRENT_TIMESTAMP")),
        ("now()", "datetime_tz", Expression("CURRENT_TIMESTAMP")),
        ("LOCALTIMESTAMP", "datetime", Expression("CURRENT_TIMESTAMP")),
        ("datetime('now')", "datetime", Expression("CURRENT_TIMESTAMP")),
        ("(datetime('now'))", "datetime", Expression("CURRENT_TIMESTAMP")),
        ("gen_random_uuid()", "uuid", Expression("gen_random_uuid()")),
        ("1", "boolean", True),
        ("0", "boolean", False),
        ("'1'", "boolean", True),
        ("'0'", "boolean", False),
        ("'t'", "boolean", True),
        ("'f'", "boolean", False),
        ("true", "boolean", True),
        ("false", "boolean", False),
        ("'yes'", "boolean", "yes"),
        ("2", "decimal", Decimal("2")),
        ("1.5", "decimal", Decimal("1.5")),
        ("'x'", "decimal", "x"),
        ("1", "integer", 1),
        ("'draft'::character varying", "string", "draft"),
        ("NULL", "string", None),
    ],
)
def test_default_value(default: str, kind: str, expected: Any) -> None:
    value = default_value(ColumnInfo("c", "?", default=default), kind)
    assert value == expected
    assert type(value) is type(expected)


def test_enum_columns_only_with_the_schema_builder_constraint() -> None:
    info = TableInfo(
        "posts",
        [ColumnInfo("status", "text"), ColumnInfo("kind", "text"), ColumnInfo("score", "integer")],
        checks=[
            CheckInfo("posts_status_check", "\"status\" IN ('draft', 'published')"),
            CheckInfo("other_name", "kind IN ('a', 'b')"),
            CheckInfo("posts_score_check", "score >= 0"),
        ],
    )
    assert enum_columns(info) == {"status": ["draft", "published"]}


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("\"status\" IN ('draft', 'published')", ["draft", "published"]),
        ("status IN ('a')", ["a"]),
        ("\"status\" in ('it''s', 'b')", ["it's", "b"]),
        (
            "((status)::text = ANY ((ARRAY['a'::character varying, 'b'::character varying])::text[]))",
            ["a", "b"],
        ),
        ("(status = ANY (ARRAY['x'::text, 'y'::text]))", ["x", "y"]),
        ('"status" IN (1, 2)', None),
        ("status >= 'a'", None),
        ("another IN ('a', 'b')", None),
    ],
)
def test_enum_values(expression: str, expected: list[str] | None) -> None:
    assert enum_values(expression, "status") == expected


@pytest.mark.parametrize(
    ("default", "expected"),
    [
        ("12345678901234567.89", Decimal("12345678901234567.89")),
        ("1.50", Decimal("1.50")),
        ("'1.50'::numeric", Decimal("1.50")),
        ("(-3.10)", Decimal("-3.10")),
        ("'abc'", "abc"),
    ],
)
def test_a_decimal_default_does_not_lose_digits(default: str, expected: object) -> None:
    assert default_value(ColumnInfo("p", "NUMERIC(20, 2)", default=default), "decimal") == expected
