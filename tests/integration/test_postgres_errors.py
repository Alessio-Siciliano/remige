"""Integrity errors on a real PostgreSQL: the same as SQLite, with more details.

Every test works in a PostgreSQL schema of its own (``search_path``), dropped at the end.
"""

from __future__ import annotations

import traceback
import uuid
from collections.abc import Iterator

import pytest

from remige.modules.database import (
    AsyncConnection,
    Connection,
    Database,
    DataError,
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
    """The URL of a new PostgreSQL schema, with the test's tables, dropped at the end."""
    name = f"remige_{uuid.uuid4().hex[:8]}"
    admin = psycopg.connect(postgres_url, autocommit=True)
    admin.execute(f'CREATE SCHEMA "{name}"')
    admin.execute(f'SET search_path TO "{name}"')
    for sql in SCHEMA:
        admin.execute(sql)
    admin.execute("INSERT INTO subscribers (email, last) VALUES ('ada@example.com', 'Lovelace')")
    separator = "&" if "?" in postgres_url else "?"
    try:
        yield f"{postgres_url}{separator}options=-csearch_path%3D{name}"
    finally:
        admin.execute(f'DROP SCHEMA "{name}" CASCADE')
        admin.close()


@pytest.fixture
def pg(pg_url: str) -> Iterator[Connection]:
    db = Database(pg_url).connect()
    yield db
    db.rollback()
    db.raw.close()


def test_a_duplicate_value(pg: Connection) -> None:
    with pytest.raises(UniqueViolation) as caught:
        pg.insert("subscribers", {"email": "ada@example.com"})
    error = caught.value
    assert (error.table, error.columns, error.constraint) == (
        "subscribers",
        ("email",),
        "subscribers_email_unique",
    )
    assert str(error) == "Duplicate value in subscribers.email (constraint subscribers_email_unique)."
    # PostgreSQL's message has the value (DETAIL: Key (email)=(ada@example.com) already exists),
    # ours doesn't, and PostgreSQL's isn't chained: no traceback prints it
    printed = "".join(traceback.format_exception(error, limit=0))  # the chain, without the lines of code
    assert "Duplicate value in subscribers.email" in printed
    assert "ada@example.com" not in printed
    assert "psycopg" not in printed


def test_several_columns_and_an_index_on_an_expression(pg: Connection) -> None:
    pg.insert("subscribers", {"email": "bob@example.com", "first": "Bob", "last": "Rossi"})
    pg.commit()
    with pytest.raises(UniqueViolation) as caught:
        pg.insert("subscribers", {"email": "bob2@example.com", "first": "Bob", "last": "Rossi"})
    assert caught.value.columns == ("first", "last")
    pg.rollback()
    with pytest.raises(UniqueViolation) as caught:
        pg.insert("subscribers", {"email": "ada2@example.com", "last": "LOVELACE"})
    assert (caught.value.columns, caught.value.constraint) == ((), "subscribers_lower_last")


def test_required_foreign_key_and_check(pg: Connection) -> None:
    with pytest.raises(NotNullViolation) as empty:
        pg.insert("subscribers", {"email": None})
    assert (empty.value.table, empty.value.columns) == ("subscribers", ("email",))
    pg.rollback()
    with pytest.raises(ForeignKeyViolation) as foreign:
        pg.insert("subscribers", {"email": "bob@example.com", "list_id": 9})
    assert (foreign.value.table, foreign.value.columns) == ("subscribers", ("list_id",))
    pg.rollback()
    with pytest.raises(IntegrityError) as check:
        pg.insert("subscribers", {"email": "e"})
    assert type(check.value) is IntegrityError and check.value.constraint == "email_length"


def test_a_deferred_constraint_at_commit(pg: Connection) -> None:
    pg.insert("later", {"list_id": 9})  # DEFERRABLE INITIALLY DEFERRED: it passes for now
    with pytest.raises(ForeignKeyViolation):
        pg.commit()


@pytest.mark.parametrize(
    ("sql", "message", "sqlstate"),
    [
        ("SELECT CAST(%s AS integer)", 'Invalid input syntax for type integer: "…".', "22P02"),
        ("SELECT CAST(%s AS date)", 'Invalid input syntax for type date: "…".', "22007"),
    ],
)
def test_a_value_refused_without_the_value(pg: Connection, sql: str, message: str, sqlstate: str) -> None:
    # PostgreSQL writes the value in the message: 'invalid input syntax for type integer: "ada@..."'
    with pytest.raises(DataError) as caught:
        pg.execute(sql, ("ada@example.com",))
    assert (str(caught.value), caught.value.sqlstate) == (message, sqlstate)
    printed = "".join(
        traceback.format_exception(caught.value, limit=0)
    )  # the chain, without the lines of code
    assert "ada@example.com" not in printed
    assert "psycopg" not in printed


def test_the_failing_row_is_not_printed(pg: Connection) -> None:
    # NOT NULL and CHECK: 'DETAIL: Failing row contains (2, null, ...)', with the other values
    with pytest.raises(NotNullViolation) as caught:
        pg.insert("subscribers", {"first": "Ada", "last": "Byron"})
    printed = "".join(
        traceback.format_exception(caught.value, limit=0)
    )  # the chain, without the lines of code
    assert "Missing required value in subscribers.email" in printed
    assert "Byron" not in printed


def test_the_other_errors_stay_psycopg_s(pg: Connection) -> None:
    with pytest.raises(psycopg.errors.UndefinedTable):
        pg.execute("SELECT * FROM missing")


async def test_with_the_async_connection(pg_url: str) -> None:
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
