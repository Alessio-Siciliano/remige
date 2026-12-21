"""Integrity errors, the same with every database: UniqueViolation, ForeignKeyViolation, ...

SQLite is real; PostgreSQL's exceptions are faked with their attributes (``sqlstate`` and
``diag``). On a real PostgreSQL: ``tests/integration/test_postgres_errors.py``.
"""

from __future__ import annotations

import sqlite3
import traceback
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
from remige.modules.database.errors import DataError, data_error, integrity_error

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
    # a file, not :memory:: the async connection (in a thread) must see the same tables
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


# --- real SQLite -------------------------------------------------------------------------


def test_a_duplicate_value(db: Connection) -> None:
    with pytest.raises(UniqueViolation) as caught:
        db.insert("subscribers", {"email": "ada@example.com"})
    error = caught.value
    assert (error.table, error.columns, error.constraint) == ("subscribers", ("email",), None)
    assert str(error) == "Duplicate value in subscribers.email."
    assert isinstance(error, IntegrityError)
    assert error.__cause__ is None and error.__suppress_context__  # the driver's one isn't chained


def test_the_message_does_not_contain_the_values(db: Connection) -> None:
    with pytest.raises(UniqueViolation) as caught:
        db.insert("subscribers", {"email": "ada@example.com"})
    assert "ada@example.com" not in str(caught.value)


def test_a_unique_constraint_on_several_columns(db: Connection) -> None:
    db.insert("subscribers", {"email": "bob@example.com", "first": "Bob", "last": "Rossi"})
    with pytest.raises(UniqueViolation) as caught:
        db.insert("subscribers", {"email": "bob2@example.com", "first": "Bob", "last": "Rossi"})
    assert caught.value.columns == ("first", "last")
    assert str(caught.value) == "Duplicate value in subscribers.first, subscribers.last."


def test_a_primary_key_already_used(db: Connection) -> None:
    with pytest.raises(UniqueViolation) as caught:
        db.insert("subscribers", {"id": 1, "email": "zoe@example.com"})
    assert caught.value.columns == ("id",)


def test_a_missing_required_value(db: Connection) -> None:
    with pytest.raises(NotNullViolation) as caught:
        db.insert("subscribers", {"email": None})
    assert (caught.value.table, caught.value.columns) == ("subscribers", ("email",))
    assert str(caught.value) == "Missing required value in subscribers.email."


def test_a_reference_to_a_row_that_does_not_exist(db: Connection) -> None:
    with pytest.raises(ForeignKeyViolation) as caught:
        db.insert("subscribers", {"email": "bob@example.com", "list_id": 9})
    # SQLite reports neither the table nor the column
    assert (caught.value.table, caught.value.columns) == (None, ())


def test_a_check_is_a_generic_integrity_error(db: Connection) -> None:
    with pytest.raises(IntegrityError) as caught:
        db.insert("subscribers", {"email": "e"})
    assert type(caught.value) is IntegrityError
    assert caught.value.columns == ()  # "CHECK constraint failed: length(email) > 3": no columns
    assert str(caught.value) == "Integrity constraint violated."


def test_for_a_named_check_sqlite_gives_the_name(db: Connection) -> None:
    with pytest.raises(IntegrityError) as caught:
        db.insert("subscribers", {"email": "bob@example.com", "first": "x" * 20})
    assert type(caught.value) is IntegrityError and caught.value.constraint == "name_length"
    assert str(caught.value) == "Integrity constraint violated (constraint name_length)."


def test_the_other_driver_errors_stay_as_they_are(db: Connection) -> None:
    with pytest.raises(sqlite3.OperationalError):
        db.execute("SELECT * FROM missing")


def test_also_update_execute_and_query_builder(db: Connection) -> None:
    db.insert("subscribers", {"email": "bob@example.com"})
    with pytest.raises(UniqueViolation):
        db.update("subscribers", {"email": "ada@example.com"}, where={"email": "bob@example.com"})
    with pytest.raises(UniqueViolation):
        db.execute("INSERT INTO subscribers (email) VALUES (?)", ("ada@example.com",))
    with pytest.raises(UniqueViolation):
        db.table("subscribers").insert({"email": "ada@example.com"})


def test_a_deferred_constraint_at_commit(db: Connection) -> None:
    db.execute("PRAGMA defer_foreign_keys = ON")  # the foreign key is checked at commit
    db.insert("subscribers", {"email": "bob@example.com", "list_id": 9})
    with pytest.raises(ForeignKeyViolation):
        db.commit()


