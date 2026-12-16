"""The base :class:`Dialect`: the reads the dialects must complete and the SQL literals."""

from __future__ import annotations

import enum
import ipaddress
import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

import pytest

from remige import MigrationError
from remige.modules.database import Expression
from remige.modules.database.schema import ColumnInfo, Dialect, PostgresDialect, SQLiteDialect, TableInfo

from ..conftest import FakePostgres, Recorder


class Color(enum.Enum):
    RED = "red"


@pytest.fixture
def base(db: Recorder) -> Dialect:
    return Dialect(db, db)


def test_inspect_must_be_completed(base: Dialect) -> None:
    with pytest.raises(NotImplementedError):
        base.inspect("t")


def test_the_default_reads(base: Dialect) -> None:
    assert base.abstract_type(ColumnInfo("c", "GEOMETRY(Point)")) == (
        "custom",
        {"sql_type": "GEOMETRY(Point)"},
    )
    assert base.portable_expression("lower((a)::text)") == "lower((a)::text)"
    info = TableInfo("t", [ColumnInfo("id", "INTEGER", auto_increment=True)], primary=["id"])
    assert base.after_data_sql(info) == []
    assert base.sync_auto_increment_sql("t", "id") == []


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Expression("now()"), "now()"),
        (Color.RED, "'red'"),
        (None, "NULL"),
        (True, "TRUE"),
        (False, "FALSE"),
        (3, "3"),
        (1.5, "1.5"),
        (Decimal("2.50"), "2.50"),
        ("it's", "'it''s'"),
        (datetime(2026, 1, 2, 3, 4, 5), "'2026-01-02 03:04:05'"),
        (date(2026, 1, 2), "'2026-01-02'"),
        (time(9, 30), "'09:30:00'"),
        ({"a": [1]}, "'{\"a\": [1]}'"),
        ([1, "x"], "'[1, \"x\"]'"),
        (b"\x00\xff", "X'00ff'"),
        (bytearray(b"\x01"), "X'01'"),
        (memoryview(b"\xab"), "X'ab'"),
        (uuid.UUID("12345678-1234-5678-1234-567812345678"), "'12345678-1234-5678-1234-567812345678'"),
        (ipaddress.ip_address("10.0.0.1"), "'10.0.0.1'"),
        (ipaddress.ip_address("::1"), "'::1'"),
        (ipaddress.ip_interface("10.0.0.1/8"), "'10.0.0.1/8'"),
        (ipaddress.ip_network("10.0.0.0/8"), "'10.0.0.0/8'"),
        (ipaddress.ip_network("2001:db8::/32"), "'2001:db8::/32'"),
    ],
)
def test_literal(base: Dialect, value: Any, expected: str) -> None:
    assert base.literal(value) == expected


def test_literal_of_bytes_on_postgres(pg: FakePostgres) -> None:
    assert PostgresDialect(pg, pg).literal(bytearray(b"\x01\x02")) == PostgresDialect(pg, pg).binary(
        b"\x01\x02"
    )


@pytest.mark.parametrize(
    "value", [float("nan"), float("inf"), -float("inf"), Decimal("NaN"), Decimal("Infinity")]
)
def test_literal_rejects_non_finite_values(base: Dialect, value: Any) -> None:
    with pytest.raises(MigrationError, match="Invalid value in SQL"):
        base.literal(value)


@pytest.mark.parametrize("value", [object(), {1, 2}, (1, 2)])
def test_literal_rejects_what_it_does_not_know(base: Dialect, value: Any) -> None:
    with pytest.raises(MigrationError, match=r"Don't know how to write .* in SQL: use Expression"):
        base.literal(value)


def test_literal_on_sqlite_uses_its_booleans(db: Recorder) -> None:
    assert SQLiteDialect(db, db).literal(True) == "1"
