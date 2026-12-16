"""Fixtures of the ``db:export`` and ``db:import`` tests: an in-memory SQLite database with data."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from remige.modules.database import Connection, Database, Schema


def create_tables(db: Connection) -> None:
    """Teams and users (with a foreign key, booleans, binaries and a generated column), and migrations."""
    schema = Schema(db, "sqlite")
    with schema.create("teams") as table:
        table.id()
        table.string("name")
    with schema.create("users") as table:
        table.id()
        table.string("name")
        table.boolean("active").nullable()
        table.binary("avatar").nullable()
        table.integer("points")
        table.integer("double").stored_as("points * 2")
        table.foreign_id("team_id").nullable().references("teams")
    with schema.create("migrations") as table:
        table.id()
        table.string("migration")
    with schema.create("empty") as table:
        table.id()


def fill(db: Connection) -> None:
    db.insert("teams", [{"name": "Blue"}, {"name": "O'Hara"}])
    db.insert(
        "users",
        [
            {"name": "Ada", "active": True, "avatar": b"\x01\xff", "points": 3, "team_id": 1},
            {"name": "Bob", "active": False, "points": 5, "team_id": 2},
            {"name": "Eva", "points": 0},
        ],
    )
    db.insert("migrations", {"migration": "2026_01_01_000000_create_users"})
    db.commit()


@pytest.fixture
def db() -> Iterator[Connection]:
    """In-memory SQLite with the tables of :func:`create_tables` and a few rows."""
    conn = Database("sqlite:///:memory:").connect()
    create_tables(conn)
    fill(conn)
    yield conn
    conn.close()


@pytest.fixture
def empty() -> Iterator[Connection]:
    """Another in-memory SQLite, empty: the target of the imports."""
    conn = Database("sqlite:///:memory:").connect()
    yield conn
    conn.close()
