"""I comandi ``remige migrate``, ``migrate:rollback``, ...: uscita, ``--path`` e conferma in produzione."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from remige import Application, Config, DatabaseProvider
from remige.modules.database import Connection, MigrationCommand

from .helpers import CREA_ORDINI, CREA_UTENTI, UTENTI, Progetto, migrazione


def test_comandi(progetto: Progetto, capsys: pytest.CaptureFixture[str]) -> None:
    assert progetto.esegui(capsys, "migrate") == (0, "Nessuna migrazione da eseguire.\n")
    assert "Nessuna migrazione in" in progetto.esegui(capsys, "migrate:status")[1]

    codice, uscita = progetto.esegui(capsys, "make:migration", "crea_ordini")
    assert codice == 0
    assert "crea_ordini.py" in uscita
    next(progetto.cartella.glob("*_crea_ordini.py")).write_text(CREA_ORDINI, encoding="utf-8")

    assert "Eseguita:" in progetto.esegui(capsys, "migrate", "--step")[1]
    assert "batch 1" in progetto.esegui(capsys, "migrate:status")[1]
    assert "Annullata:" in progetto.esegui(capsys, "migrate:rollback", "--step", "1")[1]
    assert "in sospeso" in progetto.esegui(capsys, "migrate:status")[1]
    assert progetto.esegui(capsys, "migrate:rollback")[1] == "Nessuna migrazione da annullare.\n"
    progetto.esegui(capsys, "migrate")
    uscita = progetto.esegui(capsys, "migrate:refresh")[1]
    assert "Annullata:" in uscita and "Eseguita:" in uscita
    assert "Tabelle eliminate:" in progetto.esegui(capsys, "migrate:fresh")[1]
    assert "Annullata:" in progetto.esegui(capsys, "migrate:reset")[1]
    assert progetto.esegui(capsys, "migrate:reset")[1] == "Nessuna migrazione da annullare.\n"
    assert progetto.tabelle() == []


def test_opzione_path(progetto: Progetto, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    altra = tmp_path / "altra"
    altra.mkdir()
    (altra / f"{UTENTI}.py").write_text(CREA_UTENTI, encoding="utf-8")
    assert "Eseguita:" in progetto.esegui(capsys, "migrate", "--path", str(altra))[1]
    assert "Creata:" in progetto.esegui(capsys, "make:migration", "crea_ordini", "--path", str(altra))[1]
    assert len(list(altra.glob("*.py"))) == 2


def test_in_produzione_serve_conferma_o_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'x.db'}",
            "MIGRATIONS_PATH": str(tmp_path),
            "APP_ENV": "production",
        }
    )
    app = Application(providers=[DatabaseProvider], config=config)

    monkeypatch.setattr("sys.stdin.isatty", lambda: False)  # senza terminale: rifiuta
    assert app.console.run(["migrate"]) == 1
    assert "--force" in capsys.readouterr().out

    monkeypatch.setattr("sys.stdin.isatty", lambda: True)  # con un terminale: chiede
    monkeypatch.setattr("builtins.input", _risponde("n"))
    assert app.console.run(["migrate"]) == 1
    monkeypatch.setattr("builtins.input", _risponde("s"))
    assert app.console.run(["migrate"]) == 0

    assert app.console.run(["migrate:reset", "--force"]) == 0
    assert app.console.run(["migrate:status"]) == 0  # non modifica nulla: niente conferma


def _risponde(risposta: str) -> Callable[[str], str]:
    """Un finto ``input()`` che risponde sempre ``risposta``."""

    def finto_input(domanda: str) -> str:
        return risposta

    return finto_input


def test_la_base_dei_comandi_va_estesa() -> None:
    with pytest.raises(NotImplementedError):
        MigrationCommand.run(cast(MigrationCommand, object()), argparse.Namespace())


# -- --pretend, --seed, schema:dump --------------------------------------------------------

DATABASE_SEEDER = """\
from remige.modules.database import Connection, Seeder


class DatabaseSeeder(Seeder):
    def __init__(self, db: Connection) -> None:
        self.db = db

    def run(self) -> None:
        self.db.execute("INSERT INTO users (name) VALUES ('Ada')")
