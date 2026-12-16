"""I comandi ``remige db:export`` e ``remige db:import``: file, schermo, opzioni e conferma in produzione."""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, DataTransferError, MigrationError
from remige.modules.database import Connection, Database

from .conftest import crea_tabelle, riempi


def _app(tmp_path: Path, nome: str = "test.db", **altro: str) -> Application:
    valori = {
        "DATABASE_URL": f"sqlite:///{tmp_path / nome}",
        "IMPORTS_PATH": str(tmp_path / "import"),
        "EXPORTS_PATH": str(tmp_path / "export"),
        **altro,
    }
    config = Config(valori)
    return Application(providers=[DatabaseProvider], config=config)


@pytest.fixture
def app(tmp_path: Path) -> Application:
    """Un'applicazione su un file SQLite con squadre, utenti e migrazioni."""
    app = _app(tmp_path)
    db = app.resolve(Database).connect()
    crea_tabelle(db)
    riempi(db)
    db.close()
    return app


def _conta(app: Application, tabella: str) -> int:
    with app.scope():
        return int(app.resolve(Connection).fetch_value(f'SELECT count(*) FROM "{tabella}"'))


def test_export_sullo_schermo(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    assert app.console.run(["db:export", "-"]) == 0
    uscita = capsys.readouterr().out
    assert uscita.startswith("-- remige: dialect=sqlite\n")
    assert 'CREATE TABLE "users"' in uscita
    assert 'INSERT INTO "users"' in uscita


def test_export_in_un_file_e_import(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "backup" / "oggi" / "dump.sql"  # le cartelle si creano
    assert app.console.run(["db:export", str(file)]) == 0
    assert capsys.readouterr().err == f"Esportato: {file}\n"
    assert file.read_text(encoding="utf-8").startswith("-- remige: dialect=sqlite\n")
    assert not file.with_name("dump.sql.tmp").exists()

    altra = _app(tmp_path, "altra.db")
    assert altra.console.run(["db:import", str(file)]) == 0
    assert capsys.readouterr().out.startswith(f"Importato: {file} (")
    assert _conta(altra, "users") == 3
    assert _conta(altra, "migrations") == 1


def test_export_senza_nome_nella_cartella_degli_export(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert app.console.run(["db:export"]) == 0
    (file,) = (tmp_path / "export").glob("export_*.sql")  # la cartella si crea
    assert re.fullmatch(r"export_\d{4}_\d{2}_\d{2}_\d{6}\.sql", file.name)
    assert capsys.readouterr().err == f"Esportato: {file}\n"
    assert file.read_text(encoding="utf-8").startswith("-- remige: dialect=sqlite\n")
    assert not (tmp_path / "import").exists()  # le due cartelle non si mischiano


def test_si_esporta_in_una_cartella_e_si_importa_dall_altra(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert app.console.run(["db:export", "backup.sql", "--schema-only"]) == 0
    esportato = tmp_path / "export" / "backup.sql"
    assert capsys.readouterr().err == f"Esportato: {esportato}\n"

    altra = _app(tmp_path, "altra.db")
    assert altra.console.run(["db:import", "backup.sql"]) == 1  # non è tra gli import
    assert capsys.readouterr().err == f"Il file '{tmp_path / 'import' / 'backup.sql'}' non esiste.\n"

    (tmp_path / "import").mkdir()
    shutil.copy(esportato, tmp_path / "import" / "backup.sql")
    assert altra.console.run(["db:import", "backup.sql"]) == 0
    assert f"Importato: {tmp_path / 'import' / 'backup.sql'} (" in capsys.readouterr().out


def test_import_senza_nome_tutta_la_cartella_degli_import(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cartella = tmp_path / "import"
    assert app.console.run(["db:import"]) == 1
    assert capsys.readouterr().err == f"La cartella '{cartella}' non esiste.\n"

    cartella.mkdir()
    (cartella / "001_squadre.sql").write_text("INSERT INTO teams (name) VALUES ('Verde');\n")
    (cartella / "002_utenti.sql").write_text(
        "INSERT INTO users (name, points, team_id) VALUES ('Ivo', 1, 3);\n"
    )
    (cartella / "leggimi.txt").write_text("non SQL")
    (cartella / "vecchi").mkdir()  # una sottocartella si importa solo chiedendola
    (cartella / "vecchi" / "001.sql").write_text("INSERT INTO teams (name) VALUES ('Vecchia');\n")
    assert app.console.run(["db:import"]) == 0
    assert capsys.readouterr().out == f"Importato: {cartella} (2 file, 2 istruzioni)\n"
    assert _conta(app, "teams") == 3  # Verde (id 3) prima di Ivo che la riferisce
    assert _conta(app, "users") == 4


def test_import_di_un_file_non_sql(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "import").mkdir()
    (tmp_path / "import" / "dati.txt").write_text("SELECT 1;")
    assert app.console.run(["db:import", "dati.txt"]) == 1
    assert "non è un file .sql" in capsys.readouterr().err


def test_un_percorso_con_una_cartella_vale_com_e(
    app: Application, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert app.console.run(["db:export", "./qui.sql", "--schema-only"]) == 0
    assert (tmp_path / "qui.sql").is_file()
    assert not (tmp_path / "export").exists()


def test_export_fallito_non_lascia_file(app: Application, tmp_path: Path) -> None:
    file = tmp_path / "dump.sql"
    with pytest.raises(MigrationError, match="La tabella 'nessuna' non esiste"):
        app.console.run(["db:export", str(file), "--table", "nessuna"])
    assert list(tmp_path.glob("dump.sql*")) == []


def test_export_dialect_sconosciuto(app: Application, tmp_path: Path) -> None:
    with pytest.raises(MigrationError, match="dialetto per il database 'mysql'"):
        app.console.run(["db:export", str(tmp_path / "dump.sql"), "--dialect", "mysql"])
    assert not (tmp_path / "dump.sql").exists()


def test_export_opzioni(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    app.console.run(["db:export", "-", "--dialect", "postgresql", "--table", "teams", "--table", "users"])
    uscita = capsys.readouterr().out
    assert uscita.startswith("-- remige: dialect=postgresql\n")
    assert "2 tabelle." in uscita
    assert '"migrations"' not in uscita

    app.console.run(["db:export", "-", "--schema-only"])
    uscita = capsys.readouterr().out
    assert "CREATE TABLE" in uscita and "INSERT" not in uscita

    app.console.run(["db:export", "-", "--data-only"])
    uscita = capsys.readouterr().out
    assert "CREATE TABLE" not in uscita and 'INSERT INTO "users"' in uscita
    assert '"migrations"' not in uscita  # la tabella delle migrazioni di MIGRATIONS_TABLE

    assert app.console.run(["db:export", "--schema-only", "--data-only"]) == 2  # si escludono
    assert "argument --data-only: not allowed with argument --schema-only" in capsys.readouterr().err


def test_import_di_un_file_che_non_esiste(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert app.console.run(["db:import", str(tmp_path / "nessuno.sql")]) == 1
    assert "non esiste" in capsys.readouterr().err


def test_import_fallito(app: Application, tmp_path: Path) -> None:
    file = tmp_path / "dati.sql"
    file.write_text(
        "INSERT INTO teams (name) VALUES ('Verde');\nINSERT INTO nessuna VALUES (1);\n", encoding="utf-8"
    )
    with pytest.raises(DataTransferError, match=r"dati\.sql fallito \(istruzione 2\)"):
        app.console.run(["db:import", str(file)])
    assert _conta(app, "teams") == 2  # nulla è cambiato


def test_import_con_dialect(app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "dati.sql"
    file.write_text(
        "-- remige: dialect=postgresql\nINSERT INTO teams (name) VALUES ('Verde');\n", encoding="utf-8"
    )
    with pytest.raises(DataTransferError, match="SQL per postgresql"):
        app.console.run(["db:import", str(file)])
    assert app.console.run(["db:import", str(file), "--dialect", "sqlite"]) == 0
    assert capsys.readouterr().out == f"Importato: {file} (1 istruzione)\n"
    assert _conta(app, "teams") == 3


def test_import_in_produzione_serve_conferma_o_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _app(tmp_path, APP_ENV="production")
    file = tmp_path / "dati.sql"
    file.write_text("CREATE TABLE t (a INTEGER);\n", encoding="utf-8")

    monkeypatch.setattr("sys.stdin.isatty", lambda: False)  # senza terminale: rifiuta
    assert app.console.run(["db:import", str(file)]) == 1
    assert "--force" in capsys.readouterr().out

    monkeypatch.setattr("sys.stdin.isatty", lambda: True)  # con un terminale: chiede
    monkeypatch.setattr("builtins.input", _risponde("n"))
    assert app.console.run(["db:import", str(file)]) == 1
    assert "Comando annullato." in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", _risponde("y"))
    assert app.console.run(["db:import", str(file)]) == 0

    file.write_text("CREATE TABLE u (a INTEGER);\n", encoding="utf-8")
    monkeypatch.setattr("builtins.input", _risponde("n"))  # con --force non chiede
    assert app.console.run(["db:import", str(file), "--force"]) == 0
    assert "Importato" in capsys.readouterr().out


def test_export_non_chiede_conferma_in_produzione(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(tmp_path, APP_ENV="production")
    db = app.resolve(Database).connect()
    crea_tabelle(db)
    db.commit()
    db.close()
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert app.console.run(["db:export", "-", "--schema-only"]) == 0


def _risponde(risposta: str) -> Callable[[str], str]:
    """Un finto ``input()`` che risponde sempre ``risposta``."""

    def finto_input(domanda: str) -> str:
        return risposta

    return finto_input


def test_export_per_tabella_e_import_della_cartella(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert app.console.run(["db:export", "--per-table"]) == 0
    (cartella,) = (tmp_path / "export").glob("export_*")
    assert re.fullmatch(r"export_\d{4}_\d{2}_\d{2}_\d{6}", cartella.name)
    assert capsys.readouterr().err == f"Esportato: {cartella} (4 file)\n"
    assert [p.name for p in sorted(cartella.iterdir())] == [
        "001_empty.sql",
        "002_migrations.sql",
        "003_teams.sql",
        "004_users.sql",
    ]

    importa = tmp_path / "import" / cartella.name
    shutil.copytree(cartella, importa)
    altra = _app(tmp_path, "altra.db")
    assert altra.console.run(["db:import", cartella.name]) == 0  # una sottocartella degli import
    assert capsys.readouterr().out.startswith(f"Importato: {importa} (4 file, ")
    assert _conta(altra, "users") == 3

    terza = _app(tmp_path, "terza.db")
    assert terza.console.run(["db:import", f"{cartella.name}/003_teams.sql"]) == 0  # un file solo
    assert capsys.readouterr().out.startswith(f"Importato: {importa / '003_teams.sql'} (")
    assert _conta(terza, "teams") == 2


def test_export_per_tabella_con_un_nome(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [
        "db:export",
        "pg",
        "--per-table",
        "--dialect",
        "postgresql",
        "--table",
        "teams",
        "--table",
        "users",
    ]
    assert app.console.run(argv) == 0
    cartella = tmp_path / "export" / "pg"
    assert capsys.readouterr().err == f"Esportato: {cartella} (3 file)\n"
    assert (cartella / "003_foreign_keys.sql").is_file()
    with pytest.raises(DataTransferError, match="esiste già"):  # non sovrascrive
        app.console.run(argv)


def test_export_per_tabella_non_va_sullo_schermo(
    app: Application, capsys: pytest.CaptureFixture[str]
) -> None:
    assert app.console.run(["db:export", "-", "--per-table"]) == 1
    assert "non va con -" in capsys.readouterr().err


def test_import_di_una_cartella_vuota(
    app: Application, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "import" / "vuota").mkdir(parents=True)
    assert app.console.run(["db:import", "vuota"]) == 1
    assert "Nessun file .sql nella cartella" in capsys.readouterr().err
