"""``--pretend``: l'SQL che le migrazioni eseguirebbero, senza toccare il database."""

from __future__ import annotations

import sqlite3
import textwrap

import pytest

from remige import MigrationError
from remige.modules.database import Connection

from .helpers import CREA_UTENTI, EMAIL, UTENTI, Progetto, migrazione

#: una migrazione con parametri: nel file SQL diventano letterali.
DATI = migrazione(
    "Dati",
    'db.insert("users", [{"id": 1, "name": "O\'Brien"}])\n'
    'db.execute("UPDATE users SET name = ? WHERE id = ?", ("Ada è qui", 1))',
    'db.execute("DELETE FROM users")',
)


def test_pretend_migrate_mostra_l_sql_e_non_esegue_nulla(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        assert progetto.migrator().pretend_migrate() == [
            (UTENTI, ["CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)"])
        ]
    assert progetto.tabelle() == []  # nemmeno la tabella delle migrazioni
    with progetto.app.scope():
        assert progetto.migrator().pending() == [UTENTI]


def test_pretend_su_sqlite_usa_lo_schema_senza_i_dati(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
        db = progetto.app.resolve(Connection)
        db.execute("INSERT INTO users (name) VALUES ('Ada')")
        db.commit()
    corpo = (
        'assert db.fetch_all("SELECT * FROM users") == []\n'
        'db.execute("""\n    UPDATE users\n    SET name = ?\n""", ("Grace",))\n'
        "db.commit()\ndb.rollback()\ndb.close()"
    )
    progetto.scrivi(EMAIL, migrazione("Aggiorna", corpo))
    with progetto.app.scope():
        [(_, sql)] = progetto.migrator().pretend_migrate()
        assert progetto.app.resolve(Connection).fetch_all("SELECT name FROM users") == [{"name": "Ada"}]
    assert sql == ["SELECT * FROM users", "UPDATE users\nSET name = ?  -- parametri: ('Grace',)"]


def test_pretend_senza_sqlite_registra_soltanto(progetto_finto: Progetto) -> None:
    corpo = (
        'assert db.fetch_all("SELECT * FROM users") == []\n'
        'assert db.fetch_one("SELECT 1") is None\n'
        'db.execute("CREATE TABLE users (id INTEGER)")\n'
        "db.commit()\ndb.rollback()\ndb.close()"
    )
    progetto_finto.scrivi(EMAIL, migrazione("Aggiorna", corpo))
    with progetto_finto.app.scope():
        [(_, sql)] = progetto_finto.migrator().pretend_migrate()
    assert sql == ["SELECT * FROM users", "SELECT 1", "CREATE TABLE users (id INTEGER)"]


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


# -- --pretend --output: il file SQL ------------------------------------------------------


def test_migrate_script_su_sqlite(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
    progetto.scrivi(EMAIL, DATI)
    with progetto.app.scope():
        sql = progetto.migrator().migrate_script()
    assert sql == textwrap.dedent(f"""\
        -- remige: dialect=sqlite
        -- remige migrate --pretend --output: 1 migrazione.

        PRAGMA foreign_keys = OFF;
        BEGIN;
        CREATE TABLE IF NOT EXISTS migrations (migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL);

        -- {EMAIL}
        INSERT INTO "users" ("id", "name") VALUES (1, 'O''Brien');
        UPDATE users SET name = 'Ada è qui' WHERE id = 1;
        INSERT INTO migrations (migration, batch) VALUES ('{EMAIL}', 2);

        COMMIT;
        PRAGMA foreign_keys = ON;
        """)
    with progetto.app.scope():
        assert progetto.migrator().pending() == [EMAIL]  # il file non è stato eseguito

    # eseguito con sqlite3, fa quello che avrebbe fatto migrate
    db = sqlite3.connect(progetto.cartella.parent / "test.db")
    db.executescript(sql)
    db.close()
    with progetto.app.scope():
        assert progetto.migrator().ran() == {UTENTI: 1, EMAIL: 2}
        assert progetto.app.resolve(Connection).fetch_all("SELECT * FROM users") == [
            {"id": 1, "name": "Ada è qui"}
        ]


def test_migrate_script_senza_migrazioni_da_eseguire(progetto: Progetto) -> None:
    with progetto.app.scope():
        sql = progetto.migrator().migrate_script("sqlite")
    assert "-- remige migrate --pretend --output: 0 migrazioni." in sql
    assert sql.endswith(
        "BEGIN;\nCREATE TABLE IF NOT EXISTS migrations "
        "(migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL);\n\n"
        "COMMIT;\nPRAGMA foreign_keys = ON;\n"
    )


def test_migrate_script_per_un_altro_database_contiene_tutte_le_migrazioni(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
    progetto.scrivi(EMAIL, DATI)
    with progetto.app.scope():
        sql = progetto.migrator().migrate_script("postgresql")
    assert sql == textwrap.dedent(f"""\
        -- remige: dialect=postgresql
        -- remige migrate --pretend --output: 2 migrazioni.

        BEGIN;
        CREATE TABLE IF NOT EXISTS migrations (migration VARCHAR(255) PRIMARY KEY, batch INTEGER NOT NULL);

        -- {UTENTI}
        CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT);
        INSERT INTO migrations (migration, batch) VALUES ('{UTENTI}', 1);

        -- {EMAIL}
        INSERT INTO "users" ("id", "name") VALUES (1, 'O''Brien');
        UPDATE users SET name = 'Ada è qui' WHERE id = 1;
        INSERT INTO migrations (migration, batch) VALUES ('{EMAIL}', 1);

        COMMIT;
        """)
    assert "PRAGMA" not in sql


def test_migrate_script_per_sqlite_da_un_altro_database_parte_da_vuoto(
    progetto: Progetto, monkeypatch: pytest.MonkeyPatch
) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()  # users c'è già nel database vero
        migrator = progetto.migrator()
        monkeypatch.setattr(migrator.database, "scheme", "postgresql")
        sql = migrator.migrate_script("sqlite")
    assert "-- remige: dialect=sqlite\n" in sql
    assert "PRAGMA foreign_keys = OFF;" in sql
    # nella copia vuota la CREATE TABLE riesce, ed è registrata nel primo batch
    assert (
        f"CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT);\n"
        f"INSERT INTO migrations (migration, batch) VALUES ('{UTENTI}', 1);" in sql
    )


def test_pretend_migrate_per_un_altro_database(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
    progetto.scrivi(EMAIL, DATI)
    with progetto.app.scope():
        assert progetto.migrator().pretend_migrate() == [
            (
                EMAIL,
                [
                    'INSERT INTO "users" ("id", "name") VALUES (?, ?)  -- parametri: [1, "O\'Brien"]',
                    "UPDATE users SET name = ? WHERE id = ?  -- parametri: ('Ada è qui', 1)",
                ],
            )
        ]
        altro = progetto.migrator().pretend_migrate("postgresql")
    assert [nome for nome, _ in altro] == [UTENTI, EMAIL]
    assert (
        altro[1][1][0] == 'INSERT INTO "users" ("id", "name") VALUES (%s, %s)  -- parametri: [1, "O\'Brien"]'
    )
    assert progetto.tabelle() == ["users"]


def test_rollback_script(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    progetto.scrivi(EMAIL, DATI)
    with progetto.app.scope():
        progetto.migrator().migrate()
        assert progetto.migrator().rollback_script(steps=1) == textwrap.dedent(f"""\
            -- remige: dialect=sqlite
            -- remige migrate:rollback --pretend --output: 1 migrazione.

            PRAGMA foreign_keys = OFF;
            BEGIN;

            -- {EMAIL}
            DELETE FROM users;
            DELETE FROM migrations WHERE migration = '{EMAIL}';

            COMMIT;
            PRAGMA foreign_keys = ON;
            """)
        sql = progetto.migrator().rollback_script()
    assert "2 migrazioni." in sql
    assert sql.index(f"-- {EMAIL}") < sql.index(f"-- {UTENTI}")
    db = sqlite3.connect(progetto.cartella.parent / "test.db")
    db.executescript(sql)
    db.close()
    assert progetto.tabelle() == []
    with progetto.app.scope():
        assert progetto.migrator().ran() == {}
