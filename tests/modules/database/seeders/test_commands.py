"""I comandi ``remige db:seed`` e ``remige make:seeder``."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

import pytest

from remige import Application, Config, DatabaseProvider
from remige.modules.database import SeederCommand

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
