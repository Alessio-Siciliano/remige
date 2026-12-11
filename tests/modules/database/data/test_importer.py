"""DataImporter: un file SQL eseguito in un'unica transazione, solo sul database per cui è scritto."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from remige import DataTransferError
from remige.modules.database import Connection, Database
from remige.modules.database.data import DataImporter

from .conftest import crea_tabelle

FILE = """\
-- remige: dialect=sqlite
PRAGMA foreign_keys = OFF;
BEGIN;
CREATE TABLE t (a INTEGER);
INSERT INTO t VALUES (1);
INSERT INTO t VALUES (2);
COMMIT;
PRAGMA foreign_keys = ON;
"""


def _tabelle(db: Connection) -> list[str]:
    righe = db.fetch_all("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")
    return [riga["name"] for riga in righe]


def test_esegue_e_conta_le_istruzioni(vuoto: Connection) -> None:
    assert DataImporter(vuoto, "sqlite").run(FILE) == 3  # senza transazione e PRAGMA
    assert vuoto.fetch_all("SELECT a FROM t") == [{"a": 1}, {"a": 2}]
    vuoto.rollback()  # già confermato
    assert vuoto.fetch_value("SELECT count(*) FROM t") == 2


def test_un_errore_annulla_tutto(vuoto: Connection) -> None:
    sql = "CREATE TABLE t (a INTEGER);\nINSERT INTO t VALUES (1);\nINSERT INTO nessuna VALUES (1);"
    with pytest.raises(DataTransferError, match=r"Import di dati\.sql fallito \(istruzione 3\): .*nessuna"):
        DataImporter(vuoto, "sqlite").run(sql, source="dati.sql")
    assert _tabelle(vuoto) == []


def test_file_per_un_altro_database(vuoto: Connection) -> None:
    sql = FILE.replace("dialect=sqlite", "dialect=postgresql")
    with pytest.raises(DataTransferError, match=r"x\.sql è SQL per postgresql, ma il database è sqlite") as e:
        DataImporter(vuoto, "sqlite").run(sql, source="x.sql")
    assert "--dialect sqlite" in str(e.value)
    assert _tabelle(vuoto) == []  # fermo prima di eseguire


def test_dialect_da_riga_di_comando_vince_sull_intestazione(vuoto: Connection) -> None:
    sql = FILE.replace("dialect=sqlite", "dialect=postgresql")
    assert DataImporter(vuoto, "sqlite").run(sql, dialect="sqlite") == 3
    with pytest.raises(DataTransferError, match="SQL per postgresql"):
        DataImporter(vuoto, "sqlite").run(FILE, dialect="postgres")


def test_database_sconosciuto(vuoto: Connection) -> None:
    with pytest.raises(
        DataTransferError, match=r"SQL: database 'mysql' sconosciuto \(disponibili: postgres,"
    ):
        DataImporter(vuoto, "sqlite").run("SELECT 1", dialect="mysql")


def test_senza_intestazione_si_esegue(vuoto: Connection) -> None:
    assert DataImporter(vuoto, "sqlite").run("CREATE TABLE t (a INTEGER)") == 1
    assert _tabelle(vuoto) == ["t"]


def test_altri_database_senza_controllo_delle_chiavi_esterne(vuoto: Connection) -> None:
    """Fuori da SQLite le chiavi esterne non si sospendono (il database qui è un SQLite qualsiasi)."""
    sql = FILE.replace("dialect=sqlite", "dialect=postgresql")
    assert DataImporter(vuoto, "postgresql").run(sql) == 3
    assert vuoto.fetch_value("SELECT count(*) FROM t") == 2


@pytest.fixture
def con_chiavi_esterne() -> Iterator[Connection]:
    """SQLite (chiavi esterne attive, il default) con le tabelle squadre/utenti, vuote."""
    db = Database("sqlite:///:memory:").connect()
    crea_tabelle(db)
    db.commit()
    yield db
    db.close()


def test_chiavi_esterne_sospese_durante_l_import(con_chiavi_esterne: Connection) -> None:
    db = con_chiavi_esterne
    # l'utente prima della sua squadra: con il controllo attivo fallirebbe subito
    sql = (
        "INSERT INTO users (id, name, points, team_id) VALUES (1, 'Ada', 1, 7);\n"
        "INSERT INTO teams (id, name) VALUES (7, 'Blu');"
    )
    assert DataImporter(db, "sqlite").run(sql) == 2
    assert db.fetch_value("PRAGMA foreign_keys") == 1  # ripristinato
    assert db.fetch_value("SELECT team_id FROM users") == 7


def test_riferimenti_rotti_alla_fine_annullano_l_import(con_chiavi_esterne: Connection) -> None:
    db = con_chiavi_esterne
    sql = (
        "INSERT INTO teams (id, name) VALUES (1, 'Blu');\n"
        "INSERT INTO users (name, points, team_id) VALUES ('Ada', 1, 9);"
    )
    # il controllo finale non è un'istruzione: niente numero
    with pytest.raises(DataTransferError, match=r"^Import di SQL fallito: 1 riferimento rotto"):
        DataImporter(db, "sqlite").run(sql)
    assert db.fetch_value("SELECT count(*) FROM teams") == 0
    assert db.fetch_value("PRAGMA foreign_keys") == 1


def test_errore_prima_di_ogni_istruzione_senza_numero(con_chiavi_esterne: Connection) -> None:
    """Riferimenti già rotti e un file senza istruzioni: fallisce il controllo finale, non un'istruzione."""
    db = con_chiavi_esterne
    db.raw.autocommit = True  # type: ignore[attr-defined]
    db.execute("PRAGMA foreign_keys = OFF")
    db.execute("INSERT INTO users (name, points, team_id) VALUES ('Ada', 1, 9)")
    db.execute("PRAGMA foreign_keys = ON")
    db.raw.autocommit = False  # type: ignore[attr-defined]
    with pytest.raises(DataTransferError, match=r"^Import di SQL fallito: 1 riferimento rotto"):
        DataImporter(db, "sqlite").run("-- solo un commento\nBEGIN;\nCOMMIT;")


def test_piu_file_in_un_unica_transazione(con_chiavi_esterne: Connection) -> None:
    db = con_chiavi_esterne
    file = [
        ("001_teams.sql", "INSERT INTO teams (id, name) VALUES (1, 'Blu');"),
        (
            "002_users.sql",
            "INSERT INTO users (name, points, team_id) VALUES ('Ada', 1, 1);\nINSERT INTO x VALUES (1);",
        ),
    ]
    with pytest.raises(DataTransferError, match=r"^Import di 002_users\.sql fallito \(istruzione 2\)"):
        DataImporter(db, "sqlite").run_scripts(file, name="export")
    assert db.fetch_value("SELECT count(*) FROM teams") == 0  # nemmeno il primo file resta

    file[1] = ("002_users.sql", "INSERT INTO users (name, points, team_id) VALUES ('Ada', 1, 9);")
    with pytest.raises(DataTransferError, match=r"^Import di export fallito: 1 riferimento rotto"):
        DataImporter(db, "sqlite").run_scripts(file, name="export")

    file[1] = ("002_users.sql", "-- remige: dialect=postgresql\nSELECT 1;")
    with pytest.raises(DataTransferError, match=r"002_users\.sql è SQL per postgresql"):
        DataImporter(db, "sqlite").run_scripts(file)
    assert db.fetch_value("SELECT count(*) FROM teams") == 0  # controllato prima di eseguire il primo
