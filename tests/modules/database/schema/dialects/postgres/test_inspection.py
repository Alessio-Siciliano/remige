"""The structure of a PostgreSQL table, without a server: the catalog answers with fake rows."""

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
    PostgresDialect,
    TableInfo,
)
from remige.modules.database.schema.dialects.postgres.inspection import (
    _closes_at_end,
    _unwrap,
    abstract_type,
    check_expression,
    inspect_table,
    without_casts,
)

from ...conftest import FakePostgres


class Catalog(FakePostgres):
    """A fake PostgreSQL that answers ``fetch_all`` with the rows of ``listings``: the piece of
    query (``pg_attribute``, ``pg_constraint``, ``pg_index``) → the rows."""

    def __init__(self, listings: dict[str, list[dict[str, Any]]], comment: str | None = None) -> None:
        super().__init__({"to_regclass(%s) IS NOT NULL": True, "obj_description": comment})
        self.listings = listings
        self.reads: list[tuple[str, Any]] = []

    def fetch_value(self, sql: str, params: Any = ()) -> Any:
        self.reads.append((sql, params))
        return super().fetch_value(sql, params)

    def fetch_all(self, sql: str, params: Any = (), *, into: Any = None) -> Any:
        self.reads.append((sql, params))
        # pg_index before pg_attribute: the index query mentions pg_attribute too
        for piece in ("pg_index", "pg_constraint", "pg_attribute"):
            if f"FROM {piece}" in sql:
                return self.listings.get(piece, [])
        raise AssertionError(f"unexpected query: {sql}")  # pragma: no cover


def column(name: str, sql_type: str, **values: Any) -> dict[str, Any]:
    row = {
        "name": name,
        "sql_type": sql_type,
        "nullable": False,
        "default_sql": None,
        "identity": "",
        "generated": "",
        "collation": None,
        "comment": None,
    }
    return {**row, **values}


def constraint(name: str, kind: str, columns: list[str], **values: Any) -> dict[str, Any]:
    row = {
        "name": name,
        "kind": kind,
        "definition": None,
        "columns": columns,
        "on_table": None,
        "on_columns": [],
        "on_delete": " ",
        "on_update": " ",
    }
    return {**row, **values}


def index(name: str, definitions: list[str], names: list[str | None], **values: Any) -> dict[str, Any]:
    row = {"name": name, "is_unique": False, "algorithm": "btree", "where_sql": None}
    return {**row, "definitions": definitions, "names": names, **values}


@pytest.fixture
def catalog() -> Catalog:
    return Catalog(
        {
            "pg_attribute": [
                column("id", "bigint", identity="d"),
                column("code", "integer", default_sql="nextval('articles_code_seq'::regclass)"),
                column(
                    "title",
                    "character varying(120)",
                    default_sql="'draft'::character varying",
                    collation="C",
                    comment="the title",
                ),
                column("note", "text", nullable=True),
                column("double", "integer", generated="s", default_sql="(code * 2)"),
                column("triple", "integer", generated="v", default_sql="((code * 3))"),
                column("team_id", "bigint"),
            ],
            "pg_constraint": [
                constraint("articles_pkey", "p", ["id"]),
                constraint("articles_title_note_unique", "u", ["title", "note"]),
                constraint(
                    "articles_team_id_foreign",
                    "f",
                    ["team_id"],
                    on_table="teams",
                    on_columns=["id"],
                    on_delete="c",
                    on_update="a",
                ),
                constraint("double_positive", "c", [], definition="CHECK ((double >= 0)) NOT VALID"),
            ],
            "pg_index": [
                index("articles_note_index", ['"note"'], ["note"], where_sql="(note IS NOT NULL)"),
                index(
                    "articles_search",
                    ["lower((title)::text)", "team_id", "(code + 1)"],
                    [None, "team_id", None],
                    algorithm="gin",
                    is_unique=True,
                ),
                index("articles_code_index", ['"Code"'], ["code"], algorithm="hash"),
            ],
        },
        comment="the articles",
    )


def test_the_missing_table() -> None:
    reader = Catalog({})
    reader.answers["to_regclass(%s) IS NOT NULL"] = False
    with pytest.raises(MigrationError, match="The table 'missing' doesn't exist."):
        inspect_table(reader, "missing")


def test_the_name_is_passed_in_quotes(catalog: Catalog) -> None:
    inspect_table(catalog, 'My "own" name')
    assert {params for _, params in catalog.reads} == {('"My ""own"" name"',)}


