"""I comandi ``remige db:seed`` e ``remige make:seeder``."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

import pytest

from remige import Application, Config, DatabaseProvider
from remige.modules.database import Connection, SeederCommand

from .conftest import Progetto
from .test_runner import UTENTI


def esegui(progetto: Progetto, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    codice = progetto.app.console.run(list(argv))
    return codice, capsys.readouterr().out


def test_make_seeder_e_db_seed(progetto: Progetto, capsys: pytest.CaptureFixture[str]) -> None:
    assert esegui(progetto, capsys, "make:seeder", "DatabaseSeeder")[1].startswith("Creato: ")
    assert esegui(progetto, capsys, "db:seed") == (0, "Seeder eseguito: DatabaseSeeder\n")
    progetto.scrivi("utenti_seeder.py", UTENTI)
    assert esegui(progetto, capsys, "db:seed", "--class", "UtentiSeeder") == (
        0,
        "Seeder eseguito: UtentiSeeder\n",
    )
    assert progetto.utenti() == ["Ada"]


def test_opzione_path(progetto: Progetto, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    altra = tmp_path / "altri_seeder"
    assert (
        "altri_seeder" in esegui(progetto, capsys, "make:seeder", "DatabaseSeeder", "--path", str(altra))[1]
    )
    assert esegui(progetto, capsys, "db:seed", "--path", str(altra))[0] == 0


def test_in_produzione_serve_conferma_o_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    cartella = tmp_path / "seeders"
    cartella.mkdir()
    (cartella / "vuoto.py").write_text(
        "from remige.modules.database import Seeder\n\n"
        "class VuotoSeeder(Seeder):\n    def run(self) -> None: ...\n"
    )
    config = Config(
        {"DATABASE_URL": "sqlite:///:memory:", "SEEDERS_PATH": str(cartella), "APP_ENV": "production"}
    )
    app = Application(providers=[DatabaseProvider], config=config)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)  # un deploy automatico: niente terminale
    assert app.console.run(["db:seed", "--class", "VuotoSeeder"]) == 1
    assert "--force" in capsys.readouterr().out
    assert app.console.run(["db:seed", "--class", "VuotoSeeder", "--force"]) == 0


def test_la_base_dei_comandi_va_estesa() -> None:
    with pytest.raises(NotImplementedError):
        SeederCommand.run(cast(SeederCommand, object()), argparse.Namespace())


def test_make_seeder_from_table(progetto: Progetto, capsys: pytest.CaptureFixture[str]) -> None:
    with progetto.app.scope():
        db = progetto.app.resolve(Connection)
        db.execute("CREATE TABLE ruoli (codice TEXT PRIMARY KEY)")
        db.execute("INSERT INTO users (id, name) VALUES (1, 'Ada')")
        db.execute("INSERT INTO ruoli (codice) VALUES ('admin')")
        db.commit()
    argv = ["make:seeder", "BaseSeeder", "--from-table", "users", "--from-table", "ruoli"]
    codice, uscita = esegui(progetto, capsys, *argv)
    file = progetto.cartella / "base_seeder.py"
    assert (codice, uscita) == (0, f"Creato: {file}\n")
    contenuto = file.read_text()
    assert '{"codice": "admin"}' in contenuto
    assert '{"id": 1, "name": "Ada"}' in contenuto
    assert contenuto.index('"ruoli"') < contenuto.index('"users"')

    with progetto.app.scope():
        db = progetto.app.resolve(Connection)
        db.execute("DELETE FROM users")
        db.execute("DELETE FROM ruoli")
        db.commit()
    assert esegui(progetto, capsys, "db:seed", "--class", "BaseSeeder") == (
        0,
        "Seeder eseguito: BaseSeeder\n",
    )
    assert progetto.utenti() == ["Ada"]
