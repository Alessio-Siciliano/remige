"""Fixture dei test dei seeder: un progetto su SQLite con la tabella ``users`` pronta."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider
from remige.modules.database import Connection, SeederRunner


@dataclass
class Progetto:
    app: Application
    cartella: Path

    def scrivi(self, file: str, sorgente: str) -> None:
        self.cartella.mkdir(exist_ok=True)
        (self.cartella / file).write_text(textwrap.dedent(sorgente), encoding="utf-8")

    def runner(self) -> SeederRunner:
        return self.app.resolve(SeederRunner)

    def utenti(self) -> list[str]:
        with self.app.scope():
            righe = self.app.resolve(Connection).fetch_all("SELECT name FROM users ORDER BY id")
        return [r["name"] for r in righe]


@pytest.fixture
def progetto(tmp_path: Path) -> Progetto:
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
    return Progetto(app, tmp_path / "seeders")
