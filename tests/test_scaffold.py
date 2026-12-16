"""``remige new``: il progetto creato, le regole sul nome e sulla cartella, il progetto che funziona."""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import Application, Command, __version__
from remige.console import main
from remige.scaffold import FASTAPI_FILES, FILES, create_project, title_of

FILE_DI_BASE = [
    ".env",
    ".env.example",
    ".gitignore",
    "README.md",
    "app/__init__.py",
    "bootstrap/__init__.py",
    "bootstrap/app.py",
    "providers/__init__.py",
    "providers/app_provider.py",
    "pyproject.toml",
    "tests/__init__.py",
    "tests/conftest.py",
    "tests/test_app.py",
]


@pytest.fixture
def cartella(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Una cartella vuota come cartella corrente; i moduli importati da lì vengono dimenticati dopo."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("REMIGE_APP", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    prima = set(sys.modules)
    yield tmp_path
    for nome in set(sys.modules) - prima:
        if nome.split(".")[0] in ("app", "main", "bootstrap", "providers"):
            del sys.modules[nome]


def file_in(cartella: Path) -> list[str]:
    return sorted(p.relative_to(cartella).as_posix() for p in cartella.rglob("*") if p.is_file())


def test_crea_il_progetto(cartella: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["new", "negozio"]) == 0
    assert file_in(cartella / "negozio") == FILE_DI_BASE == sorted(FILES)
    assert capsys.readouterr().out == (
        "Creato il progetto in negozio/: 13 file.\n"
        "\n"
        "Ora:\n"
        "  cd negozio\n"
        "  python -m venv .venv\n"
        "  source .venv/bin/activate        # su Windows: .venv\\Scripts\\activate\n"
        '  pip install -e ".[dev]"\n'
        "  pytest\n"
    )


def test_i_file_del_progetto(cartella: Path) -> None:
    create_project(cartella / "mio-negozio", "mio-negozio")
    progetto = cartella / "mio-negozio"
    env = (progetto / ".env").read_text()
    assert "APP_NAME=Mio negozio\n" in env
    assert "DATABASE_URL" not in env  # nessun modulo attivo: niente database
    chiave = re.search(r"^APP_KEY=(\S+)$", env, re.MULTILINE)
    assert chiave is not None and len(chiave[1]) == 43
    assert "\nAPP_KEY=\n" in (progetto / ".env.example").read_text()  # nessuna chiave vera in git
    assert (
        "# DATABASE_URL=postgresql://utente:password@localhost:5432/mio_negozio"
        in (progetto / ".env.example").read_text()
    )
    gitignore = (progetto / ".gitignore").read_text()
    assert ".env\n" in gitignore
    assert "*.sqlite3-wal\n" in gitignore and "*.sqlite3-shm\n" in gitignore  # i file del modo WAL
    assert (progetto / "README.md").read_text().startswith("# Mio negozio\n")
    assert "uvicorn" not in (progetto / "README.md").read_text()
    bootstrap = (progetto / "bootstrap" / "app.py").read_text()
    assert (
        "ENABLED_PROVIDERS = [\n    AppProvider,  # il tuo: i servizi e i comandi del progetto\n]\n"
        in bootstrap
    )
    assert "app = Application(providers=ENABLED_PROVIDERS)\n" in bootstrap
    assert "DatabaseProvider" not in bootstrap
    assert "    def schedule" not in (progetto / "providers" / "app_provider.py").read_text()
    assert "remige migrate" not in (progetto / "README.md").read_text()
    assert (progetto / "bootstrap" / "__init__.py").read_text() == ""

    pyproject = tomllib.loads((progetto / "pyproject.toml").read_text())
    assert pyproject["project"]["name"] == "mio-negozio"
    assert pyproject["project"]["dependencies"] == [f"remige>={__version__}"]
    assert pyproject["project"]["optional-dependencies"]["dev"] == ["pytest>=8"]
    assert pyproject["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == [
        "app",
        "bootstrap",
        "providers",
    ]


def test_ogni_progetto_ha_la_sua_chiave(cartella: Path) -> None:
    create_project(cartella / "uno", "uno")
    create_project(cartella / "due", "due")
    chiavi = {
        re.findall(r"^APP_KEY=(.*)$", (cartella / nome / ".env").read_text(), re.MULTILINE)[0]
        for nome in ("uno", "due")
    }
    assert len(chiavi) == 2


def test_con_postgres(cartella: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["new", "negozio", "--postgres"]) == 0
    progetto = cartella / "negozio"
    assert (
        "DATABASE_URL=postgresql://postgres:postgres@localhost:5432/negozio\n"
        in (progetto / ".env").read_text()
    )
    assert (
        "DATABASE_URL=postgresql://utente:password@localhost:5432/negozio\n"
        in (progetto / ".env.example").read_text()
    )
    bootstrap = (progetto / "bootstrap" / "app.py").read_text()
    assert "from remige import Application, DatabaseProvider\n" in bootstrap
    assert "    DatabaseProvider,  # il database di DATABASE_URL (PostgreSQL)\n    AppProvider," in bootstrap
    assert "remige migrate\n" in (progetto / "README.md").read_text()
    pyproject = tomllib.loads((progetto / "pyproject.toml").read_text())
    assert pyproject["project"]["dependencies"] == [f"remige[postgres]>={__version__}"]
    uscita = capsys.readouterr().out
    assert "# crea il database in PostgreSQL e controlla DATABASE_URL in .env\n" in uscita
    assert uscita.endswith("  remige migrate\n  pytest\n")


def test_con_sqlite(cartella: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Il database senza un server: un file nella cartella del progetto."""
    assert main(["new", "negozio", "--sqlite"]) == 0
    progetto = cartella / "negozio"
    for file in (".env", ".env.example"):
        assert "\nDATABASE_URL=sqlite:///database.sqlite3\n" in (progetto / file).read_text()
    bootstrap = (progetto / "bootstrap" / "app.py").read_text()
    assert "from remige import Application, DatabaseProvider\n" in bootstrap
    assert "    DatabaseProvider,  # il database di DATABASE_URL (SQLite)\n    AppProvider," in bootstrap
    assert "remige migrate\n" in (progetto / "README.md").read_text()
    assert "Migrator" in (progetto / "tests" / "test_app.py").read_text()
    pyproject = tomllib.loads((progetto / "pyproject.toml").read_text())
    assert pyproject["project"]["dependencies"] == [f"remige>={__version__}"]  # niente psycopg
    uscita = capsys.readouterr().out
    assert "PostgreSQL" not in uscita
    assert uscita.endswith('  pip install -e ".[dev]"\n  remige migrate\n  pytest\n')


def test_un_database_solo(cartella: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["new", "negozio", "--sqlite", "--postgres"]) == 2
    assert "argument --postgres: not allowed with argument --sqlite" in capsys.readouterr().err
    with pytest.raises(ValueError, match="Scegli un database solo"):
        create_project(cartella / "negozio", "negozio", sqlite=True, postgres=True)
    assert not (cartella / "negozio").exists()


def test_con_fastapi(cartella: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["new", "api", "--fastapi"]) == 0
    progetto = cartella / "api"
    assert file_in(progetto) == sorted([*FILE_DI_BASE, *FASTAPI_FILES])
    assert "RemigeMiddleware" in (progetto / "main.py").read_text()
    assert "health" not in (progetto / "main.py").read_text()  # i controlli di salute sono facoltativi
    assert "HealthProvider" not in (progetto / "bootstrap" / "app.py").read_text()
    assert "uvicorn main:api --reload" in (progetto / "README.md").read_text()
    pyproject = tomllib.loads((progetto / "pyproject.toml").read_text())
    assert pyproject["project"]["dependencies"][1:] == ["fastapi>=0.110", "uvicorn>=0.30"]
    assert pyproject["project"]["optional-dependencies"]["dev"] == ["pytest>=8", "httpx>=0.27", "httpx2"]
    uscita = capsys.readouterr().out
    assert uscita.startswith("Creato il progetto in api/: 15 file.\n")
    assert uscita.endswith("  pytest\n  uvicorn main:api --reload\n")


def test_nella_cartella_corrente(cartella: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (cartella / ".git").mkdir()  # dopo un git init la cartella conta come vuota
    assert main(["new", "."]) == 0
    assert file_in(cartella) == FILE_DI_BASE
    uscita = capsys.readouterr().out
    assert uscita.startswith("Creato il progetto nella cartella corrente: 13 file.\n\nOra:\n  python -m venv")
    assert f"APP_NAME={title_of(cartella.name)}\n" in (cartella / ".env").read_text()


def test_da_un_percorso_il_nome_e_l_ultima_cartella(
    cartella: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (cartella / "progetti").mkdir()
    assert main(["new", "progetti/negozio/"]) == 0
    assert "APP_NAME=Negozio\n" in (cartella / "progetti" / "negozio" / ".env").read_text()
    uscita = capsys.readouterr().out
    assert uscita.startswith("Creato il progetto in progetti/negozio/: 13 file.\n")
    assert "  cd progetti/negozio/\n" in uscita


def test_non_sovrascrive_mai(cartella: Path, capsys: pytest.CaptureFixture[str]) -> None:
    progetto = cartella / "negozio"
    progetto.mkdir()
    (progetto / "appunti.txt").write_text("miei")
    assert main(["new", "negozio"]) == 1
    errore = capsys.readouterr().err
    assert errore == (
        "Errore: La cartella 'negozio' non è vuota (appunti.txt): non sovrascrivo niente. "
        "Scegli un altro nome, o svuotala.\n"
    )
    assert file_in(progetto) == ["appunti.txt"]


def test_elenca_al_massimo_cinque_file(cartella: Path) -> None:
    for i in range(7):
        (cartella / f"f{i}").write_text("")
    with pytest.raises(ValueError, match=r"\(f0, f1, f2, f3, f4, \.\.\.\)"):
        create_project(cartella, "negozio")


def test_un_file_con_quel_nome(cartella: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (cartella / "negozio").write_text("")
    assert main(["new", "negozio"]) == 1
    assert capsys.readouterr().err == "Errore: 'negozio' esiste già e non è una cartella.\n"


@pytest.mark.parametrize("nome", ["1negozio", "mio negozio", "negozio!", "_negozio"])
def test_nomi_non_validi(cartella: Path, capsys: pytest.CaptureFixture[str], nome: str) -> None:
    assert main(["new", nome]) == 1
    assert capsys.readouterr().err.startswith(f"Errore: Nome '{nome}' non valido: usa lettere, numeri")
    assert not (cartella / nome).exists()


def test_title_of() -> None:
    assert title_of("negozio") == "Negozio"
    assert title_of("mio-negozio") == "Mio negozio"
    assert title_of("mio__super_negozio") == "Mio super negozio"
    assert title_of("API") == "API"


def test_non_carica_l_applicazione(cartella: Path) -> None:
    """Fuori da un progetto, o in uno rotto: remige new funziona lo stesso."""
    (cartella / "app.py").write_text("import modulo_che_non_esiste\n")
    assert main(["new", "negozio"]) == 0


def test_aiuto_e_argomenti_sbagliati(cartella: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["new", "--help"]) == 0
    uscita = capsys.readouterr().out
    assert uscita.startswith("usage: remige new [-h] [--sqlite | --postgres] [--fastapi] nome\n")
    assert "Crea un progetto nuovo, pronto da installare e testare" in uscita
    assert main(["new"]) == 2
    assert "the following arguments are required: nome" in capsys.readouterr().err


def test_compare_nell_aiuto_di_remige(cartella: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 0
    assert "  new    Crea un progetto nuovo, pronto da installare e testare\n" in capsys.readouterr().out


def test_un_comando_new_del_progetto_resta_nell_aiuto(
    cartella: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    class Nuovo(Command):
        name = "new"
        help = "Il mio comando"

    app = Application(providers=[])
    app.console.add(Nuovo)
    sys.modules["main"] = type(sys)("main")
    sys.modules["main"].app = app  # type: ignore[attr-defined]
    assert main(["--help"]) == 0
    assert "Il mio comando" in capsys.readouterr().out


def pytest_nel_progetto(progetto: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=progetto,
        capture_output=True,
        text=True,
    )


def test_i_test_del_progetto_passano(tmp_path: Path) -> None:
    create_project(tmp_path / "negozio", "negozio")
    risultato = pytest_nel_progetto(tmp_path / "negozio")
    assert risultato.returncode == 0, risultato.stdout + risultato.stderr
    assert "1 passed" in risultato.stdout


def remige_nel(progetto: Path, *argomenti: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "remige", *argomenti], cwd=progetto, capture_output=True, text=True
    )


def test_remige_nel_progetto(tmp_path: Path) -> None:
    """Il progetto di base non ha moduli: niente comandi del database."""
    create_project(tmp_path / "negozio", "negozio")
    aiuto = remige_nel(tmp_path / "negozio", "--help")
    assert aiuto.returncode == 0, aiuto.stderr
    assert "migrate" not in aiuto.stdout
    assert remige_nel(tmp_path / "negozio", "migrate").returncode == 2  # comando sconosciuto


def test_remige_nel_progetto_con_il_database(tmp_path: Path) -> None:
    create_project(tmp_path / "negozio", "negozio", postgres=True)
    env = tmp_path / "negozio" / ".env"  # SQLite al posto di PostgreSQL, per non servire un server
    env.write_text(
        env.read_text().replace(
            "postgresql://postgres:postgres@localhost:5432/negozio", "sqlite:///db.sqlite3"
        )
    )
    risultato = remige_nel(tmp_path / "negozio", "migrate")
    assert risultato.returncode == 0, risultato.stderr
    assert risultato.stdout == "Nessuna migrazione da eseguire.\n"
    assert (tmp_path / "negozio" / "db.sqlite3").exists()


def test_remige_nel_progetto_con_sqlite(tmp_path: Path) -> None:
    """Con --sqlite il progetto funziona così com'è: niente server, niente .env da cambiare."""
    create_project(tmp_path / "negozio", "negozio", sqlite=True)
    risultato = remige_nel(tmp_path / "negozio", "migrate")
    assert risultato.returncode == 0, risultato.stderr
    assert risultato.stdout == "Nessuna migrazione da eseguire.\n"
    assert (tmp_path / "negozio" / "database.sqlite3").exists()
    test = pytest_nel_progetto(tmp_path / "negozio")
    assert test.returncode == 0, test.stdout + test.stderr


@pytest.mark.parametrize("database", ["sqlite", "postgres", None], ids=["sqlite", "postgres", "senza"])
def test_i_test_del_progetto_con_fastapi_passano(tmp_path: Path, database: str | None) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    create_project(
        tmp_path / "api", "api", fastapi=True, sqlite=database == "sqlite", postgres=database == "postgres"
    )
    risultato = pytest_nel_progetto(tmp_path / "api")
    assert risultato.returncode == 0, risultato.stdout + risultato.stderr
    assert "2 passed" in risultato.stdout


# Un endpoint che legge il database, e un test che ci scrive prima: con la fixture `client`
# del progetto l'API usa l'applicazione del test, e le sue richieste vedono le stesse tabelle.
TEST_API_E_DATABASE = """\
from fastapi.testclient import TestClient

from main import router
from remige import Application, resolve
from remige.modules.database import Connection


@router.get("/note")
def conta_le_note() -> int:
    return int(resolve(Connection).fetch_value("SELECT count(*) FROM note"))


def test_l_api_vede_il_database_del_test(app: Application, client: TestClient) -> None:
    with app.scope():
        db = app.resolve(Connection)
        db.execute("CREATE TABLE note (testo TEXT)")
        db.insert("note", {"testo": "ciao"})
        db.commit()
    assert client.get("/note").json() == 1
"""


def test_con_fastapi_l_api_dei_test_usa_il_database_dei_test(tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    create_project(tmp_path / "api", "api", fastapi=True, postgres=True)
    (tmp_path / "api" / "tests" / "test_note.py").write_text(TEST_API_E_DATABASE)
    risultato = pytest_nel_progetto(tmp_path / "api")
    assert risultato.returncode == 0, risultato.stdout + risultato.stderr
    assert "3 passed" in risultato.stdout
