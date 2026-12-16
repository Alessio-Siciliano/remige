"""The structure of an SQLite table, read from the ``PRAGMA`` statements and the ``CREATE TABLE`` text."""

from __future__ import annotations

from typing import Any

import pytest

from remige import MigrationError
from remige.modules.database import Expression, Schema
from remige.modules.database.schema import (
    CheckInfo,
    ColumnInfo,
    ForeignKeyInfo,
    IndexInfo,
    SQLiteDialect,
)
from remige.modules.database.schema.dialects.sqlite.inspection import abstract_type, index_parts

from ...conftest import Recorder


@pytest.fixture
def children(db: Recorder, schema: Schema) -> Schema:
    db.execute("CREATE TABLE parents (a INTEGER, b INTEGER, PRIMARY KEY (a, b))")
    db.execute("CREATE TABLE uncles (code TEXT PRIMARY KEY)")
    db.execute(
        """CREATE TABLE Children (
            id INTEGER NOT NULL,
            pa INTEGER, pb INTEGER,
            uncle TEXT CONSTRAINT children_uncle_fk REFERENCES uncles ON DELETE SET NULL ON UPDATE NO ACTION,
            uncle2 TEXT REFERENCES uncles (code) ON UPDATE CASCADE,
            score INTEGER CONSTRAINT score_positive CHECK (score >= 0) DEFAULT 0,
            name TEXT COLLATE NOCASE,
            x TEXT, y TEXT,
            total INTEGER AS (score + 1),
            CONSTRAINT children_key PRIMARY KEY (id),
            CONSTRAINT children_parent_fk FOREIGN KEY (PA, pb) REFERENCES parents ON DELETE RESTRICT,
            CHECK (score < (100)),
            UNIQUE (x, y)
        )"""
    )
    db.execute("CREATE INDEX children_expr ON Children (lower(name), score DESC) WHERE score > 0")
    db.execute('CREATE UNIQUE INDEX "children_name_u" ON Children ("name")')
    return schema


def test_the_missing_table(schema: Schema) -> None:
    with pytest.raises(MigrationError, match="The table 'missing' doesn't exist."):
        schema.inspect("missing")


def test_columns(children: Schema) -> None:
    info = children.inspect("children")  # the name is looked up case-insensitively, and read as it is
    assert info.name == "Children"
    assert info.primary == ["id"] and info.primary_name == "children_key"
    assert info.column("id") == ColumnInfo("id", "INTEGER", nullable=False, auto_increment=True)
    assert info.column("pa") == ColumnInfo("pa", "INTEGER")
    assert info.column("score") == ColumnInfo("score", "INTEGER", default="0")
    assert info.column("name").collation == "NOCASE"
    assert info.column("total").generated == ("score + 1", False)
    assert info.stored_columns == ["id", "pa", "pb", "uncle", "uncle2", "score", "name", "x", "y"]
    assert info.comment is None


def test_column_and_table_check_constraints(children: Schema) -> None:
    assert children.inspect("children").checks == [
        CheckInfo("score_positive", "score >= 0"),
        CheckInfo(None, "score < (100)"),
    ]


def test_foreign_keys(children: Schema) -> None:
    assert children.inspect("children").foreign_keys == [
        # REFERENCES uncles without columns: the primary key of uncles; NO ACTION is the default
        ForeignKeyInfo("children_uncle_fk", ["uncle"], "uncles", ["code"], on_delete="set null"),
        ForeignKeyInfo(None, ["uncle2"], "uncles", ["code"], on_update="cascade"),
        # PRIMARY KEY (a, b): the referenced columns in key order
        ForeignKeyInfo("children_parent_fk", ["pa", "pb"], "parents", ["a", "b"], on_delete="restrict"),
    ]


def test_indexes(children: Schema) -> None:
    assert children.inspect("children").indexes == [
        IndexInfo("", ["x", "y"], unique=True),  # from the UNIQUE constraint: SQLite picks the name
        IndexInfo("children_expr", [Expression("lower(name)"), Expression("score DESC")], where="score > 0"),
        IndexInfo("children_name_u", ["name"], unique=True),
    ]


def test_a_non_integer_primary_key_is_not_an_index(children: Schema) -> None:
    info = children.inspect("uncles")
    assert info.primary == ["code"] and info.primary_name is None
    assert info.column("code") == ColumnInfo("code", "TEXT", nullable=False)
    assert info.indexes == []


def test_composite_primary_key(children: Schema) -> None:
    info = children.inspect("parents")
    assert info.primary == ["a", "b"]
    assert [(c.name, c.nullable, c.auto_increment) for c in info.columns] == [
        ("a", False, False),
        ("b", False, False),
    ]


def test_table_from_the_schema_builder(schema: Schema) -> None:
    with schema.create("users") as table:
        table.id()
        table.string("email", 80).unique()
        table.string("name").collation("NOCASE").nullable()
        table.integer("age").default(18)
        table.integer("double").stored_as("age * 2")
        table.check("age >= 0", "age_positive")
    with schema.create("posts") as table:
        table.id()
        table.foreign_id("user_id").references("users").cascade_on_delete()
        table.integer("reviewer_id").nullable()
        table.foreign("reviewer_id", "posts_reviewer").references("users").on_update("cascade")
    users = schema.inspect("users")
    assert users.column("id").auto_increment and users.primary == ["id"]
    assert users.column("email").sql_type == "VARCHAR(80)"
    assert users.column("name").collation == "NOCASE" and users.column("name").nullable
    assert users.column("age").default == "18"
    assert users.column("double").generated == ("age * 2", True)
    assert users.checks == [CheckInfo("age_positive", "age >= 0")]
    assert users.indexes == [IndexInfo("users_email_unique", ["email"], unique=True)]
    assert schema.inspect("posts").foreign_keys == [
        ForeignKeyInfo("posts_user_id_foreign", ["user_id"], "users", ["id"], on_delete="cascade"),
        ForeignKeyInfo("posts_reviewer", ["reviewer_id"], "users", ["id"], on_update="cascade"),
    ]


