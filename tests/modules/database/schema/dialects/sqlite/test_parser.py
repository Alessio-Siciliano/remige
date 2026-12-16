"""Reading the SQL of ``sqlite_master``: tokens, columns, constraints and indexes."""

from __future__ import annotations

import pytest

from remige import MigrationError
from remige.modules.database.schema.dialects.sqlite import parser as parse


def test_tokens_and_names() -> None:
    tokens = parse.tokenize("a \"b\"\"c\" [d e] `f``g` 'h' X'0F' 1.5e3 -- comment\n /* other */ <=")
    assert [(t.kind, t.identifier) for t in tokens] == [
        ("word", "a"),
        ("quoted", 'b"c'),
        ("quoted", "d e"),
        ("quoted", "f`g"),
        ("string", "h"),
        ("blob", None),
        ("number", None),
        ("punct", None),
        ("punct", None),
    ]


def test_the_table_splits_into_columns_constraints_and_options() -> None:
    sql = "CREATE TABLE t (a INT, b NUMERIC(10, 2), CHECK (a > b), PRIMARY KEY (a)) WITHOUT ROWID"
    table = parse.parse_table(sql)
    assert [parse.span(sql, item) for item in table.items] == [
        "a INT",
        "b NUMERIC(10, 2)",
        "CHECK (a > b)",
        "PRIMARY KEY (a)",
    ]
    assert parse.span(sql, table.options) == "WITHOUT ROWID"
    with pytest.raises(MigrationError, match="Can't read the table definition"):
        parse.parse_table("CREATE TABLE t (a INT")


def test_the_constraints_of_a_column() -> None:
    text = (
        "price DECIMAL(10, 2) CONSTRAINT positive CHECK (price > 0) NOT NULL ON CONFLICT FAIL "
        "DEFAULT -1 NULL COLLATE NOCASE "
        "REFERENCES t (id) ON DELETE SET NULL ON UPDATE SET DEFAULT NOT DEFERRABLE "
        "GENERATED ALWAYS AS (1) STORED AS (2) PRIMARY KEY DESC AUTOINCREMENT UNIQUE"
    )
    name, kind, clauses = parse.split_column(parse.tokenize(text))
    assert (name, parse.span(text, kind)) == ("price", "DECIMAL(10, 2)")
    assert [(c.keyword, c.name, parse.span(text, c.tokens)) for c in clauses] == [
        ("CHECK", "positive", "CONSTRAINT positive CHECK (price > 0)"),
        ("NOT NULL", None, "NOT NULL ON CONFLICT FAIL"),
        ("DEFAULT", None, "DEFAULT -1"),
        ("NULL", None, "NULL"),
        ("COLLATE", None, "COLLATE NOCASE"),
        ("REFERENCES", None, "REFERENCES t (id) ON DELETE SET NULL ON UPDATE SET DEFAULT NOT DEFERRABLE"),
        ("GENERATED", None, "GENERATED ALWAYS AS (1) STORED"),
        ("AS", None, "AS (2)"),
        ("PRIMARY", None, "PRIMARY KEY DESC AUTOINCREMENT"),
        ("UNIQUE", None, "UNIQUE"),
    ]
    # a NOT that doesn't open NOT NULL is part of the type (or of the constraint before it)
    assert parse.span("x NOT", parse.split_column(parse.tokenize("x NOT"))[1]) == "NOT"


def test_key_columns_and_names() -> None:
    key = parse.tokenize("CONSTRAINT fk FOREIGN KEY ([A], b DESC) REFERENCES t (x, y)")
    assert parse.foreign_columns(key) == ["a", "b"]
    assert parse.constraint_name(key) == "fk" and parse.table_constraint(key) == "FOREIGN"
    primary = parse.tokenize("PRIMARY KEY (id ASC, line)")
    assert parse.primary_columns(primary) == ["id", "line"]
    assert parse.constraint_name(primary) is None and parse.table_constraint(primary) == "PRIMARY"
    assert parse.mentions(parse.tokenize("CHECK (\"Price\" > 'price')"), "price")
    assert not parse.mentions(parse.tokenize("CHECK (cost > 'price')"), "price")
    assert not parse.same_name(None, "x")


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE INDEX old ON t (a)",
        "CREATE UNIQUE INDEX IF NOT EXISTS old ON t (a)",
        'CREATE INDEX main."old" ON t (a)',
    ],
)
def test_rename_an_index(sql: str) -> None:
    assert parse.rename_index(sql, 'new"').replace("main.", "").endswith('"new""" ON t (a)')


def test_the_columns_of_an_index() -> None:
    sql = "CREATE INDEX i ON main.t (a, lower(b)) WHERE c > 0"
    assert [t.text for t in parse.index_columns(sql)] == [
        "(",
        "a",
        ",",
        "lower",
        "(",
        "b",
        ")",
        ")",
        "WHERE",
        "c",
        ">",
        "0",
    ]
