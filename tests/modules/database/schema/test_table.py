"""The :class:`Table`: columns, options and changes collected without touching the database."""

from __future__ import annotations

import pytest

from remige import MigrationError
from remige.modules.database import Expression, Table
from remige.modules.database.schema.table import index_name


def test_columns_have_type_params_and_options() -> None:
    table = Table("users", creating=True)
    email = table.string("email", 100).unique().nullable().comment("contact").collation("NOCASE")
    assert (email.type, email.params, email.unique_index, email.is_nullable) == (
        "string",
        {"length": 100},
        True,
        True,
    )
    assert (email.comment_text, email.collation_name) == ("contact", "NOCASE")
    assert table.decimal("price", 10, 3).params == {"precision": 10, "scale": 3}
    assert table.id().auto_increment and table.increments("n").auto_increment
    assert table.integer("x").index("ix").plain_index == "ix"
    assert not table.integer("y").has_default
    assert table.integer("z").default(None).has_default


def test_the_shortcuts() -> None:
    table = Table("t", creating=True)
    table.timestamps()
    table.timestamps_tz()
    assert [(c.name, c.type, c.is_nullable) for c in table.columns] == [
        ("created_at", "datetime", True),
        ("updated_at", "datetime", True),
        ("created_at", "datetime_tz", True),
        ("updated_at", "datetime_tz", True),
    ]
    now = table.datetime("seen").use_current()
    assert now.default_value == Expression("CURRENT_TIMESTAMP")
    assert table.integer("double").stored_as("x * 2").generated == ("x * 2", True)
    assert table.integer("triple").virtual_as("x * 3").generated == ("x * 3", False)
    changed = table.integer("price").change().using("trim(price)")
    assert changed.is_change and changed.using_expression == "trim(price)"


def test_foreign_keys() -> None:
    table = Table("users", creating=False)
    key = table.foreign_id("team_id").references("teams").null_on_delete()
    assert (key.columns, key.on_table, key.on_columns, key.delete_action) == (
        ["team_id"],
        "teams",
        ["id"],
        "set null",
    )
    key = table.foreign(["a", "b"], "fk").references("other", ["x", "y"]).on_update("NO_ACTION")
    assert (key.name, key.on_columns, key.update_action) == ("fk", ["x", "y"], "no action")
    assert key.cascade_on_delete().delete_action == "cascade"
    assert key.restrict_on_delete().delete_action == "restrict"
    with pytest.raises(MigrationError, match="Invalid action"):
        key.on_delete("drop table users")  # it ends up in the SQL: only the allowed actions


def test_automatic_names_of_indexes_and_keys() -> None:
    table = Table("users", creating=False)
    table.drop_unique(["email"])
    table.drop_index(["a", "b"])
    table.drop_index("my_index")
    table.drop_foreign(["team_id"])
    table.drop_foreign("my_key")
    assert [(c.kind, c.name, c.columns) for c in table.operations] == [
        ("drop_index", "users_email_unique", []),
        ("drop_index", "users_a_b_index", []),
        ("drop_index", "my_index", []),
        ("drop_foreign", "users_team_id_foreign", ["team_id"]),
        ("drop_foreign", "my_key", []),
    ]
    long = index_name("a_table_with_a_really_very_long_name", ["an_equally_long_column"], "unique")
    assert len(long) == 63 and long == index_name(
        "a_table_with_a_really_very_long_name", ["an_equally_long_column"], "unique"
    )
    assert index_name("Schema.Tab-1", ["A"], "index") == "schema_tab_1_a_index"


def test_changes_in_order() -> None:
    table = Table("users", creating=False)
    table.drop_timestamps()
    table.rename_column("a", "b")
    table.drop_primary()
    table.rename_index("x", "y")
    table.primary(["a", "b"], "pk")
    table.unique("email")
    table.index(["a"])
    table.comment("users")
    assert [c.kind for c in table.operations] == [
        "drop_column",
        "rename_column",
        "drop_primary",
        "rename_index",
        "primary",
        "unique",
        "index",
    ]
    assert table.operations[0].columns == ["created_at", "updated_at"]
    assert table.table_comment == "users"


@pytest.mark.parametrize(
    ("action", "message"),
    [
        (lambda t: t.string("x", 0), "length"),
        (lambda t: t.char("x", -1), "length"),
        (lambda t: t.decimal("x", 0, 0), "precision"),
        (lambda t: t.decimal("x", 4, 5), "scale"),
        (lambda t: t.decimal("x", 4, -1), "scale"),
        (lambda t: t.drop_column(), "at least one column"),
        (lambda t: t.unique([]), "At least one column"),
        (lambda t: t.primary([]), "At least one column"),
        (lambda t: t.datetime("x", 7), "between 0 and 6"),
        (lambda t: t.time("x", -1), "between 0 and 6"),
        (lambda t: t.enum("x", []), "at least one value"),
        (lambda t: t.index(Expression("lower(a)")), "needs a name"),
        (lambda t: t.integer("x").starting_value(10), "auto-incrementing keys"),
        (lambda t: t.drop(), "only work in schema.table"),
    ],
)
def test_wrong_definitions_stop_right_away(action: object, message: str) -> None:
    with pytest.raises(MigrationError, match=message):
        action(Table("t", creating=True))  # type: ignore[operator]


def test_expression() -> None:
    assert Expression("now()") == Expression("now()")
    assert Expression("now()") != "now()"
    assert len({Expression("a"), Expression("a")}) == 1
    assert repr(Expression("now()")) == "Expression('now()')"


def test_table_options_only_work_in_create() -> None:
    with pytest.raises(MigrationError, match=r"strict\(\) only works in schema.create"):
        Table("t", creating=False).strict()
    table = Table("t", creating=True)
    table.temporary()
    table.if_not_exists()
    assert table.options == {"temporary", "if_not_exists"}


def test_checks_and_advanced_indexes() -> None:
    table = Table("t", creating=False)
    table.check("a > 0")
    table.check("b > 0", "b_positive")
    table.check("c > 0")
    table.drop_check("b_positive")
    table.unique("email", where="deleted_at IS NULL")
    table.fulltext(["title", "body"], language="english")
    table.spatial_index("location")
    assert [(c.kind, c.name, c.expression) for c in table.operations[:4]] == [
        ("check", "t_check_1", "a > 0"),
        ("check", "b_positive", "b > 0"),
        ("check", "t_check_3", "c > 0"),
        ("drop_check", "b_positive", None),
    ]
    unique, text, spatial = table.operations[4:]
    assert (unique.name, unique.where) == ("t_email_unique", "deleted_at IS NULL")
    assert (text.kind, text.name, text.expression) == ("fulltext", "t_title_body_fulltext", "english")
    assert (spatial.kind, spatial.name, spatial.algorithm) == ("index", "t_location_spatial", "gist")
