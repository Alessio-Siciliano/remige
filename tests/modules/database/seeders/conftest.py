"""Fixtures of the seeder tests: a project on SQLite with the ``users`` table ready."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider
from remige.modules.database import Connection, SeederRunner


@dataclass
class Project:
    app: Application
    folder: Path

    def write(self, file: str, source: str) -> None:
        self.folder.mkdir(exist_ok=True)
        (self.folder / file).write_text(textwrap.dedent(source), encoding="utf-8")

    def runner(self) -> SeederRunner:
        return self.app.resolve(SeederRunner)

    def users(self) -> list[str]:
        with self.app.scope():
            rows = self.app.resolve(Connection).fetch_all("SELECT name FROM users ORDER BY id")
        return [r["name"] for r in rows]


@pytest.fixture
def project(tmp_path: Path) -> Project:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'test.db'}",
            "SEEDERS_PATH": str(tmp_path / "seeders"),
            "IMPORTS_PATH": str(tmp_path / "import"),
            "EXPORTS_PATH": str(tmp_path / "export"),
        }
    )
    app = Application(providers=[DatabaseProvider], config=config)
    with app.scope():
        db = app.resolve(Connection)
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        db.commit()
    return Project(app, tmp_path / "seeders")
