"""The :class:`TableInfo` and its helpers: the table order and defaults as Python values."""

from __future__ import annotations

from typing import Any

import pytest

from remige.modules.database.schema.inspection import (
    ColumnInfo,
    ForeignKeyInfo,
    TableInfo,
    dependency_order,
    plain_default,
)


def table(name: str, *referenced: str) -> TableInfo:
    """A table with a foreign key to each of the ``referenced`` tables."""
    keys = [ForeignKeyInfo(None, [f"{other}_id"], other, ["id"]) for other in referenced]
    return TableInfo(name, [ColumnInfo("id", "INTEGER")], foreign_keys=keys)


def test_the_defaults_of_an_empty_table() -> None:
    info = TableInfo("t")
    assert (info.columns, info.primary, info.indexes, info.foreign_keys, info.checks) == ([], [], [], [], [])
    assert info.primary_name is None and info.comment is None
    column = ColumnInfo("a", "TEXT")
    assert column.nullable and column.default is None and not column.auto_increment
    assert column.generated is None and column.collation is None and column.comment is None


def test_column_finds_the_column_by_name() -> None:
    info = TableInfo("t", [ColumnInfo("a", "TEXT"), ColumnInfo("b", "INTEGER")])
    assert info.column("b").sql_type == "INTEGER"
    with pytest.raises(StopIteration):
        info.column("c")


def test_stored_columns_leaves_out_generated_columns() -> None:
    info = TableInfo(
        "t",
        [
            ColumnInfo("a", "INTEGER"),
            ColumnInfo("double", "INTEGER", generated=("a * 2", True)),
            ColumnInfo("b", "TEXT"),
        ],
    )
    assert info.stored_columns == ["a", "b"]


def test_references_ignores_the_table_itself() -> None:
    info = table("employees", "departments", "employees", "departments")
    assert info.references == {"departments"}


def test_dependency_order_puts_referenced_tables_first() -> None:
    tables = {
        "comments": table("comments", "posts", "users"),
        "posts": table("posts", "users"),
        "users": table("users"),
        "tags": table("tags"),
    }
    assert dependency_order(tables) == ["tags", "users", "posts", "comments"]


def test_dependency_order_ignores_unlisted_tables_and_self_references() -> None:
    tables = {"b": table("b", "external", "b"), "a": table("a", "b")}
    assert dependency_order(tables) == ["b", "a"]


def test_dependency_order_breaks_a_cycle_at_the_first_table_in_alphabetical_order() -> None:
    tables = {"users": table("users", "teams"), "teams": table("teams", "users")}
    assert dependency_order(tables) == ["teams", "users"]


def test_dependency_order_breaks_the_cycle_at_a_table_that_belongs_to_it() -> None:
    # "a" references the cycle b <-> c but isn't part of it: the cycle is broken at "b"
    tables = {"a": table("a", "b"), "b": table("b", "c"), "c": table("c", "b")}
    assert dependency_order(tables) == ["b", "a", "c"]


def test_dependency_order_with_a_long_cycle() -> None:
    tables = {"x": table("x", "y"), "y": table("y", "z"), "z": table("z", "x")}
    order = dependency_order(tables)
    assert order[0] == "x" and sorted(order) == ["x", "y", "z"]


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        (None, (False, None)),
        ("NULL", (True, None)),
        ("null", (True, None)),
        ("true", (True, True)),
        ("FALSE", (True, False)),
        ("'draft'", (True, "draft")),
        ("'it''s'", (True, "it's")),
        ("''", (True, "")),
        ("'draft'::character varying", (True, "draft")),
        ("  'draft' ", (True, "draft")),
        ("(12)", (True, 12)),
        ("((-3))", (True, -3)),
        ("12", (True, 12)),
        ("1.5", (True, 1.5)),
        ("(NULL)", (True, None)),
        ("CURRENT_TIMESTAMP", (False, "CURRENT_TIMESTAMP")),
        ("(CURRENT_TIMESTAMP)", (False, "CURRENT_TIMESTAMP")),
        ("now()", (False, "now()")),
        ("'a' || 'b'", (False, "'a' || 'b'")),
        ("'no end", (False, "'no end")),
        ("(a) + (b)", (False, "(a) + (b)")),
        ("((1)", (False, "((1)")),
    ],
)
def test_plain_default(sql: str | None, expected: tuple[bool, Any]) -> None:
    result = plain_default(sql)
    assert result == expected
    assert type(result[1]) is type(expected[1])
