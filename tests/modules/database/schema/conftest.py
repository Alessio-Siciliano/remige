"""Fixture dei test dello schema builder: un SQLite in memoria e un finto PostgreSQL."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from typing import Any

import pytest

from remige.modules.database import Connection, Schema


class Registro(Connection):
    """Una connessione SQLite che ricorda le query eseguite (per vedere *come* è stata fatta una modifica)."""

    def __init__(self, raw: sqlite3.Connection) -> None:
        super().__init__(raw)
        self.sql: list[str] = []

    def execute(self, sql: str, params: Any = ()) -> Any:
        self.sql.append(sql)
        return super().execute(sql, params)


@pytest.fixture
def db() -> Iterator[Registro]:
    connessione = Registro(sqlite3.connect(":memory:", autocommit=False))
    yield connessione
    connessione.raw.close()


@pytest.fixture
def schema(db: Registro) -> Schema:
    return Schema(db, "sqlite")


def definizione(db: Connection, nome: str) -> str:
    """L'SQL con cui SQLite conserva una tabella, un indice o un trigger."""
    return str(db.fetch_value("SELECT sql FROM sqlite_master WHERE name = ?", (nome,)))


class FintoPostgres(Connection):
    """Un PostgreSQL finto: registra l'SQL e risponde alle letture con ``risposte``.

    ``risposte`` associa un pezzo di query al valore restituito da ``fetch_value``.
    """

    def __init__(
        self, risposte: dict[str, Any] | None = None, righe: list[dict[str, Any]] | None = None
    ) -> None:
        super().__init__(raw=None)  # type: ignore[arg-type]  # nessun database vero
        self.sql: list[str] = []
        self.risposte = risposte or {}
        self.righe = righe or []

    def execute(self, sql: str, params: Any = ()) -> Any:
        self.sql.append(sql)

    def fetch_value(self, sql: str, params: Any = ()) -> Any:
        return next((valore for pezzo, valore in self.risposte.items() if pezzo in sql), 0)

    def fetch_all(self, sql: str, params: Any = (), *, into: Any = None) -> Any:
        return self.righe


@pytest.fixture
def pg() -> FintoPostgres:
    return FintoPostgres()
