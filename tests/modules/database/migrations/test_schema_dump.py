"""``schema:dump``: lo schema in un file, caricato da ``migrate`` su un database vuoto.

SQLite gira davvero (in un file temporaneo); per PostgreSQL ``pg_dump`` e ``psql`` sono
simulati: si controlla come vengono chiamati, senza un server.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from remige import MigrationError
from remige.modules.database import Connection, Params, Schema
from remige.modules.database.migrations import MigrationRepository

from .helpers import CREA_ORDINI, CREA_UTENTI, ORDINI, UTENTI, Progetto


def test_dump_salva_schema_e_migrazioni_eseguite(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
        file, cancellate = progetto.migrator().dump()
    assert file.name == "sqlite-schema.sql"
    contenuto = file.read_text()
    assert "CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT);" in contenuto
    assert "CREATE TABLE migrations" in contenuto
    assert f"INSERT INTO migrations (migration, batch) VALUES ('{UTENTI}', 1);" in contenuto
    assert cancellate == []
    assert (progetto.cartella / f"{UTENTI}.py").exists()


def test_prune_cancella_solo_le_migrazioni_eseguite(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
    progetto.scrivi(ORDINI, CREA_ORDINI)  # in sospeso: resta
    with progetto.app.scope():
        _, cancellate = progetto.migrator().dump(prune=True)
    assert cancellate == [UTENTI]
    assert [f.stem for f in progetto.cartella.glob("*.py")] == [ORDINI]


def test_su_un_database_vuoto_migrate_carica_lo_schema_e_poi_le_nuove(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
        progetto.migrator().dump(prune=True)
    progetto.scrivi(ORDINI, CREA_ORDINI)
    with progetto.app.scope():
        migrator = progetto.migrator()
        eliminate, eseguite = migrator.fresh()  # database vuoto, come per un collega nuovo
        assert migrator.loaded_schema == migrator.schema_file
        assert eseguite == [ORDINI]
        assert migrator.ran() == {UTENTI: 1, ORDINI: 2}
    assert progetto.tabelle() == ["orders", "users"]
    with progetto.app.scope():
        migrator = progetto.migrator()
        assert migrator.migrate() == []
        assert migrator.loaded_schema is None  # il database non è vuoto: lo schema non si ricarica


def test_uno_schema_rotto_non_lascia_nulla(progetto: Progetto) -> None:
    with progetto.app.scope():
        migrator = progetto.migrator()
        migrator.schema_path.mkdir()
        migrator.schema_file.write_text("CREATE TABLE a (x INTEGER);\nNON È SQL;\n")
        with pytest.raises(MigrationError, match="Impossibile caricare lo schema"):
            migrator.migrate()
    assert progetto.tabelle() == []


def test_nome_del_file_per_database() -> None:
    assert Schema.database_name("sqlite") == "sqlite"
    assert Schema.database_name("postgres") == "postgresql"
    assert Schema.database_name("postgresql") == "postgresql"
    assert Schema.database_name("mysql") == "mysql"  # senza dialetto: il nome dell'URL


# -- PostgreSQL e altri database: senza server ---------------------------------------------


class ConnessioneFinta(Connection):
    def __init__(self) -> None:
        self.query: list[str] = []
        self.commit_fatti = 0

    def fetch_value(self, sql: str, params: Params = ()) -> Any:
        self.query.append(sql)
        return "public" if "current_schema" in sql else 1

    def commit(self) -> None:
        self.commit_fatti += 1


@pytest.fixture
def chiamate(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Sostituisce ``subprocess.run``: registra i comandi e risponde come pg_dump."""
    registro: list[dict[str, Any]] = []

    def run(comando: list[str], **opzioni: Any) -> subprocess.CompletedProcess[str]:
        registro.append({"comando": comando, **opzioni})
        return subprocess.CompletedProcess(comando, 0, stdout="CREATE TABLE public.users ();\n", stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    return registro


def test_dump_postgres_usa_pg_dump_con_la_password_nell_ambiente(chiamate: list[dict[str, Any]]) -> None:
    url = "postgresql://utente:s%40greta@db:5432/app"
    contenuto = Schema(ConnessioneFinta(), "postgresql").dump(url, "migrations", {"2026_x": 3})
    [chiamata] = chiamate
    assert chiamata["comando"][0] == "pg_dump"
    assert "--schema-only" in chiamata["comando"]
    assert chiamata["comando"][-2:] == ["--dbname", "postgresql://utente@db:5432/app"]  # senza password
    assert chiamata["env"]["PGPASSWORD"] == "s@greta"
    assert "CREATE TABLE public.users ();" in contenuto
    assert """INSERT INTO "public"."migrations" (migration, batch) VALUES ('2026_x', 3);""" in contenuto


def test_load_postgres_usa_psql_in_una_transazione(chiamate: list[dict[str, Any]]) -> None:
    db = ConnessioneFinta()
    Schema(db, "postgres").load("postgres://db/app", "...", "schema.sql")
    [chiamata] = chiamate
    assert chiamata["comando"][0] == "psql"
    assert {"--single-transaction", "ON_ERROR_STOP=1", "schema.sql"} <= set(chiamata["comando"])
    assert chiamata["comando"][-2:] == ["--dbname", "postgres://db/app"]
    assert db.commit_fatti == 1  # la transazione di lettura è chiusa prima di psql


def test_senza_il_client_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    def manca(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError("pg_dump")

    monkeypatch.setattr(subprocess, "run", manca)
    with pytest.raises(MigrationError, match="postgresql-client"):
        Schema(ConnessioneFinta(), "postgresql").dump("postgresql://db/app", "migrations", {})


def test_errore_del_client_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    def fallisce(comando: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(comando, 1, stdout="", stderr="server version mismatch\n")

    monkeypatch.setattr(subprocess, "run", fallisce)
    with pytest.raises(MigrationError, match="'pg_dump' è fallito: server version mismatch"):
        Schema(ConnessioneFinta(), "postgresql").dump("postgresql://db/app", "migrations", {})


def test_tabella_esistente_su_postgres() -> None:
    db = ConnessioneFinta()
    assert MigrationRepository(db, "postgresql", "migrations").exists()
    assert "pg_tables" in db.query[0]


def test_altri_database(tmp_path: Path) -> None:
    db = ConnessioneFinta()
    assert MigrationRepository(db, "mysql", "migrations").exists()
    assert "information_schema.tables" in db.query[0]
    with pytest.raises(MigrationError, match="schema:dump non è supportato"):
        Schema(db, "mysql").dump("mysql://db/app", "migrations", {})
    with pytest.raises(MigrationError, match="non è supportato"):
        Schema(db, "mysql").load("mysql://db/app", "...", "schema.sql")


def test_un_dialetto_senza_dump(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un database con dialetto ma senza ``dump_schema``: lo dice il dialetto."""
    from remige.modules.database import Dialect

    class Mio(Dialect):
        name = "miodb"

    monkeypatch.setitem(Schema.dialects, "miodb", Mio)
    db = ConnessioneFinta()
    with pytest.raises(MigrationError, match="schema:dump non è supportato per il database 'miodb'"):
        Schema(db, "miodb").dump("miodb://x", "migrations", {})
    with pytest.raises(
        MigrationError, match="caricamento dello schema non è supportato per il database 'miodb'"
    ):
        Schema(db, "miodb").load("miodb://x", "", "schema.sql")
    assert Mio(db, db).schema_table("migrations") == "migrations"
