"""Il Migrator: esecuzione a batch, rollback, refresh/fresh ed errori."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, DatabaseProvider, MigrationError
from remige.modules.database import Connection, Database, Migrator, Params, PostgresDialect, Schema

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
    with progetto.app.scope(), pytest.raises(MigrationError) as errore:
        progetto.migrator().migrate()
    assert str(errore.value) == "La migrazione '2026_01_02_000000_rotta' (up) è fallita: boom"
    # la prima resta, la tabella della migrazione fallita no, la terza non è partita
    assert progetto.tabelle() == ["users"]
    with progetto.app.scope():
        assert progetto.migrator().pending() == ["2026_01_02_000000_rotta", ORDINI]


@pytest.mark.parametrize(
    ("modifica", "errore", "suggerimento"),
    [
        (
            'table.integer("age")',
            "Valore obbligatorio mancante in users.age.",
            "Le righe già nella tabella hanno bisogno di un valore: a una colonna nuova dai un"
            " default(...) o nullable(); prima di rendere obbligatoria una colonna con change(),"
            " riempi le righe in cui è vuota.",
        ),
        (
            'table.unique("name")',
            "Valore già presente in users.name.",
            "Se aggiungi un vincolo unico o una chiave primaria, le righe già nella tabella hanno"
            " dei valori ripetuti: sistemali prima del vincolo.",
        ),
        (
            'table.check("length(name) > 3", name="name_length")',
            "Vincolo di integrità violato nella tabella users (vincolo name_length).",
            "Se aggiungi un vincolo, le righe già nella tabella non lo rispettano: sistemale prima"
            " del vincolo.",
        ),
    ],
    ids=["not null", "unique", "check"],
)
def test_un_vincolo_che_le_righe_non_rispettano_dice_cosa_fare(
    progetto: Progetto, modifica: str, errore: str, suggerimento: str
) -> None:
    progetto.scrivi(UTENTI, CREA_UTENTI)
    with progetto.app.scope():
        progetto.migrator().migrate()
        db = progetto.app.resolve(Connection)
        db.execute("INSERT INTO users (name) VALUES ('Ada'), ('Ada')")
        db.commit()
    progetto.scrivi(
        "2026_01_02_000000_vincolo",
        migrazione("Vincolo", f'with self.schema.table("users") as table:\n    {modifica}'),
    )
    with progetto.app.scope(), pytest.raises(MigrationError) as caught:
        progetto.migrator().migrate()
    prefisso = "La migrazione '2026_01_02_000000_vincolo' (up) è fallita: "
    assert str(caught.value) == f"{prefisso}{errore} {suggerimento}"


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

        def fetch_all(self, sql: str, params: Params = (), *, into: Any = None) -> Any:
            self.eseguite.append(sql)
            return [{"tablename": "users"}, {"tablename": 'strano"nome'}] if "pg_tables" in sql else []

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
    assert finta.eseguite[1:] == ['DROP TABLE IF EXISTS "users", "strano""nome" CASCADE', "COMMIT"]


# -- generate (schema:import) ---------------------------------------------------------

ADESSO = datetime(2026, 5, 6, 7, 8, 9)
TABELLE = (
    "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, email VARCHAR(80) NOT NULL);\n"
    "CREATE TABLE posts (id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id BIGINT NOT NULL, titolo TEXT, CONSTRAINT posts_user_id_foreign "
    "FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE);\n"
)


def crea_tabelle(progetto: Progetto, sql: str = TABELLE) -> None:
    with progetto.app.scope():
        db = progetto.app.resolve(Connection)
        for istruzione in sql.split(";\n"):
            if istruzione.strip():
                db.execute(istruzione)
        db.commit()


def test_generate_dal_database_la_registra_come_eseguita(progetto: Progetto) -> None:
    progetto.scrivi(UTENTI, CREA_ORDINI.replace("orders", "ordini"))
    with progetto.app.scope():
        progetto.migrator().migrate()
    crea_tabelle(progetto)
    with progetto.app.scope():
        file, tabelle, registrata = progetto.migrator().generate(now=ADESSO)
        assert file == progetto.cartella / "2026_05_06_070809_import_schema.py"
        assert tabelle == ["ordini", "users", "posts"]  # posts dopo users, che riferisce
        assert registrata
        assert progetto.migrator().ran() == {UTENTI: 1, file.stem: 2}
        assert progetto.migrator().pending() == []
    codice = file.read_text()
    assert '"""Le tabelle ordini, users, posts: generata da `remige schema:import`."""' in codice
    assert "class ImportSchema(Migration):" in codice
    assert 'table.big_integer("user_id").references("users").cascade_on_delete()' in codice
    assert '"migrations"' not in codice

    # la migrazione ricrea le tabelle com'erano
    with progetto.app.scope():
        prima = {t: Schema(progetto.app.resolve(Connection), "sqlite").inspect(t) for t in tabelle}
    progetto.cartella.joinpath(f"{UTENTI}.py").unlink()
    with progetto.app.scope():
        assert progetto.migrator().fresh()[1] == [file.stem]
        dopo = {t: Schema(progetto.app.resolve(Connection), "sqlite").inspect(t) for t in tabelle}
    assert dopo == prima


def test_generate_solo_alcune_tabelle(progetto: Progetto) -> None:
    crea_tabelle(progetto)
    with progetto.app.scope():
        file, tabelle, _ = progetto.migrator().generate("create_users_table", ["USERS"], now=ADESSO)
    assert tabelle == ["users"]
    assert file.name == "2026_05_06_070809_create_users_table.py"
    assert "class CreateUsersTable(Migration):" in file.read_text()
    assert "posts" not in file.read_text()


def test_generate_con_tabelle_che_non_ci_sono(progetto: Progetto) -> None:
    with progetto.app.scope(), pytest.raises(MigrationError, match="Nessuna tabella"):
        progetto.migrator().generate()
    crea_tabelle(progetto)
    with progetto.app.scope(), pytest.raises(MigrationError, match="La tabella 'ordini' non esiste"):
        progetto.migrator().generate(tables=["users", "ordini"])
    assert not progetto.cartella.exists()


def test_generate_da_un_file_sql(progetto: Progetto, tmp_path: Path) -> None:
    file = tmp_path / "vecchio.sql"
    file.write_text("-- remige: dialect=sqlite\n" + TABELLE + "INSERT INTO users (email) VALUES ('a');\n")
    with progetto.app.scope():
        migrazione_, tabelle, registrata = progetto.migrator().generate("vecchio", file=file, now=ADESSO)
        assert (tabelle, registrata) == (["users", "posts"], False)
        assert progetto.migrator().pending() == [migrazione_.stem]
    assert progetto.tabelle() == []  # il database non è stato toccato
    with progetto.app.scope():
        assert progetto.migrator().migrate() == [migrazione_.stem]
    assert progetto.tabelle() == ["posts", "users"]


def test_generate_da_un_file_senza_intestazione_con_il_dialetto(progetto: Progetto, tmp_path: Path) -> None:
    file = tmp_path / "vecchio.sql"
    file.write_text(TABELLE)
    with progetto.app.scope():
        _, tabelle, _ = progetto.migrator().generate(tables=["posts"], file=file, dialect="sqlite")
    assert tabelle == ["posts"]


def test_generate_da_un_file_con_errori(progetto: Progetto, tmp_path: Path) -> None:
    file = tmp_path / "rotto.sql"
    file.write_text("CREATE TABLE users (id INTEGER PRIMARY KEY);\nCREATE TABLLE x (y);\n")
    with progetto.app.scope(), pytest.raises(MigrationError, match=r"rotto\.sql: near \"TABLLE\""):
        progetto.migrator().generate(file=file)
    solo_utenti = tmp_path / "utenti.sql"
    solo_utenti.write_text("CREATE TABLE users (id INTEGER PRIMARY KEY);\n")
    # gli errori di lettura arrivano così come sono
    with progetto.app.scope(), pytest.raises(MigrationError, match="La tabella 'posts' non esiste"):
        progetto.migrator().generate(tables=["posts"], file=solo_utenti)


def test_generate_da_un_file_per_un_altro_database(progetto: Progetto, tmp_path: Path) -> None:
    file = tmp_path / "pg.sql"
    file.write_text("-- remige: dialect=postgresql\nCREATE TABLE users (id BIGSERIAL PRIMARY KEY);\n")
    with progetto.app.scope(), pytest.raises(MigrationError, match="si legge solo su SQLite"):
        progetto.migrator().generate(file=file)
    file.write_text("CREATE TABLE users (id BIGSERIAL PRIMARY KEY);\n")
    with progetto.app.scope(), pytest.raises(MigrationError, match="pg.sql è SQL per postgresql"):
        progetto.migrator().generate(file=file, dialect="postgres")
    assert progetto.tabelle() == []


class PostgresCheRegistra(Connection):
    """Una connessione PostgreSQL finta per ``_load_sql``: registra l'SQL, può fallire su una query."""

    def __init__(self, fallisce: str = "") -> None:
        super().__init__(raw=None, placeholder="%s")  # type: ignore[arg-type]
        self.sql: list[str] = []
        self.fallisce = fallisce
        self.annullata = False

    def execute(self, sql: str, params: Any = ()) -> Any:
        if self.fallisce and self.fallisce in sql:
            raise RuntimeError("sintassi")
        self.sql.append(sql)

    def rollback(self) -> None:
        self.annullata = True


