"""Test dei driver: registro di ``Database``, pacchetti richiesti e PostgreSQL con psycopg simulato."""

from __future__ import annotations

import sqlite3
import sys
import types
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from remige import Application, Config, ConfigError, DatabaseProvider
from remige.modules.database import Database, ForeignKeyViolation, connect_postgres


@pytest.fixture
def senza_psycopg(monkeypatch: pytest.MonkeyPatch) -> None:
    """Simula l'extra ``remige[postgres]`` non installato: ``None`` in sys.modules fa fallire l'import."""
    monkeypatch.setitem(cast(dict[str, Any], sys.modules), "psycopg", None)


@pytest.fixture
def registro_isolato(monkeypatch: pytest.MonkeyPatch) -> None:
    """I driver registrati nel test spariscono alla fine: si lavora su copie dei registri."""
    monkeypatch.setattr(Database, "drivers", dict(Database.drivers))
    monkeypatch.setattr(Database, "requirements", dict(Database.requirements))


def test_driver_sconosciuto() -> None:
    with pytest.raises(ConfigError, match="mysql") as errore:
        Database("mysql://utente:segreta@localhost/app")
    assert "segreta" not in str(errore.value)  # la password non finisce nei log
    with pytest.raises(ConfigError, match="mysql://localhost/app"):
        Database("mysql://localhost/app")  # senza password l'URL è mostrato intero


@pytest.mark.usefixtures("registro_isolato")
def test_il_pacchetto_del_driver_e_controllato_senza_importarlo() -> None:
    Database.register_driver("prova", lambda url: sqlite3.connect(":memory:"), requires=("json", "-"))
    with pytest.MonkeyPatch.context() as mp:  # all'uscita json torna in sys.modules
        mp.delitem(sys.modules, "json", raising=False)
        Database("prova://db")
        assert "json" not in sys.modules

    Database.requirements["prova"] = ("pacchetto_inesistente", "pip install pacchetto-inesistente")
    with pytest.raises(ConfigError, match="pip install pacchetto-inesistente"):
        Database("prova://db")


# --- PostgreSQL senza un server: psycopg è simulato -----------------------------------------


@pytest.mark.parametrize("url", ["postgresql://u:p@db:5432/app", "postgres://db/app"])
def test_usa_psycopg_con_l_url(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    finto_psycopg = types.ModuleType("psycopg")
    chiamate: list[str] = []

    def connect(url: str) -> sqlite3.Connection:
        chiamate.append(url)
        return sqlite3.connect(":memory:")

    finto_psycopg.connect = connect  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg", finto_psycopg)

    db = Database(url).connect()
    assert db.fetch_value("SELECT 1") == 1
    db.close()
    assert chiamate == [url]


@pytest.mark.usefixtures("senza_psycopg")
def test_senza_l_extra_spiega_cosa_installare() -> None:
    with pytest.raises(ConfigError, match=r"remige\[postgres\]") as errore:
        connect_postgres("postgresql://utente:segreta@db/app")
    assert "segreta" not in str(errore.value)


@pytest.mark.usefixtures("senza_psycopg")
def test_senza_l_extra_l_applicazione_non_parte() -> None:
    config = Config({"DATABASE_URL": "postgresql://utente:segreta@db/app"})
    with pytest.raises(ConfigError, match=r"remige\[postgres\]") as errore:
        Application(providers=[DatabaseProvider], config=config)
    assert "segreta" not in str(errore.value)


def test_sqlite_scrive_le_date_senza_avvisi() -> None:
    """Gli adattatori di sqlite3 per le date sono deprecati da Python 3.12: Remige ha i suoi,
    che scrivono lo stesso testo, così i database già scritti si leggono come prima."""
    db = Database("sqlite:///:memory:").connect()
    db.execute("CREATE TABLE eventi (giorno DATE, quando DATETIME, quando_utc DATETIME)")
    # nei test di Remige ogni avviso è un errore (filterwarnings in pyproject.toml): con gli
    # adattatori deprecati questo insert fallirebbe
    db.insert(
        "eventi",
        {
            "giorno": date(2026, 12, 14),
            "quando": datetime(2026, 12, 14, 9, 30, 0, 123456),
            "quando_utc": datetime(2026, 12, 14, 9, 30, tzinfo=UTC),
        },
    )
    assert db.fetch_one("SELECT * FROM eventi") == {
        "giorno": "2026-12-14",
        "quando": "2026-12-14 09:30:00.123456",
        "quando_utc": "2026-12-14 09:30:00+00:00",
    }
    db.close()


def test_sqlite_in_un_file_usa_wal(tmp_path: Path) -> None:
    """Un file SQLite passa al modo WAL; in memoria non serve (e non si può)."""
    db = Database(f"sqlite:///{tmp_path / 'app.sqlite3'}").connect()
    assert db.fetch_value("PRAGMA journal_mode") == "wal"
    db.close()
    memoria = Database("sqlite:///:memory:").connect()
    assert memoria.fetch_value("PRAGMA journal_mode") == "memory"
    memoria.close()


def test_sqlite_chi_legge_non_blocca_chi_scrive(tmp_path: Path) -> None:
    """#44: la connessione che ha solo letto tiene aperta la sua transazione (autocommit=False).

    Senza WAL il commit di un'altra connessione sullo stesso file aspetterebbe 5 secondi e
    finirebbe con "database is locked": è quello che succedeva alla coda nel database, che
    salva il job con una connessione sua, quando chi la chiamava aveva appena letto.
    """
    database = Database(f"sqlite:///{tmp_path / 'app.sqlite3'}")
    setup = database.connect()
    setup.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, payload TEXT)")
    setup.commit()
    setup.close()

    chi_legge = database.connect()
    assert chi_legge.fetch_value("SELECT COUNT(*) FROM jobs") == 0  # la transazione resta aperta
    chi_scrive = database.connect()
    chi_scrive.execute("PRAGMA busy_timeout = 100")  # se fosse bloccato, lo si sa subito
    chi_scrive.insert("jobs", {"payload": "{}"})
    chi_scrive.commit()

    assert chi_scrive.fetch_value("SELECT COUNT(*) FROM jobs") == 1
    chi_legge.close()
    chi_scrive.close()


def test_sqlite_attiva_le_chiavi_esterne() -> None:
    """SQLite le ignora se non si chiede a ogni connessione: il driver di Remige lo fa."""
    db = Database("sqlite:///:memory:").connect()
    assert db.fetch_value("PRAGMA foreign_keys") == 1
    db.execute("CREATE TABLE teams (id INTEGER PRIMARY KEY)")
    db.execute("CREATE TABLE users (team_id INTEGER REFERENCES teams (id))")
    with pytest.raises(ForeignKeyViolation):
        db.execute("INSERT INTO users VALUES (9)")
    db.close()
