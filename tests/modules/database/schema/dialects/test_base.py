"""Il :class:`Dialect` di base: la lettura da completare nei dialetti e i letterali SQL."""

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

from ..conftest import FintoPostgres, Registro


class Colore(enum.Enum):
    ROSSO = "rosso"


@pytest.fixture
def base(db: Registro) -> Dialect:
    return Dialect(db, db)


def test_inspect_va_completato(base: Dialect) -> None:
    with pytest.raises(NotImplementedError):
        base.inspect("t")


def test_le_letture_di_default(base: Dialect) -> None:
    assert base.abstract_type(ColumnInfo("c", "GEOMETRY(Point)")) == (
        "custom",
        {"sql_type": "GEOMETRY(Point)"},
    )
    assert base.portable_expression("lower((a)::text)") == "lower((a)::text)"
    info = TableInfo("t", [ColumnInfo("id", "INTEGER", auto_increment=True)], primary=["id"])
    assert base.after_data_sql(info) == []
    assert base.sync_auto_increment_sql("t", "id") == []


@pytest.mark.parametrize(
    ("valore", "atteso"),
    [
        (Expression("now()"), "now()"),
        (Colore.ROSSO, "'rosso'"),
        (None, "NULL"),
        (True, "TRUE"),
        (False, "FALSE"),
        (3, "3"),
        (1.5, "1.5"),
        (Decimal("2.50"), "2.50"),
        ("l'altro", "'l''altro'"),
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
def test_literal(base: Dialect, valore: Any, atteso: str) -> None:
    assert base.literal(valore) == atteso


def test_literal_dei_byte_su_postgres(pg: FintoPostgres) -> None:
    assert PostgresDialect(pg, pg).literal(bytearray(b"\x01\x02")) == PostgresDialect(pg, pg).binary(
        b"\x01\x02"
    )


@pytest.mark.parametrize(
    "valore", [float("nan"), float("inf"), -float("inf"), Decimal("NaN"), Decimal("Infinity")]
)
def test_literal_rifiuta_i_valori_non_finiti(base: Dialect, valore: Any) -> None:
    with pytest.raises(MigrationError, match="Valore non valido in SQL"):
        base.literal(valore)


@pytest.mark.parametrize("valore", [object(), {1, 2}, (1, 2)])
def test_literal_rifiuta_quello_che_non_conosce(base: Dialect, valore: Any) -> None:
    with pytest.raises(MigrationError, match=r"Non so scrivere .* in SQL: usa Expression"):
        base.literal(valore)


def test_literal_su_sqlite_usa_i_suoi_booleani(db: Registro) -> None:
    assert SQLiteDialect(db, db).literal(True) == "1"