@pytest.mark.parametrize(
    ("sql", "columns", "where"),
    [
        ('CREATE INDEX i ON t ("a", b)', ["a", "b"], None),
        ("CREATE INDEX i ON t (a COLLATE NOCASE)", [Expression("a COLLATE NOCASE")], None),
        ("CREATE INDEX i ON t (substr(a, 1, 2), b)", [Expression("substr(a, 1, 2)"), "b"], None),
        ("CREATE INDEX i ON t ('a')", [Expression("'a'")], None),
        ("CREATE INDEX i ON t (a) WHERE a IS NOT NULL AND (b > 1)", ["a"], "a IS NOT NULL AND (b > 1)"),
        ("CREATE INDEX i ON t (a)  where  b", ["a"], "b"),
        ("CREATE INDEX i ON t (a", ["a"], None),
    ],
)
def test_index_parts(sql: str, columns: list[Any], where: str | None) -> None:
    assert index_parts(sql) == (columns, where)


@pytest.mark.parametrize(
    ("sql_type", "expected"),
    [
        ("INTEGER", ("integer", {})),
        ("int", ("integer", {})),
        ("BIGINT", ("big_integer", {})),
        ("SMALLINT", ("small_integer", {})),
        ("TINYINT", ("tiny_integer", {})),
        ("BOOLEAN", ("boolean", {})),
        ("TEXT", ("text", {})),
        ("REAL", ("float", {})),
        ("DOUBLE", ("float", {})),
        ("double precision", ("float", {})),
        ("FLOAT", ("float", {})),
        ("DATE", ("date", {})),
        ("TIME", ("time", {})),
        ("DATETIME", ("datetime", {})),
        ("TIMESTAMP", ("datetime", {})),
        ("BLOB", ("binary", {})),
        ("JSON", ("json", {})),
        (" VARCHAR(80) ", ("string", {"length": 80})),
        ("CHARACTER VARYING(10)", ("string", {"length": 10})),
        ("CHAR(2)", ("char", {"length": 2})),
        ("character( 3 )", ("char", {"length": 3})),
        ("NUMERIC(10, 2)", ("decimal", {"precision": 10, "scale": 2})),
        ("DECIMAL(5)", ("decimal", {"precision": 5, "scale": 0})),
        ("NUMERIC", ("custom", {"sql_type": "NUMERIC"})),
        ("VARCHAR", ("custom", {"sql_type": "VARCHAR"})),
        ("VARCHAR(1, 2)", ("custom", {"sql_type": "VARCHAR(1, 2)"})),
        ("CHAR(1, 2)", ("custom", {"sql_type": "CHAR(1, 2)"})),
        ("INTEGER(4)", ("custom", {"sql_type": "INTEGER(4)"})),
        ("UUID", ("custom", {"sql_type": "UUID"})),
        ("", ("custom", {"sql_type": ""})),
        ("VARCHAR(x)", ("custom", {"sql_type": "VARCHAR(x)"})),
        ("my-type", ("custom", {"sql_type": "my-type"})),
    ],
)
def test_abstract_type(sql_type: str, expected: tuple[str, dict[str, Any]]) -> None:
    assert abstract_type(ColumnInfo("c", sql_type)) == expected


def test_abstract_type_of_an_auto_increment() -> None:
    assert abstract_type(ColumnInfo("id", "INTEGER", auto_increment=True)) == ("big_increments", {})


def test_the_dialect_uses_inspect_and_abstract_type(children: Schema, db: Recorder) -> None:
    dialect = SQLiteDialect(db, db)
    assert dialect.inspect("parents") == children.inspect("parents")
    assert dialect.abstract_type(ColumnInfo("c", "VARCHAR(3)")) == ("string", {"length": 3})
    assert dialect.portable_expression("lower(a)") == "lower(a)"
    assert dialect.after_data_sql(children.inspect("parents")) == []


def test_two_foreign_keys_on_the_same_columns_each_have_their_own_name(db: Recorder) -> None:
    db.execute("CREATE TABLE u (id INTEGER PRIMARY KEY)")
    db.execute(
        "CREATE TABLE q (a INTEGER CONSTRAINT q_a_col REFERENCES u (id), "
        "CONSTRAINT q_a_tab FOREIGN KEY (a) REFERENCES u (id) ON UPDATE CASCADE)"
    )
    keys = SQLiteDialect(db, db).inspect("q").foreign_keys
    names = [(key.name, key.on_update) for key in keys]
    assert names == [("q_a_col", None), ("q_a_tab", "cascade")]


def test_repeated_spaces_in_the_type_do_not_matter() -> None:
    assert abstract_type(ColumnInfo("x", "double  precision")) == ("float", {})