def test_columns(catalog: Catalog) -> None:
    info = inspect_table(catalog, "articles")
    assert info.name == "articles" and info.comment == "the articles"
    assert info.columns == [
        ColumnInfo("id", "bigint", nullable=False, auto_increment=True),
        # serial: the nextval(...) default is the counter, not a default
        ColumnInfo("code", "integer", nullable=False),
        ColumnInfo(
            "title",
            "character varying(120)",
            nullable=False,
            default="'draft'::character varying",
            collation="C",
            comment="the title",
        ),
        ColumnInfo("note", "text", nullable=True),
        ColumnInfo("double", "integer", nullable=False, generated=("code * 2", True)),
        ColumnInfo("triple", "integer", nullable=False, generated=("code * 3", False)),
        ColumnInfo("team_id", "bigint", nullable=False),
    ]


def test_constraints(catalog: Catalog) -> None:
    info = inspect_table(catalog, "articles")
    assert (info.primary, info.primary_name) == (["id"], "articles_pkey")
    assert info.foreign_keys == [
        ForeignKeyInfo("articles_team_id_foreign", ["team_id"], "teams", ["id"], on_delete="cascade"),
    ]
    assert info.checks == [CheckInfo("double_positive", "double >= 0")]


def test_indexes(catalog: Catalog) -> None:
    assert inspect_table(catalog, "articles").indexes == [
        IndexInfo("articles_title_note_unique", ["title", "note"], unique=True),
        IndexInfo("articles_note_index", ["note"], where="(note IS NOT NULL)"),
        IndexInfo(
            "articles_search",
            [Expression("lower((title)::text)"), "team_id", Expression("(code + 1)")],
            unique=True,
            algorithm="gin",
        ),
        # "Code" in quotes isn't the code column: it's an expression
        IndexInfo("articles_code_index", [Expression('"Code"')], algorithm="hash"),
    ]


def test_auto_increment_only_applies_to_a_single_column_primary_key() -> None:
    reader = Catalog(
        {
            "pg_attribute": [
                column("a", "integer", identity="a"),
                column("b", "bigint", default_sql="nextval('t_b_seq'::regclass)"),
                column("c", "integer", default_sql="nextval('t_c_seq'::regclass)"),
            ],
            "pg_constraint": [constraint("t_key", "p", ["a", "b"])],
        }
    )
    info = inspect_table(reader, "t")
    assert [(c.name, c.auto_increment, c.default) for c in info.columns] == [
        ("a", False, None),
        ("b", False, None),
        ("c", False, None),
    ]
    assert info.comment is None and info.indexes == [] and info.foreign_keys == []


def test_foreign_key_actions() -> None:
    rows = [
        constraint(f"k{n}", "f", ["x"], on_table="t", on_columns=["id"], on_delete=action, on_update=action)
        for n, action in enumerate("arcnd")
    ]
    info = inspect_table(Catalog({"pg_constraint": rows}), "t")
    assert [(k.on_delete, k.on_update) for k in info.foreign_keys] == [
        (None, None),
        ("restrict", "restrict"),
        ("cascade", "cascade"),
        ("set null", "set null"),
        ("set default", "set default"),
    ]


@pytest.mark.parametrize(
    ("definition", "expected"),
    [
        ("CHECK ((votes >= 0))", "votes >= 0"),
        ("CHECK ((votes >= 0)) NOT VALID", "votes >= 0"),
        ("check (((a > 0) AND (b > 0)))", "(a > 0) AND (b > 0)"),
        ("  CHECK ((status = ')'))  ", "status = ')'"),
        ("((a > 0))", "a > 0"),
        ("(a > 0) OR (b > 0)", "(a > 0) OR (b > 0)"),
    ],
)
def test_check_expression(definition: str, expected: str) -> None:
    assert check_expression(definition) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("((a > 0))", "a > 0"),
        ("( (a) )", "a"),
        ("(a) + (b)", "(a) + (b)"),
        ("((a)", "((a)"),
        ("(a = '(')", "a = '('"),
        ("a", "a"),
        ("", ""),
    ],
)
def test_unwrap(text: str, expected: str) -> None:
    assert _unwrap(text) == expected


def test_closes_at_end() -> None:
    assert _closes_at_end("(a)")
    assert _closes_at_end("(f(a), ')')")
    assert not _closes_at_end("(a) (b)")
    assert not _closes_at_end("((a)")


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("lower((title)::text)", "lower((title))"),
        ("'a'::character varying", "'a'"),
        ("(x)::character varying(80)", "(x)"),
        ("x::numeric(10, 2) + y::numeric(10,2)", "x + y"),
        ("(ARRAY['a'::text, 'b'::text])::text[]", "(ARRAY['a', 'b'])"),
        ("created::timestamp(3) with time zone", "created"),
        ("created::timestamp without time zone", "created"),
        ("hour::time with time zone", "hour"),
        ("weight::double precision", "weight"),
        ("bit::bit varying(4)", "bit"),
        ('x::"My Type"', "x"),
        ("'a::text' || b::text", "'a::text' || b"),
        ("'it''s::int'::text", "'it''s::int'"),
        ("a + b", "a + b"),
    ],
)
def test_without_casts(sql: str, expected: str) -> None:
    assert without_casts(sql) == expected


