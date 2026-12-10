"""Fixture dei test delle migrazioni: ogni test ha il suo progetto e il suo database SQLite."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider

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
        }
    )
    app = Application(providers=[DatabaseProvider], config=config)
    return Progetto(app, tmp_path / "migrations", "migrations")