class Subscriptions:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def two(self, email: str) -> None:
        self.db.insert("subscribers", {"email": "carla@example.com"})
        self.db.insert("subscribers", {"email": email})


def test_transactional_rolls_back_and_raises(app: Application) -> None:
    with app.scope():
        with pytest.raises(UniqueViolation):
            app.resolve(Subscriptions).two("ada@example.com")
        db = app.resolve(Connection)
        assert db.fetch_value("SELECT count(*) FROM subscribers WHERE email = 'carla@example.com'") == 0


async def test_also_with_the_async_connection(app: Application) -> None:
    async with app.scope_async():
        db = app.resolve(AsyncConnection)
        with pytest.raises(UniqueViolation) as caught:
            await db.insert("subscribers", {"email": "ada@example.com"})
        assert caught.value.columns == ("email",)
        with pytest.raises(sqlite3.OperationalError):
            await db.execute("SELECT * FROM missing")


class FakeAsyncConnection:
    """An async connection whose commit fails the way the test wants."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    async def execute(self, query: Any, params: Any = None) -> Any:
        raise AssertionError("not needed")

    async def commit(self) -> None:
        raise self.error

    async def rollback(self) -> None:
        pass

    async def close(self) -> None:
        pass


async def test_a_value_refused_at_async_commit() -> None:
    async def open_refusing() -> Any:
        return FakeAsyncConnection(
            postgres_error("22P02", message_primary='invalid input syntax for type integer: "ada"')
        )

    db = AsyncConnection(open_refusing)
    await db.raw()
    with pytest.raises(DataError, match='Invalid input syntax for type integer: "…".'):
        await db.commit()


async def test_at_async_commit() -> None:
    async def open_unique() -> Any:
        return FakeAsyncConnection(postgres_error("23505", table_name="subscribers"))

    db = AsyncConnection(open_unique)
    await db.raw()
    with pytest.raises(UniqueViolation):
        await db.commit()

    async def open_other() -> Any:
        return FakeAsyncConnection(RuntimeError("connection lost"))

    db = AsyncConnection(open_other)
    await db.raw()
    with pytest.raises(RuntimeError, match="connection lost"):
        await db.commit()


# --- PostgreSQL and the other drivers, faked ----------------------------------------------


class PsycopgError(Exception):
    """Like psycopg 3's errors: ``sqlstate`` and ``diag``."""

    def __init__(self, sqlstate: str, diag: Any) -> None:
        super().__init__("server error, with the values: ada@example.com")
        self.sqlstate = sqlstate
        self.diag = diag


def postgres_error(sqlstate: str, **diag: Any) -> PsycopgError:
    fields = {"table_name": None, "column_name": None, "constraint_name": None, "message_detail": None}
    return PsycopgError(sqlstate, SimpleNamespace(**{**fields, **diag}))


