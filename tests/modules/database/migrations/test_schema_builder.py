"""Lo schema builder nelle migrazioni: ``self.schema``, ``--pretend`` e le chiavi esterne su SQLite."""

from __future__ import annotations

from typing import Any

import pytest

from remige import MigrationError
from remige.modules.database import Connection, Migration

from .helpers import Progetto, migrazione

CREA = migrazione(
    "CreaTabelle",
    'with self.schema.create("teams") as table:\n'
    "    table.id()\n"
    '    table.string("nome")\n'
    'with self.schema.create("users") as table:\n'
    "    table.id()\n"
    '    table.foreign_id("team_id").references("teams").cascade_on_delete()\n'
    '    table.text("prezzo").nullable()',
    'with self.schema.table("users") as table:\n'
    "                    table.drop()\n"
    '                with self.schema.table("teams") as table:\n'
    "                    table.drop()",  # down() è riindentato
)
CAMBIA = migrazione(
    "CambiaTabelle",
    'with self.schema.table("teams") as table:\n'
    '    table.string("nome", 50).change()\n'
    'with self.schema.table("users") as table:\n'
    '    table.integer("prezzo").nullable().change().using("trim(prezzo)")',
    'with self.schema.table("users") as table:\n                    table.text("prezzo").nullable().change()',
)
PRIMA = "2026_01_01_000000_crea_tabelle"
DOPO = "2026_01_02_000000_cambia_tabelle"


def disattiva_chiavi_esterne(db: Connection) -> None:
    raw: Any = db.raw
    raw.autocommit = True
    raw.execute("PRAGMA foreign_keys = OFF")
    raw.autocommit = False


def test_le_migrazioni_usano_lo_schema_builder(progetto: Progetto) -> None:
    progetto.scrivi(PRIMA, CREA)
    progetto.scrivi(DOPO, CAMBIA)
    with progetto.app.scope():
        assert progetto.migrator().migrate() == [PRIMA, DOPO]
        db = progetto.app.resolve(Connection)
        assert (
            db.fetch_value("SELECT type FROM pragma_table_info('users') WHERE name = 'prezzo'") == "INTEGER"
        )
        assert progetto.migrator().rollback() == [DOPO, PRIMA]
    assert progetto.tabelle() == []


def test_pretend_mostra_anche_la_ricostruzione(progetto: Progetto) -> None:
    progetto.scrivi(PRIMA, CREA)
    progetto.scrivi(DOPO, CAMBIA)
    with progetto.app.scope():
        [(_, crea), (_, cambia)] = progetto.migrator().pretend_migrate()  # la seconda vede la prima
        assert crea[0].startswith('CREATE TABLE "teams"')
        assert cambia[0].startswith('CREATE TABLE "__remige_tmp_teams"')
        copia = 'INSERT INTO "__remige_tmp_users" ("id", "team_id", "prezzo") '
        assert copia + 'SELECT "id", "team_id", trim(prezzo)' in "\n".join(cambia)
    assert progetto.tabelle() == []  # il database vero non è stato toccato


def test_con_le_chiavi_esterne_attive_la_ricostruzione_non_cancella_a_cascata(progetto: Progetto) -> None:
    progetto.scrivi(PRIMA, CREA)
    with progetto.app.scope():
        db = progetto.app.resolve(Connection)
        assert db.fetch_value("PRAGMA foreign_keys") == 1  # attive di default
        progetto.migrator().migrate()
        db.execute("INSERT INTO teams (nome) VALUES ('a')")
        db.execute("INSERT INTO users (team_id, prezzo) VALUES (1, ' 3 ')")
        db.commit()
        progetto.scrivi(DOPO, CAMBIA)  # ricostruisce teams, che users riferisce con ON DELETE CASCADE
        progetto.migrator().migrate()
        assert db.fetch_all("SELECT team_id, prezzo FROM users") == [{"team_id": 1, "prezzo": 3}]
        assert db.fetch_value("PRAGMA foreign_keys") == 1  # di nuovo attive


def test_una_migrazione_che_rompe_i_riferimenti_fallisce(progetto: Progetto) -> None:
    progetto.scrivi(PRIMA, CREA)
    rotta = migrazione("Rotta", 'db.execute("INSERT INTO users (team_id) VALUES (99)")')
    progetto.scrivi(DOPO, rotta)
    with progetto.app.scope():
        db = progetto.app.resolve(Connection)
        with pytest.raises(MigrationError, match="1 riferimento rotto.*'users' riferisce 'teams'"):
            progetto.migrator().migrate()
        assert db.fetch_value("SELECT count(*) FROM users") == 0  # annullata
        assert progetto.migrator().pending() == [DOPO]
        assert db.fetch_value("PRAGMA foreign_keys") == 1


def test_con_le_chiavi_esterne_spente_nessun_controllo(progetto: Progetto) -> None:
    """Chi le spegne sulla connessione le trova spente: il Migrator non le tocca e non controlla."""
    progetto.scrivi(PRIMA, CREA)
    progetto.scrivi(DOPO, migrazione("Rotta", 'db.execute("INSERT INTO users (team_id) VALUES (99)")'))
    with progetto.app.scope():
        db = progetto.app.resolve(Connection)
        disattiva_chiavi_esterne(db)
        assert progetto.migrator().migrate() == [PRIMA, DOPO]
        assert db.fetch_value("SELECT team_id FROM users") == 99
        assert db.fetch_value("PRAGMA foreign_keys") == 0


def test_schema_c_e_solo_con_il_migrator() -> None:
    with pytest.raises(MigrationError, match="solo quando la migrazione la esegue il Migrator"):
        _ = Migration().schema


def test_un_database_senza_dialetto(progetto_finto: Progetto) -> None:
    progetto_finto.scrivi(PRIMA, CREA)
    with (
        progetto_finto.app.scope(),
        pytest.raises(MigrationError, match="non ha un dialetto per il database 'finto'"),
    ):
        progetto_finto.migrator().pretend_migrate()


def test_su_un_altro_database_le_migrazioni_non_toccano_le_chiavi_esterne(progetto_finto: Progetto) -> None:
    progetto_finto.scrivi(PRIMA, migrazione("Crea", 'db.execute("CREATE TABLE t (x INTEGER)")'))
    with progetto_finto.app.scope():
        assert progetto_finto.migrator().migrate() == [PRIMA]


def test_pretend_con_una_tabella_virtuale(progetto: Progetto) -> None:
    with progetto.app.scope():
        db = progetto.app.resolve(Connection)
        db.execute("CREATE VIRTUAL TABLE ricerca USING fts5(testo)")  # crea da sola le sue tabelle interne
        db.commit()
    progetto.scrivi(PRIMA, CREA)
    with progetto.app.scope():
        [(_, sql)] = progetto.migrator().pretend_migrate()
    assert sql[0].startswith('CREATE TABLE "teams"')
