"""Gli errori di integrità, uguali con ogni database: UniqueViolation, ForeignKeyViolation, ...

SQLite è vero; le eccezioni di PostgreSQL sono simulate con i loro attributi (``sqlstate`` e
``diag``). Su un PostgreSQL vero: ``tests/integration/test_postgres_errors.py``.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest

from remige import Application, Config, DatabaseProvider, transactional
from remige.modules.database import (
    AsyncConnection,
    Connection,
    ForeignKeyViolation,
    IntegrityError,
    NotNullViolation,
    UniqueViolation,
)
from remige.modules.database.errors import integrity_error

SCHEMA = [
    "CREATE TABLE lists (id INTEGER PRIMARY KEY)",
    "CREATE TABLE subscribers ("
    " id INTEGER PRIMARY KEY,"
    " email TEXT NOT NULL UNIQUE,"
    " list_id INTEGER REFERENCES lists(id),"
    " first TEXT, last TEXT, UNIQUE (first, last),"
    " CHECK (length(email) > 3),"
    " CONSTRAINT name_length CHECK (length(first) < 20))",
]


@pytest.fixture
def app(tmp_path: Any) -> Iterator[Application]:
    # un file, non :memory:: la connessione async (in un thread) deve vedere le stesse tabelle
    app = Application(
        providers=[DatabaseProvider], config=Config({"DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}"})
    )
    with app.scope():
        db = app.resolve(Connection)
        for sql in SCHEMA:
            db.execute(sql)
        db.insert("subscribers", {"email": "ada@example.com"})
        db.commit()
    yield app
    app.shutdown()


@pytest.fixture
def db(app: Application) -> Iterator[Connection]:
    with app.scope():
        yield app.resolve(Connection)


# --- SQLite vero -------------------------------------------------------------------------


def test_un_valore_gia_presente(db: Connection) -> None:
    with pytest.raises(UniqueViolation) as caught:
        db.insert("subscribers", {"email": "ada@example.com"})
    error = caught.value
    assert (error.table, error.columns, error.constraint) == ("subscribers", ("email",), None)
    assert str(error) == "Valore già presente in subscribers.email."
    assert isinstance(error, IntegrityError)
    assert isinstance(error.__cause__, sqlite3.IntegrityError)  # l'eccezione del driver resta


def test_il_messaggio_non_contiene_i_valori(db: Connection) -> None:
    with pytest.raises(UniqueViolation) as caught:
        db.insert("subscribers", {"email": "ada@example.com"})
    assert "ada@example.com" not in str(caught.value)


def test_un_vincolo_unico_su_piu_colonne(db: Connection) -> None:
    db.insert("subscribers", {"email": "bob@example.com", "first": "Bob", "last": "Rossi"})
    with pytest.raises(UniqueViolation) as caught:
        db.insert("subscribers", {"email": "bob2@example.com", "first": "Bob", "last": "Rossi"})
    assert caught.value.columns == ("first", "last")
    assert str(caught.value) == "Valore già presente in subscribers.first, subscribers.last."


def test_una_chiave_primaria_gia_usata(db: Connection) -> None:
    with pytest.raises(UniqueViolation) as caught:
        db.insert("subscribers", {"id": 1, "email": "zoe@example.com"})
    assert caught.value.columns == ("id",)


def test_un_valore_obbligatorio_mancante(db: Connection) -> None:
    with pytest.raises(NotNullViolation) as caught:
        db.insert("subscribers", {"email": None})
    assert (caught.value.table, caught.value.columns) == ("subscribers", ("email",))
    assert str(caught.value) == "Valore obbligatorio mancante in subscribers.email."


def test_un_riferimento_a_una_riga_che_non_esiste(db: Connection) -> None:
    with pytest.raises(ForeignKeyViolation) as caught:
        db.insert("subscribers", {"email": "bob@example.com", "list_id": 9})
    # SQLite non dice quale tabella né quale colonna
    assert (caught.value.table, caught.value.columns) == (None, ())


def test_un_check_e_un_errore_di_integrita_generico(db: Connection) -> None:
    with pytest.raises(IntegrityError) as caught:
        db.insert("subscribers", {"email": "e"})
    assert type(caught.value) is IntegrityError
    assert caught.value.columns == ()  # "CHECK constraint failed: length(email) > 3": niente colonne
    assert str(caught.value) == "Vincolo di integrità violato."


def test_di_un_check_con_un_nome_sqlite_dice_il_nome(db: Connection) -> None:
    with pytest.raises(IntegrityError) as caught:
        db.insert("subscribers", {"email": "bob@example.com", "first": "x" * 20})
    assert type(caught.value) is IntegrityError and caught.value.constraint == "name_length"
    assert str(caught.value) == "Vincolo di integrità violato (vincolo name_length)."


def test_gli_altri_errori_del_driver_restano_come_sono(db: Connection) -> None:
    with pytest.raises(sqlite3.OperationalError):
        db.execute("SELECT * FROM non_esiste")


def test_anche_update_execute_e_query_builder(db: Connection) -> None:
    db.insert("subscribers", {"email": "bob@example.com"})
    with pytest.raises(UniqueViolation):
        db.update("subscribers", {"email": "ada@example.com"}, where={"email": "bob@example.com"})
    with pytest.raises(UniqueViolation):
        db.execute("INSERT INTO subscribers (email) VALUES (?)", ("ada@example.com",))
    with pytest.raises(UniqueViolation):
        db.table("subscribers").insert({"email": "ada@example.com"})


def test_al_commit_un_vincolo_rimandato(db: Connection) -> None:
    db.execute("PRAGMA defer_foreign_keys = ON")  # la chiave esterna si controlla al commit
    db.insert("subscribers", {"email": "bob@example.com", "list_id": 9})
    with pytest.raises(ForeignKeyViolation):
        db.commit()


class Iscrizioni:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def due(self, email: str) -> None:
        self.db.insert("subscribers", {"email": "carla@example.com"})
        self.db.insert("subscribers", {"email": email})


def test_transactional_annulla_e_rilancia(app: Application) -> None:
    with app.scope():
        with pytest.raises(UniqueViolation):
            app.resolve(Iscrizioni).due("ada@example.com")
        db = app.resolve(Connection)
        assert db.fetch_value("SELECT count(*) FROM subscribers WHERE email = 'carla@example.com'") == 0


async def test_anche_con_la_connessione_async(app: Application) -> None:
    async with app.scope_async():
        db = app.resolve(AsyncConnection)
        with pytest.raises(UniqueViolation) as caught:
            await db.insert("subscribers", {"email": "ada@example.com"})
        assert caught.value.columns == ("email",)
        with pytest.raises(sqlite3.OperationalError):
            await db.execute("SELECT * FROM non_esiste")


class FintaConnessioneAsync:
    """Una connessione async il cui commit fallisce come vuole il test."""

    def __init__(self, errore: Exception) -> None:
        self.errore = errore

    async def execute(self, query: Any, params: Any = None) -> Any:
        raise AssertionError("non serve")

    async def commit(self) -> None:
        raise self.errore

    async def rollback(self) -> None:
        pass

    async def close(self) -> None:
        pass


async def test_al_commit_async() -> None:
    async def apri_unico() -> Any:
        return FintaConnessioneAsync(errore_postgres("23505", table_name="subscribers"))

    db = AsyncConnection(apri_unico)
    await db.raw()
    with pytest.raises(UniqueViolation):
        await db.commit()

    async def apri_altro() -> Any:
        return FintaConnessioneAsync(RuntimeError("connessione persa"))

    db = AsyncConnection(apri_altro)
    await db.raw()
    with pytest.raises(RuntimeError, match="connessione persa"):
        await db.commit()


# --- PostgreSQL e gli altri driver, simulati ---------------------------------------------


class ErrorePsycopg(Exception):
    """Come gli errori di psycopg 3: ``sqlstate`` e ``diag``."""

    def __init__(self, sqlstate: str, diag: Any) -> None:
        super().__init__("errore del server, con i valori: ada@example.com")
        self.sqlstate = sqlstate
        self.diag = diag


def errore_postgres(sqlstate: str, **diag: Any) -> ErrorePsycopg:
    campi = {"table_name": None, "column_name": None, "constraint_name": None, "message_detail": None}
    return ErrorePsycopg(sqlstate, SimpleNamespace(**{**campi, **diag}))


def test_postgres_unique_violation() -> None:
    error = integrity_error(
        errore_postgres(
            "23505",
            table_name="subscribers",
            constraint_name="subscribers_email_unique",
            message_detail="Key (email)=(ada@example.com) already exists.",
        )
    )
    assert isinstance(error, UniqueViolation)
    assert (error.table, error.columns, error.constraint) == (
        "subscribers",
        ("email",),
        "subscribers_email_unique",
    )
    assert str(error) == "Valore già presente in subscribers.email (vincolo subscribers_email_unique)."


def test_postgres_piu_colonne_e_nomi_tra_virgolette() -> None:
    error = integrity_error(
        errore_postgres(
            "23505", table_name="t", message_detail='Key (first, "Last")=(Bob, Rossi) already exists.'
        )
    )
    assert error is not None and error.columns == ("first", "Last")


def test_postgres_un_indice_su_un_espressione_non_ha_colonne() -> None:
    error = integrity_error(
        errore_postgres(
            "23505", table_name="t", message_detail="Key (lower(email::text))=(ada) already exists."
        )
    )
    assert isinstance(error, UniqueViolation) and error.columns == ()
    assert str(error) == "Valore già presente nella tabella t."


def test_postgres_foreign_key_e_not_null() -> None:
    chiave = integrity_error(
        errore_postgres(
            "23503",
            table_name="subscribers",
            constraint_name="subscribers_list_id_foreign",
            message_detail='Key (list_id)=(9) is not present in table "lists".',
        )
    )
    assert isinstance(chiave, ForeignKeyViolation) and chiave.columns == ("list_id",)
    vuoto = integrity_error(errore_postgres("23502", table_name="subscribers", column_name="email"))
    assert isinstance(vuoto, NotNullViolation) and vuoto.columns == ("email",)


def test_postgres_altri_vincoli_e_altri_errori() -> None:
    check = integrity_error(
        errore_postgres("23514", table_name="subscribers", constraint_name="email_length")
    )
    assert type(check) is IntegrityError and check.constraint == "email_length"
    assert integrity_error(errore_postgres("42P01")) is None  # tabella che non esiste: non è integrità
    senza_diag = integrity_error(ErrorePsycopg("23505", None))
    assert isinstance(senza_diag, UniqueViolation) and senza_diag.table is None


def test_psycopg2_usa_pgcode() -> None:
    errore = Exception("duplicate key")
    errore.pgcode = "23505"  # type: ignore[attr-defined]
    assert isinstance(integrity_error(errore), UniqueViolation)


def test_un_altro_driver_db_api() -> None:
    class IntegrityError(Exception):  # come in ogni driver che segue la PEP 249
        pass

    class Duplicato(IntegrityError):
        pass

    error = integrity_error(Duplicato("1062 Duplicate entry"))
    assert error is not None and type(error).__name__ == "IntegrityError" and error.columns == ()
    assert integrity_error(ValueError("altro")) is None


def test_sqlite_senza_colonne_nel_messaggio() -> None:
    errore = sqlite3.IntegrityError("UNIQUE constraint failed: index 'idx_lower_email'")
    errore.sqlite_errorname = "SQLITE_CONSTRAINT_UNIQUE"
    error = integrity_error(errore)
    assert isinstance(error, UniqueViolation) and (error.table, error.columns) == (None, ())
    occupato = sqlite3.OperationalError("database is locked")
    occupato.sqlite_errorname = "SQLITE_BUSY"
    assert integrity_error(occupato) is None
