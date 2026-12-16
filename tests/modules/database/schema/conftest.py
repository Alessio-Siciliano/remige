"""Fixtures for the schema builder tests: an in-memory SQLite and a fake PostgreSQL."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from typing import Any

import pytest

from remige.modules.database import Connection, Schema


class Recorder(Connection):
    """An SQLite connection that remembers the queries it ran (to see *how* a change was made)."""

    def __init__(self, raw: sqlite3.Connection) -> None:
        super().__init__(raw)
        self.sql: list[str] = []

    def execute(self, sql: str, params: Any = ()) -> Any:
        self.sql.append(sql)
        return super().execute(sql, params)


@pytest.fixture
def db() -> Iterator[Recorder]:
    connection = Recorder(sqlite3.connect(":memory:", autocommit=False))
    yield connection
    connection.raw.close()


@pytest.fixture
def schema(db: Recorder) -> Schema:
    return Schema(db, "sqlite")


def definition(db: Connection, name: str) -> str:
    """The SQL SQLite keeps for a table, an index or a trigger."""
    return str(db.fetch_value("SELECT sql FROM sqlite_master WHERE name = ?", (name,)))


class FakePostgres(Connection):
    """A fake PostgreSQL: it records the SQL and answers reads with ``answers``.

    ``answers`` maps a piece of a query to the value ``fetch_value`` returns.
    """

    def __init__(
        self, answers: dict[str, Any] | None = None, rows: list[dict[str, Any]] | None = None
    ) -> None:
        super().__init__(raw=None)  # type: ignore[arg-type]  # no real database
        self.sql: list[str] = []
        self.answers = answers or {}
        self.rows = rows or []

    def execute(self, sql: str, params: Any = ()) -> Any:
        self.sql.append(sql)

    def fetch_value(self, sql: str, params: Any = ()) -> Any:
        return next((value for piece, value in self.answers.items() if piece in sql), 0)

    def fetch_all(self, sql: str, params: Any = (), *, into: Any = None) -> Any:
        return self.rows


@pytest.fixture
def pg() -> FakePostgres:
    return FakePostgres()