@pytest.mark.parametrize(
    ("sql_type", "auto", "expected"),
    [
        ("bigint", True, ("big_increments", {})),
        ("integer", True, ("increments", {})),
        ("integer", False, ("integer", {})),
        ("bigint", False, ("big_integer", {})),
        ("smallint", False, ("small_integer", {})),
        ("boolean", False, ("boolean", {})),
        ("text", False, ("text", {})),
        ("character varying", False, ("text", {})),
        ("double precision", False, ("float", {})),
        ("real", False, ("float", {})),
        ("date", False, ("date", {})),
        ("json", False, ("json", {})),
        ("jsonb", False, ("json", {})),
        ("uuid", False, ("uuid", {})),
        ("bytea", False, ("binary", {})),
        ("inet", False, ("ip_address", {})),
        ("macaddr", False, ("mac_address", {})),
        ("character varying(80)", False, ("string", {"length": 80})),
        ("character(2)", False, ("char", {"length": 2})),
        ("numeric(10,2)", False, ("decimal", {"precision": 10, "scale": 2})),
        ("numeric", False, ("custom", {"sql_type": "numeric"})),
        ("timestamp without time zone", False, ("datetime", {"precision": None})),
        ("timestamp(3) without time zone", False, ("datetime", {"precision": 3})),
        ("timestamp with time zone", False, ("datetime_tz", {"precision": None})),
        ("timestamp(6) with time zone", False, ("datetime_tz", {"precision": 6})),
        ("time without time zone", False, ("time", {"precision": None})),
        ("time(2) without time zone", False, ("time", {"precision": 2})),
        ("time with time zone", False, ("custom", {"sql_type": "time with time zone"})),
        ("money", False, ("custom", {"sql_type": "money"})),
        ("integer[]", False, ("custom", {"sql_type": "integer[]"})),
    ],
)
def test_abstract_type(sql_type: str, auto: bool, expected: tuple[str, dict[str, Any]]) -> None:
    assert abstract_type(ColumnInfo("c", sql_type, auto_increment=auto)) == expected


def test_after_data_sql_realigns_the_counters(pg: FakePostgres) -> None:
    dialect = PostgresDialect(pg, pg)
    info = TableInfo(
        'the "statuses"',
        [
            ColumnInfo("id", "bigint", auto_increment=True),
            ColumnInfo("name", "text"),
            ColumnInfo("the'other", "integer", auto_increment=True),
        ],
    )
    assert dialect.after_data_sql(info) == [
        'SELECT setval(pg_get_serial_sequence(\'"the ""statuses"""\', \'id\'), '
        'coalesce(max("id"), 0) + 1, false) FROM "the ""statuses"""',
        "SELECT setval(pg_get_serial_sequence('\"the \"\"statuses\"\"\"', 'the''other'), "
        'coalesce(max("the\'other"), 0) + 1, false) FROM "the ""statuses"""',
    ]
    assert dialect.after_data_sql(TableInfo("t", [ColumnInfo("x", "text")])) == []


def test_the_dialect_delegates_to_the_catalog_reader(catalog: Catalog) -> None:
    dialect = PostgresDialect(catalog, catalog)
    info = dialect.inspect("articles")
    assert info == inspect_table(catalog, "articles")
    assert dialect.abstract_type(info.column("title")) == ("string", {"length": 120})
    assert dialect.portable_expression("lower((title)::text)") == "lower((title))"
    # only id: code has a counter, but it isn't the primary key
    assert dialect.after_data_sql(info) == dialect.sync_auto_increment_sql("articles", "id")


def test_sync_auto_increment_runs_setval(pg: FakePostgres) -> None:
    Schema(pg, "postgresql").sync_auto_increment("articles", "statuses")
    Schema(pg, "postgres").sync_auto_increment("lines", column="number")
    assert pg.sql == [
        "SELECT setval(pg_get_serial_sequence('\"articles\"', 'id'), "
        'coalesce(max("id"), 0) + 1, false) FROM "articles"',
        "SELECT setval(pg_get_serial_sequence('\"statuses\"', 'id'), "
        'coalesce(max("id"), 0) + 1, false) FROM "statuses"',
        "SELECT setval(pg_get_serial_sequence('\"lines\"', 'number'), "
        'coalesce(max("number"), 0) + 1, false) FROM "lines"',
    ]
