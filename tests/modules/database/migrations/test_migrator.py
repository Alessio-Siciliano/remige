"""Il Migrator: esecuzione a batch, rollback, refresh/fresh ed errori."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, DatabaseProvider, MigrationError
from remige.modules.database import Connection, Migrator, Params

from .helpers import (
    AGGIUNGI_EMAIL,
    CREA_ORDINI,
    CREA_UTENTI,
    EMAIL,
    ORDINI,
    UTENTI,
    Progetto,
    migrazione,
)

# -- esecuzione e rollback ------------------------------------------------------------


def test_migrate_esegue_in_ordine_e_una_volta_sola(progetto: Progetto) -> None:
    progetto.scrivi(EMAIL, AGGIUNGI_EMAIL)  # dipende dalla prima: l'ordine conta
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        assert progetto.migrator().migrate() == [UTENTI, EMAIL]
        assert progetto.migrator().migrate() == []  # niente di nuovo
        assert progetto.migrator().ran() == {UTENTI: 1, EMAIL: 1}
    assert progetto.tabelle() == ["users"]


def test_ogni_migrate_crea_un_batch_e_rollback_annulla_l_ultimo(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
    progetto.scrivi(ORDINI, CREA_ORDINI)
    with progetto.app.scope():
        progetto.migrator().migrate()
        assert progetto.migrator().ran() == {UTENTI: 1, ORDINI: 2}
    assert progetto.tabelle() == ["orders", "users"]

    with progetto.app.scope():
        assert progetto.migrator().rollback() == [ORDINI]
        assert progetto.migrator().pending() == [ORDINI]
    assert progetto.tabelle() == ["users"]


def test_rollback_con_step_annulla_le_ultime_n_migrazioni(progetto: Progetto) -> None:
    """``--step N`` conta le migrazioni, non i batch."""
    progetto.scrivi(UTENTI, CREA_UTENTI)
    progetto.scrivi(EMAIL, AGGIUNGI_EMAIL)
    progetto.scrivi(ORDINI, CREA_ORDINI)
    with progetto.app.scope():
        progetto.migrator().migrate()  # tutte nel batch 1
        assert progetto.migrator().rollback(steps=2) == [ORDINI, EMAIL]
        assert progetto.migrator().ran() == {UTENTI: 1}
        with pytest.raises(ValueError, match="almeno 1"):
            progetto.migrator().rollback(steps=0)


def test_migrate_con_step_mette_ogni_migrazione_nel_suo_batch(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    progetto.scrivi(ORDINI, CREA_ORDINI)
    with progetto.app.scope():
        progetto.migrator().migrate(step=True)
        assert progetto.migrator().ran() == {UTENTI: 1, ORDINI: 2}
        assert progetto.migrator().rollback() == [ORDINI]  # l'ultimo batch è una sola migrazione


def test_reset_e_refresh(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
    progetto.scrivi(ORDINI, CREA_ORDINI)
    with progetto.app.scope():
        progetto.migrator().migrate()
        assert progetto.migrator().refresh() == ([ORDINI, UTENTI], [UTENTI, ORDINI])
        assert progetto.migrator().ran() == {UTENTI: 1, ORDINI: 1}
        assert progetto.migrator().refresh(steps=1) == ([ORDINI], [ORDINI])
        assert progetto.migrator().reset() == [ORDINI, UTENTI]
        assert progetto.migrator().reset() == []
    assert progetto.tabelle() == []


def test_fresh_elimina_tutte_le_tabelle_senza_usare_down(progetto: Progetto) -> None:
    rotta_in_down = migrazione(
        "CreaUtenti", 'db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")', 'raise RuntimeError("mai")'
    )
    progetto.scrivi(UTENTI, rotta_in_down)
    with progetto.app.scope():
        progetto.migrator().migrate()
        db = progetto.app.resolve(Connection)
        db.execute("CREATE TABLE temporanea (id INTEGER)")  # creata a mano, fuori dalle migrazioni
        db.commit()
        eliminate, eseguite = progetto.migrator().fresh()
    assert {"users", "temporanea", progetto.tabella} <= set(eliminate)
    assert eseguite == [UTENTI]
    assert progetto.tabelle() == ["users"]


def test_migrazione_fallita_annulla_le_sue_modifiche_e_ferma_le_successive(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    crea_e_fallisci = 'db.execute("CREATE TABLE temporanea (id INTEGER)")\nraise RuntimeError("boom")'
    progetto.scrivi("2026_01_02_000000_rotta", migrazione("Rotta", crea_e_fallisci))
    progetto.scrivi(ORDINI, CREA_ORDINI)
    with progetto.app.scope(), pytest.raises(MigrationError, match="rotta.*boom"):
        progetto.migrator().migrate()
    # la prima resta, la tabella della migrazione fallita no, la terza non è partita
    assert progetto.tabelle() == ["users"]
    with progetto.app.scope():
        assert progetto.migrator().pending() == ["2026_01_02_000000_rotta", ORDINI]


def test_status(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
    progetto.scrivi(ORDINI, CREA_ORDINI)
    with progetto.app.scope():
        stati = {s.name: (s.ran, s.batch) for s in progetto.migrator().status()}
    assert stati == {UTENTI: (True, 1), ORDINI: (False, None)}


# -- errori ---------------------------------------------------------------------------


def test_cartella_mancante_non_e_un_errore(progetto: Progetto) -> None:
    with progetto.app.scope():
        assert progetto.migrator().migrate() == []
        assert progetto.migrator().status() == []


def test_file_non_validi(progetto: Progetto) -> None:
    progetto.scrivi("_helper", "X = 1")  # ignorato: inizia con "_"
    progetto.scrivi("2026_01_01_000000_vuota", "X = 1")
    with progetto.app.scope(), pytest.raises(MigrationError, match="una sola sottoclasse"):
        progetto.migrator().migrate()
    (progetto.cartella / "2026_01_01_000000_vuota.py").unlink()
    progetto.scrivi("2026-01-01 con spazi", CREA_UTENTI)
    with progetto.app.scope(), pytest.raises(MigrationError, match="non valido"):
        progetto.migrator().migrate()


@pytest.mark.parametrize(
    ("up", "down", "operazione"),
    [("super().up(db)", "pass", "migrate"), ("pass", "super().down(db)", "rollback")],
)
def test_migrazione_senza_up_o_down(progetto: Progetto, up: str, down: str, operazione: str) -> None:
    progetto.scrivi("2026_01_01_000000_incompleta", migrazione("Incompleta", up, down))
    with progetto.app.scope():
        if operazione == "rollback":
            progetto.migrator().migrate()
        with pytest.raises(MigrationError, match="up|down"):
            getattr(progetto.migrator(), operazione)()


def test_file_cancellato_dopo_l_esecuzione(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
    (progetto.cartella / f"{UTENTI}.py").unlink()
    with progetto.app.scope(), pytest.raises(MigrationError, match="non esiste più"):
        progetto.migrator().rollback()


def test_tabella_con_nome_non_valido(tmp_path: Path) -> None:
    config = Config(
        {"DATABASE_URL": "sqlite:///:memory:", "MIGRATIONS_TABLE": "migrations; DROP TABLE users"}
    )
    app = Application(providers=[DatabaseProvider], config=config)
    with app.scope(), pytest.raises(MigrationError, match="MIGRATIONS_TABLE"):
        app.resolve(Migrator)


def test_fresh_su_un_database_non_supportato(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = Config({"DATABASE_URL": f"sqlite:///{tmp_path / 'x.db'}"})
    app = Application(providers=[DatabaseProvider], config=config)
    with app.scope():
        migrator = app.resolve(Migrator)
        monkeypatch.setattr(migrator.database, "scheme", "mysql")
        with pytest.raises(MigrationError, match="non è supportato"):
            migrator.fresh()


def test_fresh_che_fallisce_annulla_tutto(progetto: Progetto) -> None:
    class ConnessioneRotta(Connection):
        def execute(self, sql: str, params: Params = ()) -> Any:
            if sql.startswith("DROP"):
                raise RuntimeError("permesso negato")
            return super().execute(sql, params)

    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
        migrator = progetto.migrator()
        migrator.db = ConnessioneRotta(migrator.db.raw)
        with pytest.raises(MigrationError, match="permesso negato"):
            migrator.fresh()
    assert progetto.tabelle() == ["users"]


def test_fresh_su_postgres_usa_pg_tables_e_cascade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Il ramo PostgreSQL di ``fresh()``, con una connessione finta: nessun server vero."""

    class ConnessioneFinta(Connection):
        def __init__(self) -> None:
            self.eseguite: list[str] = []

        def fetch_all(self, sql: str, params: Params = ()) -> list[dict[str, Any]]:
            self.eseguite.append(sql)
            return [{"name": "users"}, {"name": 'strano"nome'}] if "pg_tables" in sql else []

        def execute(self, sql: str, params: Params = ()) -> Any:
            self.eseguite.append(sql)

        def commit(self) -> None:
            self.eseguite.append("COMMIT")

    app = Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": "sqlite:///:memory:"}))
    with app.scope():
        migrator = app.resolve(Migrator)
    monkeypatch.setattr(migrator.database, "scheme", "postgresql")
    finta = ConnessioneFinta()
    migrator.db = finta
    monkeypatch.setattr(migrator, "migrate", lambda: [])

    assert migrator.fresh() == (["users", 'strano"nome'], [])
    assert finta.eseguite[1:] == [
        'DROP TABLE IF EXISTS "users" CASCADE',
        'DROP TABLE IF EXISTS "strano""nome" CASCADE',
        "COMMIT",
    ]
