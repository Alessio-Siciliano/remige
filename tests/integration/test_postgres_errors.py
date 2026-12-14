"""Gli errori di integrità su un PostgreSQL vero: gli stessi di SQLite, con più dettagli.

Ogni test lavora in uno schema PostgreSQL tutto suo (``search_path``), eliminato alla fine.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest

from remige.modules.database import (
    AsyncConnection,
    Connection,
    Database,
    ForeignKeyViolation,
    IntegrityError,
    NotNullViolation,
    UniqueViolation,
)

psycopg = pytest.importorskip("psycopg")

SCHEMA = [
    "CREATE TABLE lists (id integer PRIMARY KEY)",
    "CREATE TABLE subscribers ("
    " id serial PRIMARY KEY,"
    " email text NOT NULL CONSTRAINT subscribers_email_unique UNIQUE,"
    " list_id integer REFERENCES lists(id),"
    " first text, last text, UNIQUE (first, last),"
    " CONSTRAINT email_length CHECK (length(email) > 3))",
    "CREATE UNIQUE INDEX subscribers_lower_last ON subscribers (lower(last))",
    "CREATE TABLE later (list_id integer REFERENCES lists(id) DEFERRABLE INITIALLY DEFERRED)",
]


@pytest.fixture
def pg_url(postgres_url: str) -> Iterator[str]:
    """L'URL di uno schema PostgreSQL nuovo, con le tabelle del test, eliminato alla fine."""
    nome = f"remige_{uuid.uuid4().hex[:8]}"
    amministratore = psycopg.connect(postgres_url, autocommit=True)
    amministratore.execute(f'CREATE SCHEMA "{nome}"')
    amministratore.execute(f'SET search_path TO "{nome}"')
    for sql in SCHEMA:
        amministratore.execute(sql)
    amministratore.execute("INSERT INTO subscribers (email, last) VALUES ('ada@example.com', 'Lovelace')")
    separatore = "&" if "?" in postgres_url else "?"
    try:
        yield f"{postgres_url}{separatore}options=-csearch_path%3D{nome}"
    finally:
        amministratore.execute(f'DROP SCHEMA "{nome}" CASCADE')
        amministratore.close()


@pytest.fixture
def pg(pg_url: str) -> Iterator[Connection]:
    db = Database(pg_url).connect()
    yield db
    db.rollback()
    db.raw.close()


def test_un_valore_gia_presente(pg: Connection) -> None:
    with pytest.raises(UniqueViolation) as caught:
        pg.insert("subscribers", {"email": "ada@example.com"})
    error = caught.value
    assert (error.table, error.columns, error.constraint) == (
        "subscribers",
        ("email",),
        "subscribers_email_unique",
    )
    assert str(error) == "Valore già presente in subscribers.email (vincolo subscribers_email_unique)."
    assert "ada@example.com" in str(error.__cause__)  # il messaggio di PostgreSQL ha il valore...
    assert "ada@example.com" not in str(error)  # ...il nostro no
    assert isinstance(error.__cause__, psycopg.errors.UniqueViolation)


def test_piu_colonne_e_un_indice_su_un_espressione(pg: Connection) -> None:
    pg.insert("subscribers", {"email": "bob@example.com", "first": "Bob", "last": "Rossi"})
    pg.commit()
    with pytest.raises(UniqueViolation) as caught:
        pg.insert("subscribers", {"email": "bob2@example.com", "first": "Bob", "last": "Rossi"})
    assert caught.value.columns == ("first", "last")
    pg.rollback()
    with pytest.raises(UniqueViolation) as caught:
        pg.insert("subscribers", {"email": "ada2@example.com", "last": "LOVELACE"})
    assert (caught.value.columns, caught.value.constraint) == ((), "subscribers_lower_last")


def test_obbligatorio_chiave_esterna_e_check(pg: Connection) -> None:
    with pytest.raises(NotNullViolation) as vuoto:
        pg.insert("subscribers", {"email": None})
    assert (vuoto.value.table, vuoto.value.columns) == ("subscribers", ("email",))
    pg.rollback()
    with pytest.raises(ForeignKeyViolation) as chiave:
        pg.insert("subscribers", {"email": "bob@example.com", "list_id": 9})
    assert (chiave.value.table, chiave.value.columns) == ("subscribers", ("list_id",))
    pg.rollback()
    with pytest.raises(IntegrityError) as check:
        pg.insert("subscribers", {"email": "e"})
    assert type(check.value) is IntegrityError and check.value.constraint == "email_length"


def test_al_commit_un_vincolo_rimandato(pg: Connection) -> None:
    pg.insert("later", {"list_id": 9})  # DEFERRABLE INITIALLY DEFERRED: per ora passa
    with pytest.raises(ForeignKeyViolation):
        pg.commit()


def test_gli_altri_errori_restano_quelli_di_psycopg(pg: Connection) -> None:
    with pytest.raises(psycopg.errors.UndefinedTable):
        pg.execute("SELECT * FROM non_esiste")


async def test_con_la_connessione_async(pg_url: str) -> None:
    db: AsyncConnection = Database(pg_url).connect_async()
    try:
        with pytest.raises(UniqueViolation) as caught:
            await db.insert("subscribers", {"email": "ada@example.com"})
        assert caught.value.columns == ("email",)
        await db.rollback()
        await db.insert("later", {"list_id": 9})
        with pytest.raises(ForeignKeyViolation):
            await db.commit()
    finally:
        await db.aclose()