def test_postgres_unique_violation() -> None:
    error = integrity_error(
        postgres_error(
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
    assert str(error) == "Duplicate value in subscribers.email (constraint subscribers_email_unique)."


def test_postgres_several_columns_and_quoted_names() -> None:
    error = integrity_error(
        postgres_error(
            "23505", table_name="t", message_detail='Key (first, "Last")=(Bob, Rossi) already exists.'
        )
    )
    assert error is not None and error.columns == ("first", "Last")


def test_postgres_an_index_on_an_expression_has_no_columns() -> None:
    error = integrity_error(
        postgres_error(
            "23505", table_name="t", message_detail="Key (lower(email::text))=(ada) already exists."
        )
    )
    assert isinstance(error, UniqueViolation) and error.columns == ()
    assert str(error) == "Duplicate value in table t."


def test_postgres_foreign_key_and_not_null() -> None:
    foreign = integrity_error(
        postgres_error(
            "23503",
            table_name="subscribers",
            constraint_name="subscribers_list_id_foreign",
            message_detail='Key (list_id)=(9) is not present in table "lists".',
        )
    )
    assert isinstance(foreign, ForeignKeyViolation) and foreign.columns == ("list_id",)
    empty = integrity_error(postgres_error("23502", table_name="subscribers", column_name="email"))
    assert isinstance(empty, NotNullViolation) and empty.columns == ("email",)


def test_postgres_other_constraints_and_other_errors() -> None:
    check = integrity_error(postgres_error("23514", table_name="subscribers", constraint_name="email_length"))
    assert type(check) is IntegrityError and check.constraint == "email_length"
    assert integrity_error(postgres_error("42P01")) is None  # missing table: not an integrity error
    without_diag = integrity_error(PsycopgError("23505", None))
    assert isinstance(without_diag, UniqueViolation) and without_diag.table is None


def test_psycopg2_uses_pgcode() -> None:
    error = Exception("duplicate key")
    error.pgcode = "23505"  # type: ignore[attr-defined]
    assert isinstance(integrity_error(error), UniqueViolation)


def test_another_db_api_driver() -> None:
    class IntegrityError(Exception):  # as in every driver that follows PEP 249
        pass

    class Duplicate(IntegrityError):
        pass

    error = integrity_error(Duplicate("1062 Duplicate entry"))
    assert error is not None and type(error).__name__ == "IntegrityError" and error.columns == ()
    assert integrity_error(ValueError("other")) is None


def test_sqlite_without_columns_in_the_message() -> None:
    raw = sqlite3.IntegrityError("UNIQUE constraint failed: index 'idx_lower_email'")
    raw.sqlite_errorname = "SQLITE_CONSTRAINT_UNIQUE"
    error = integrity_error(raw)
    assert isinstance(error, UniqueViolation) and (error.table, error.columns) == (None, ())
    busy = sqlite3.OperationalError("database is locked")
    busy.sqlite_errorname = "SQLITE_BUSY"
    assert integrity_error(busy) is None


# --- data errors: a value refused (SQLSTATE class 22) ------------------------------------------


@pytest.mark.parametrize(
    ("primary", "message"),
    [
        (
            'invalid input syntax for type integer: "ada@example.com"',
            'Invalid input syntax for type integer: "…".',
        ),
        (
            'value "99999999999" is out of range for type integer',
            'Value "…" is out of range for type integer.',
        ),
        ('invalid input syntax for type integer: "say "hi""', 'Invalid input syntax for type integer: "…".'),
        ("value too long for type character varying(5)", "Value too long for type character varying(5)."),
        (
            'invalid input syntax for type json\nDETAIL: Token "ada" is invalid.',
            "Invalid input syntax for type json.",
        ),
    ],
)
def test_postgres_value_refused(primary: str, message: str) -> None:
    # the values between quotes may be anything the user wrote: an email, a name
    error = data_error(postgres_error("22P02", message_primary=primary))
    assert isinstance(error, DataError)
    assert (str(error), error.sqlstate) == (message, "22P02")


def test_postgres_data_error_without_diag() -> None:
    # psycopg2: only pgcode and the message
    error = Exception('invalid input syntax for type uuid: "ada"\nLINE 1: SELECT ...')
    error.pgcode = "22P02"  # type: ignore[attr-defined]
    assert str(data_error(error)) == 'Invalid input syntax for type uuid: "…".'
    assert str(data_error(PsycopgError("22000", None))) == "Server error, with the values: ada@example.com."


def test_only_class_22_is_a_data_error() -> None:
    assert data_error(postgres_error("23505")) is None  # an integrity error
    assert data_error(postgres_error("42P01")) is None  # a missing table
    assert data_error(RuntimeError("connection lost")) is None


def test_data_error_of_another_db_api_driver() -> None:
    class DataError(Exception):  # as in every driver that follows PEP 249
        pass

    error = data_error(DataError('1366 Incorrect integer value: "ada" for column "age"'))
    assert error is not None and str(error) == '1366 Incorrect integer value: "…".' and error.sqlstate is None
    assert str(data_error(DataError(""))) == "Invalid value."


def test_a_data_error_through_the_connection() -> None:
    class Cursor:
        def execute(self, sql: str, params: Any) -> None:
            raise postgres_error(
                "22P02", message_primary='invalid input syntax for type integer: "ada@example.com"'
            )

    raw = SimpleNamespace(cursor=Cursor, rollback=lambda: None)
    with pytest.raises(DataError) as caught:
        Connection(raw).execute("SELECT CAST(%s AS integer)", ("ada@example.com",))
    printed = "".join(
        traceback.format_exception(caught.value, limit=0)
    )  # the chain, without the lines of code
    assert "ada@example.com" not in printed  # neither in the message nor in a chained exception
