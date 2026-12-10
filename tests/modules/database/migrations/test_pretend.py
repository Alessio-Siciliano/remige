"""``--pretend``: l'SQL che le migrazioni eseguirebbero, senza toccare il database."""

from __future__ import annotations

import pytest

from remige import MigrationError

from .helpers import CREA_UTENTI, EMAIL, UTENTI, Progetto, migrazione


def test_pretend_migrate_mostra_l_sql_e_non_esegue_nulla(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        assert progetto.migrator().pretend_migrate() == [
            (UTENTI, ["CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)"])
        ]
    assert progetto.tabelle() == []  # nemmeno la tabella delle migrazioni
    with progetto.app.scope():
        assert progetto.migrator().pending() == [UTENTI]


def test_pretend_mostra_i_parametri_e_le_letture_danno_risultati_vuoti(progetto: Progetto) -> None:
    corpo = (
        'assert db.fetch_all("SELECT * FROM users") == []\n'
        'assert db.fetch_one("SELECT 1") is None\n'
        'db.execute("""\n    UPDATE users\n    SET name = ?\n""", ("Ada",))\n'
        "db.commit()\ndb.rollback()\ndb.close()"
    )
    progetto.scrivi(EMAIL, migrazione("Aggiorna", corpo))
    with progetto.app.scope():
        [(_, sql)] = progetto.migrator().pretend_migrate()
    assert sql == ["SELECT * FROM users", "SELECT 1", "UPDATE users\nSET name = ?  -- parametri: ('Ada',)"]


def test_pretend_rollback(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
        assert progetto.migrator().pretend_rollback() == [(UTENTI, ["DROP TABLE users"])]
        assert progetto.migrator().pretend_rollback(steps=5) == [(UTENTI, ["DROP TABLE users"])]
    assert progetto.tabelle() == ["users"]  # ancora lì


def test_pretend_con_una_migrazione_che_fallisce(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, migrazione("Rotta", 'raise RuntimeError("boom")'))
    with progetto.app.scope(), pytest.raises(MigrationError, match="boom"):
        progetto.migrator().pretend_migrate()


def test_pretend_rollback_con_il_file_cancellato(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
    (progetto.cartella / f"{UTENTI}.py").unlink()
    with progetto.app.scope(), pytest.raises(MigrationError, match="non esiste più"):
        progetto.migrator().pretend_rollback()
