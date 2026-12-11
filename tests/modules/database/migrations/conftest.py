"""Fixture dei test delle migrazioni: ogni test ha il suo progetto e il suo database SQLite."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider
from remige.modules.database import Database, Migrator

from .helpers import Progetto


@pytest.fixture
def progetto(tmp_path: Path) -> Progetto:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'test.db'}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "MIGRATIONS_TABLE": "migrations",
            "SCHEMA_PATH": str(tmp_path / "schema"),
            "SEEDERS_PATH": str(tmp_path / "seeders"),
            "IMPORTS_PATH": str(tmp_path / "import"),
            "EXPORTS_PATH": str(tmp_path / "export"),
        }
    )
    app = Application(providers=[DatabaseProvider], config=config)
    return Progetto(app, tmp_path / "migrations", "migrations")


@pytest.fixture
def progetto_finto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Progetto:
    """Un progetto su un database senza dialetto né copia in memoria (non SQLite, non PostgreSQL).

    Il driver ``finto://`` apre un SQLite in memoria, ma per Remige è un database qualsiasi:
    nessuna tabella delle migrazioni da leggere, quindi tutte risultano da eseguire.
    """
    monkeypatch.setattr(Database, "drivers", dict(Database.drivers))
    Database.register_driver("finto", lambda url: sqlite3.connect(":memory:", autocommit=False))
    monkeypatch.setattr(Migrator, "ran", lambda self: {})
    config = Config({"DATABASE_URL": "finto://db", "MIGRATIONS_PATH": str(tmp_path / "migrations")})
    app = Application(providers=[DatabaseProvider], config=config)
    return Progetto(app, tmp_path / "migrations", "migrations")
