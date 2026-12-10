"""``make:migration``: il nome del file e il modello precompilato dal nome."""

from __future__ import annotations

from datetime import datetime

import pytest

from remige import MigrationError

from .helpers import Progetto


def test_make_crea_un_file_pronto(progetto: Progetto) -> None:
    adesso = datetime(2026, 12, 10, 15, 30, 0)
    with progetto.app.scope():
        file = progetto.migrator().make("crea_utenti", now=adesso)
        assert file.name == "2026_12_10_153000_crea_utenti.py"
        assert "class CreaUtenti(Migration):" in file.read_text()
        with pytest.raises(MigrationError, match="esiste già"):
            progetto.migrator().make("crea_utenti", now=adesso)


@pytest.mark.parametrize("nome", ["CreaUtenti", "crea utenti", "1_crea", "../fuori"])
def test_make_rifiuta_i_nomi_non_validi(progetto: Progetto, nome: str) -> None:
    with progetto.app.scope(), pytest.raises(MigrationError, match="non valido"):
        progetto.migrator().make(nome)


@pytest.mark.parametrize(
    ("nome", "atteso"),
    [
        ("create_flights_table", "CREATE TABLE flights"),
        ("crea_tabella_voli", "CREATE TABLE voli"),
        ("add_votes_to_users_table", "ALTER TABLE users ADD COLUMN"),
        ("remove_votes_from_users_table", "ALTER TABLE users ADD COLUMN"),
        ("pulisci_dati", 'db.execute("...")'),
    ],
)
def test_make_capisce_la_tabella_dal_nome(progetto: Progetto, nome: str, atteso: str) -> None:
    with progetto.app.scope():
        assert atteso in progetto.migrator().make(nome).read_text()


def test_il_file_generato_funziona(progetto: Progetto) -> None:
    with progetto.app.scope():
        progetto.migrator().make("create_prodotti_table")
        assert progetto.migrator().migrate() != []
    assert progetto.tabelle() == ["prodotti"]
    with progetto.app.scope():
        progetto.migrator().rollback()
    assert progetto.tabelle() == []