def migrator_postgres(db: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Migrator:
    # la connessione è finta: psycopg non serve, anche se non è installato (come nella CI)
    monkeypatch.setattr(Database, "requirements", {})
    database = Database("postgresql://utente@localhost/db")
    return Migrator(db, Config({"MIGRATIONS_PATH": str(tmp_path)}), database)


def test_sql_per_postgresql_si_legge_in_uno_schema_temporaneo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = PostgresCheRegistra()
    sql = "BEGIN; CREATE TABLE t (id int); COMMIT;"
    with migrator_postgres(db, tmp_path, monkeypatch)._load_sql(sql, "postgres", "f.sql") as dialetto:
        assert isinstance(dialetto, PostgresDialect)
    assert db.sql == [
        "CREATE SCHEMA remige_schema_import",
        "SET LOCAL search_path TO remige_schema_import",
        "CREATE TABLE t (id int)",
    ]
    assert db.annullata  # niente resta nel database


def test_sql_per_postgresql_con_errori(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = PostgresCheRegistra(fallisce="CREATE TABLE")
    migrator = migrator_postgres(db, tmp_path, monkeypatch)
    with pytest.raises(MigrationError, match=r"f\.sql: sintassi"):
        with migrator._load_sql("CREATE TABLE t (", "postgresql", "f.sql"):
            pass
    assert db.annullata
    with pytest.raises(MigrationError, match="già una MigrationError"):
        with migrator._load_sql("", "postgresql", "f.sql"):
            raise MigrationError("già una MigrationError")
