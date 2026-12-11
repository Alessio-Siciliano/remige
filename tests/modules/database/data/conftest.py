"""Fixture dei test di ``db:export`` e ``db:import``: un database SQLite in memoria con dati."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from remige.modules.database import Connection, Database, Schema


def crea_tabelle(db: Connection) -> None:
    """Squadre e utenti (con chiave esterna, booleani, binari e una colonna calcolata), più le migrazioni."""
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


def riempi(db: Connection) -> None:
    db.insert("teams", [{"name": "Blu"}, {"name": "L'Arancio"}])
    db.insert(
        "users",
        [
            {"name": "Ada", "active": True, "avatar": b"\x01\xff", "points": 3, "team_id": 1},
            {"name": "Bob", "active": False, "points": 5, "team_id": 2},
            {"name": "Eva", "points": 0},
        ],
    )
    db.insert("migrations", {"migration": "2026_01_01_000000_crea_utenti"})
    db.commit()


@pytest.fixture
def db() -> Iterator[Connection]:
    """SQLite in memoria con le tabelle di :func:`crea_tabelle` e qualche riga."""
    conn = Database("sqlite:///:memory:").connect()
    crea_tabelle(conn)
    riempi(conn)
    yield conn
    conn.close()


@pytest.fixture
def vuoto() -> Iterator[Connection]:
    """Un altro SQLite in memoria, vuoto: la destinazione degli import."""
    conn = Database("sqlite:///:memory:").connect()
    yield conn
    conn.close()
