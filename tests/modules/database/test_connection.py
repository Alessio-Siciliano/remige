"""Test della connessione: una per richiesta, righe come dizionari, transazioni e rollback."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, ConfigError, DatabaseProvider, transactional
from remige.modules.database import Connection, Database


class UtenteRepository:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def crea(self, nome: str) -> None:
        self.db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT)")
        self.db.execute("INSERT INTO users (name) VALUES (?)", (nome,))

    @transactional(Connection)
    def crea_e_fallisci(self, nome: str) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (nome,))
        raise ValueError("errore dopo l'insert")

    def tutti(self) -> list[dict[str, Any]]:
        return self.db.fetch_all("SELECT id, name FROM users ORDER BY id")


@pytest.fixture
def app_sqlite(tmp_path: Path) -> Application:
    """Un'applicazione con il database su un file SQLite temporaneo."""
    url = f"sqlite:///{tmp_path / 'test.db'}"
    return Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": url}))


def test_query_con_righe_come_dizionari(app_sqlite: Application) -> None:
    with app_sqlite.scope():
        app_sqlite.resolve(UtenteRepository).crea("Ada")
    with app_sqlite.scope():  # nuova richiesta, nuova connessione: i dati sono stati salvati
        repo = app_sqlite.resolve(UtenteRepository)
        assert repo.tutti() == [{"id": 1, "name": "Ada"}]
        assert repo.db.fetch_one("SELECT name FROM users WHERE id = ?", (1,)) == {"name": "Ada"}
        assert repo.db.fetch_one("SELECT name FROM users WHERE id = ?", (99,)) is None
        assert repo.db.fetch_value("SELECT count(*) FROM users") == 1


def test_rollback_annulla_le_modifiche(app_sqlite: Application) -> None:
    with app_sqlite.scope():
        repo = app_sqlite.resolve(UtenteRepository)
        repo.crea("Ada")
        with pytest.raises(ValueError, match="errore dopo l'insert"):
            repo.crea_e_fallisci("Bob")
        assert [u["name"] for u in repo.tutti()] == ["Ada"]


def test_una_connessione_per_scope_chiusa_alla_fine(app_sqlite: Application) -> None:
    with app_sqlite.scope():
        prima = app_sqlite.resolve(Connection)
        assert prima is app_sqlite.resolve(Connection)
    with app_sqlite.scope():
        assert app_sqlite.resolve(Connection) is not prima
    with pytest.raises(sqlite3.ProgrammingError):  # la connessione della prima richiesta è chiusa
        prima.execute("SELECT 1")


def test_url_in_memoria() -> None:
    db = Database("sqlite:///:memory:").connect()
    assert db.fetch_value("SELECT 1 + 1") == 2
    db.close()


def test_query_senza_parametri_con_simbolo_percentuale() -> None:
    db = Database("sqlite:///:memory:").connect()
    assert db.fetch_value("SELECT 'sconto 10%'") == "sconto 10%"
    db.close()


def test_errori_di_configurazione_fermano_l_avvio() -> None:
    with pytest.raises(ConfigError, match="mysql"):
        Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": "mysql://db/app"}))