"""


def scrivi_seeder(progetto: Progetto) -> None:
    cartella = progetto.cartella.parent / "seeders"
    cartella.mkdir()
    (cartella / "database_seeder.py").write_text(DATABASE_SEEDER, encoding="utf-8")


def utenti(progetto: Progetto) -> int:
    with progetto.app.scope():
        return int(progetto.app.resolve(Connection).fetch_value("SELECT count(*) FROM users"))


def test_pretend(progetto: Progetto, capsys: pytest.CaptureFixture[str]) -> None:
    assert progetto.esegui(capsys, "migrate", "--pretend") == (0, "Nessuna migrazione da eseguire.\n")
    progetto.scrivi(UTENTI, CREA_UTENTI)
    assert progetto.esegui(capsys, "migrate", "--pretend") == (
        0,
        f"{UTENTI}\n  CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)\n",
    )
    assert progetto.tabelle() == []
    progetto.esegui(capsys, "migrate")
    assert progetto.esegui(capsys, "migrate:rollback", "--pretend")[1] == f"{UTENTI}\n  DROP TABLE users\n"
    assert progetto.tabelle() == ["users"]
    progetto.scrivi("2026_01_09_000000_vuota", migrazione("Vuota", "pass"))
    assert "-- nessuna query" in progetto.esegui(capsys, "migrate", "--pretend")[1]


def test_pretend_in_produzione_non_chiede_conferma(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'x.db'}",
            "MIGRATIONS_PATH": str(tmp_path),
            "APP_ENV": "production",
        }
    )
    app = Application(providers=[DatabaseProvider], config=config)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert app.console.run(["migrate", "--pretend"]) == 0
    assert app.console.run(["migrate:rollback", "--pretend"]) == 0


def test_seed_dopo_le_migrazioni(progetto: Progetto, capsys: pytest.CaptureFixture[str]) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    scrivi_seeder(progetto)
    uscita = progetto.esegui(capsys, "migrate", "--seed")[1]
    assert "Seeder eseguito: DatabaseSeeder" in uscita
    assert utenti(progetto) == 1
    progetto.esegui(capsys, "migrate:refresh", "--seed")
    assert utenti(progetto) == 1  # tabella ricreata e riempita di nuovo
    progetto.esegui(capsys, "migrate:fresh", "--seed")
    assert utenti(progetto) == 1
    progetto.esegui(capsys, "migrate:fresh")
    assert utenti(progetto) == 0


def test_schema_dump(progetto: Progetto, capsys: pytest.CaptureFixture[str]) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    progetto.esegui(capsys, "migrate")
    uscita = progetto.esegui(capsys, "schema:dump")[1]
    assert uscita.startswith("Schema salvato: ") and "Cancellata" not in uscita
    assert progetto.esegui(capsys, "schema:dump", "--prune")[1].endswith(f"Cancellata: {UTENTI}\n")
    assert "Nessuna migrazione cancellata." in progetto.esegui(capsys, "schema:dump", "--prune")[1]
    assert "Schema caricato:" in progetto.esegui(capsys, "migrate:fresh")[1]
    with progetto.app.scope():  # un database vuoto: `migrate` carica lo schema
        db = progetto.app.resolve(Connection)
        db.execute("DROP TABLE users")
        db.execute("DROP TABLE migrations")
        db.commit()
    assert "Schema caricato:" in progetto.esegui(capsys, "migrate")[1]


def test_pretend_output(progetto: Progetto, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    file = tmp_path / "export" / "install.sql"  # un percorso relativo va in EXPORTS_PATH
    assert progetto.esegui(capsys, "migrate", "--pretend", "--output", "install.sql") == (
        0,
        f"SQL scritto: {file}\n",
    )
    assert file.read_text().startswith("-- remige: dialect=sqlite\n")
    assert progetto.tabelle() == []

    pg = tmp_path / "pg.sql"
    argv = ["migrate", "--pretend", "--output", str(pg), "--dialect", "postgresql"]
    assert progetto.esegui(capsys, *argv)[0] == 0
    assert pg.read_text().startswith("-- remige: dialect=postgresql\n")
    # --dialect senza --output: solo a video
    uscita = progetto.esegui(capsys, "migrate", "--pretend", "--dialect", "postgresql")[1]
    assert uscita == f"{UTENTI}\n  CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)\n"

    progetto.esegui(capsys, "migrate")
    indietro = tmp_path / "rollback.sql"
    assert progetto.esegui(capsys, "migrate:rollback", "--pretend", "--output", str(indietro))[0] == 0
    assert f"DELETE FROM migrations WHERE migration = '{UTENTI}';" in indietro.read_text()
    assert progetto.tabelle() == ["users"]


@pytest.mark.parametrize(
    ("argv", "messaggio"),
    [
        (["migrate", "--output", "x.sql"], "--output e --dialect vanno con --pretend.\n"),
        (["migrate", "--dialect", "postgresql"], "--output e --dialect vanno con --pretend.\n"),
        (["migrate:rollback", "--output", "x.sql"], "--output va con --pretend.\n"),
    ],
)
def test_output_senza_pretend(
    progetto: Progetto, capsys: pytest.CaptureFixture[str], argv: list[str], messaggio: str
) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    assert progetto.esegui(capsys, *argv) == (1, messaggio)
    assert progetto.tabelle() == []
    assert not (progetto.cartella.parent / "x.sql").exists()


def test_schema_import(progetto: Progetto, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with progetto.app.scope():
        db = progetto.app.resolve(Connection)
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT)")
        db.execute("CREATE TABLE tags (id INTEGER PRIMARY KEY AUTOINCREMENT)")
        db.commit()
    codice, uscita = progetto.esegui(
        capsys, "schema:import", "--table", "users", "--table", "tags", "--name", "blog"
    )
    assert codice == 0
    righe = uscita.splitlines()
    assert righe[0].startswith(f"Creata: {progetto.cartella}/") and righe[0].endswith(
        "_blog.py (tabelle: tags, users)"
    )
    assert righe[1] == "Registrata come già eseguita: le tabelle ci sono già."
    assert progetto.esegui(capsys, "migrate") == (0, "Nessuna migrazione da eseguire.\n")

    file = tmp_path / "import" / "vecchio.sql"
    file.parent.mkdir()
    file.write_text("CREATE TABLE ordini (id INTEGER PRIMARY KEY AUTOINCREMENT);\n")
    # un percorso relativo si cerca in IMPORTS_PATH
    codice, uscita = progetto.esegui(capsys, "schema:import", "--file", "vecchio.sql", "--dialect", "sqlite")
    assert codice == 0
    assert uscita.endswith("_import_schema.py (tabelle: ordini)\n")
    assert "Registrata" not in uscita
    assert "Eseguita:" in progetto.esegui(capsys, "migrate")[1]
    assert progetto.tabelle() == ["ordini", "tags", "users"]


def test_schema_import_con_opzioni_sbagliate(
    progetto: Progetto, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert progetto.esegui(capsys, "schema:import", "--dialect", "sqlite") == (
        1,
        "--dialect va con --file.\n",
    )
    manca = tmp_path / "manca.sql"
    assert progetto.esegui(capsys, "schema:import", "--file", str(manca)) == (
        1,
        f"Il file '{manca}' non esiste.\n",
    )
    assert not progetto.cartella.exists()
