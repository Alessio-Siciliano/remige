"""Il comando ``remige``: trova l'applicazione ed esegue i comandi."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import Application
from remige.console import load_app, main
from remige.modules.database import DatabaseProvider

APP_PY = """
from remige import Application, Command, Config


class Ciao(Command):
    name = "ciao"

    def handle(self, args):
        print("ciao da {dove}")
        return 3


app = Application(config=Config({{}}))
app.console.add(Ciao)
"""

MIGRAZIONE = """
from remige.modules.database import Connection, Migration


class CreaUtenti(Migration):
    def up(self, db: Connection) -> None:
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")

    def down(self, db: Connection) -> None:
        db.execute("DROP TABLE users")
"""


@pytest.fixture
def progetto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Una cartella di progetto vuota come cartella corrente; i suoi moduli vengono dimenticati dopo."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("REMIGE_APP", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    prima = set(sys.modules)
    yield tmp_path
    for nome in set(sys.modules) - prima:
        if nome.split(".")[0] in ("app", "main", "bootstrap", "progetto"):
            del sys.modules[nome]


def test_trova_bootstrap_app(progetto: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (progetto / "bootstrap").mkdir()
    (progetto / "bootstrap" / "__init__.py").write_text("")
    (progetto / "bootstrap" / "app.py").write_text(APP_PY.format(dove="bootstrap"))
    assert main(["ciao"]) == 3
    assert capsys.readouterr().out == "ciao da bootstrap\n"


@pytest.mark.parametrize("file", ["app.py", "main.py"])
def test_trova_app_py_e_main_py(progetto: Path, capsys: pytest.CaptureFixture[str], file: str) -> None:
    (progetto / file).write_text(APP_PY.format(dove=file))
    assert main(["ciao"]) == 3
    assert capsys.readouterr().out == f"ciao da {file}\n"


@pytest.mark.parametrize("modo", ["--app", "--app=", "REMIGE_APP"])
def test_applicazione_indicata(
    progetto: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, modo: str
) -> None:
    (progetto / "progetto.py").write_text(APP_PY.format(dove="progetto").replace("app", "mia"))
    if modo == "--app":
        argv = ["--app", "progetto:mia", "ciao"]
    elif modo == "--app=":
        argv = ["--app=progetto:mia", "ciao"]
    else:
        monkeypatch.setenv("REMIGE_APP", "progetto:mia")
        argv = ["ciao"]
    assert main(argv) == 3
    assert capsys.readouterr().out == "ciao da progetto\n"


@pytest.mark.parametrize(
    ("target", "messaggio"),
    [("non_esiste:app", "non trovata"), ("progetto:altro", "non è un'Application")],
)
def test_applicazione_indicata_sbagliata(
    progetto: Path, capsys: pytest.CaptureFixture[str], target: str, messaggio: str
) -> None:
    (progetto / "progetto.py").write_text(APP_PY.format(dove="progetto"))
    assert main(["--app", target, "ciao"]) == 1
    assert messaggio in capsys.readouterr().err


def test_un_main_py_senza_application_viene_saltato(progetto: Path) -> None:
    (progetto / "main.py").write_text("app = 'non sono un Application'\n")
    assert any(type(p).__name__ == "DatabaseProvider" for p in load_app().providers)


def test_errore_vero_nel_file_dell_app_non_viene_nascosto(progetto: Path) -> None:
    (progetto / "app.py").write_text("import modulo_che_non_esiste\n")
    with pytest.raises(ModuleNotFoundError, match="modulo_che_non_esiste"):
        load_app()


def test_senza_app_usa_i_moduli_inclusi(progetto: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """In un progetto nuovo `remige migrate` funziona con il solo .env."""
    (progetto / ".env").write_text(f"DATABASE_URL=sqlite:///{progetto / 'db.sqlite3'}\n")
    (progetto / "database" / "migrations").mkdir(parents=True)
    (progetto / "database" / "migrations" / "2026_01_01_000000_crea_utenti.py").write_text(MIGRAZIONE)
    app = load_app()
    assert any(isinstance(p, DatabaseProvider) for p in app.providers)
    assert main(["migrate"]) == 0
    assert "Eseguita: 2026_01_01_000000_crea_utenti" in capsys.readouterr().out
    assert main(["migrate:status"]) == 0
    assert "batch 1" in capsys.readouterr().out


def test_gli_errori_di_remige_sono_messaggi_senza_traceback(
    progetto: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (progetto / ".env").write_text("DATABASE_URL=mysql://db/app\n")  # nessun driver: ConfigError all'avvio
    assert main(["migrate"]) == 1
    errore = capsys.readouterr().err
    assert errore.startswith("Errore: ") and "mysql" in errore


def test_help_mostra_il_nome_remige(progetto: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 0
    uscita = capsys.readouterr().out
    assert uscita.startswith("usage: remige")
    assert "migrate:fresh" in uscita


def test_python_m_remige(progetto: Path) -> None:
    risultato = subprocess.run(
        [sys.executable, "-m", "remige", "--help"], capture_output=True, text=True, check=True, cwd=progetto
    )
    assert "make:migration" in risultato.stdout


def test_load_app_restituisce_un_application(progetto: Path) -> None:
    assert isinstance(load_app(), Application)
