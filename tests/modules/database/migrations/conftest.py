"""Fixtures of the migration tests: each test has its own project and its own SQLite database."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider
from remige.modules.database import Database, Migrator

from .helpers import Project


@pytest.fixture
def project(tmp_path: Path) -> Project:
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
    return Project(app, tmp_path / "migrations", "migrations")


@pytest.fixture
def fake_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Project:
    """A project on a database with no dialect and no in-memory copy (not SQLite, not PostgreSQL).

    The ``fake://`` driver opens an in-memory SQLite, but for Remige it's just some database:
    no migrations table to read, so all the migrations are pending.
    """
    monkeypatch.setattr(Database, "drivers", dict(Database.drivers))
    Database.register_driver("fake", lambda url: sqlite3.connect(":memory:", autocommit=False))
    monkeypatch.setattr(Migrator, "ran", lambda self: {})
    config = Config({"DATABASE_URL": "fake://db", "MIGRATIONS_PATH": str(tmp_path / "migrations")})
    app = Application(providers=[DatabaseProvider], config=config)
    return Project(app, tmp_path / "migrations", "migrations")
