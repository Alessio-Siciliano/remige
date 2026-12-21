"""Integrity and data errors, the same with every database: a constraint violated, a value refused.

Every driver has its own exceptions (``sqlite3.IntegrityError``, psycopg's errors, ...):
:class:`Connection` and :class:`AsyncConnection` translate them into these, so the same code
works on SQLite and PostgreSQL::

    try:
        db.insert("subscribers", {"email": email})
    except UniqueViolation as exc:
        raise AlreadySubscribed(email) from exc

The message gives table and columns, never the values: PostgreSQL's message contains them
(``Key (email)=(ada@example.com)``), and an error ends up in the logs and in ``failed_jobs``. For
the same reason the driver's exception is not chained (``raise ... from None``): a traceback
would print it, values included.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

__all__ = [
    "DataError",
    "ForeignKeyViolation",
    "IntegrityError",
    "NotNullViolation",
    "UniqueViolation",
    "data_error",
    "integrity_error",
]


class IntegrityError(Exception):
    """The database rejected a row because it violates a constraint.

    Attributes:
        table: the table, if the database reports it.
        columns: the columns involved, if the database reports them (otherwise empty).
        constraint: the name of the constraint, if the database reports it (PostgreSQL always,
            SQLite only for a named CHECK).
    """

    #: what happened, for the message
    reason = "integrity constraint violated"

    def __init__(
        self, table: str | None = None, columns: Sequence[str] = (), constraint: str | None = None
    ) -> None:
        self.table = table
        self.columns = tuple(columns)
        self.constraint = constraint
        where = ""
        if table and self.columns:
            where = " in " + ", ".join(f"{table}.{column}" for column in self.columns)
        elif table:
            where = f" in table {table}"
        named = f" (constraint {constraint})" if constraint else ""
        super().__init__(f"{self.reason[:1].upper()}{self.reason[1:]}{where}{named}.")


class UniqueViolation(IntegrityError):
    """A value already present in a unique column (or in a primary key)."""

    reason = "duplicate value"


class ForeignKeyViolation(IntegrityError):
    """A row that points to a row that doesn't exist (or that other rows still point to)."""

    reason = "reference to a row that doesn't exist, or row still referenced by others"


class NotNullViolation(IntegrityError):
    """A required column left empty."""

    reason = "missing required value"


class DataError(Exception):
    """The database refused a value: not valid for the column's type, out of range, too long.

    The message is the database's, with the values in quotes replaced by ``"…"``:
    ``invalid input syntax for type integer: "…"``.

    Attributes:
        sqlstate: the code of the SQL standard, if the database gives it (``22P02``: not valid
            for the type; ``22001``: too long; ``22003``: out of range).
    """

    def __init__(self, message: str, sqlstate: str | None = None) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate


# The SQLSTATE codes of the SQL standard, class 23: PostgreSQL and other databases use them.
_SQLSTATE: dict[str, type[IntegrityError]] = {
    "23505": UniqueViolation,
    "23503": ForeignKeyViolation,
    "23502": NotNullViolation,
}

# SQLite's extended codes (``sqlite3.Error.sqlite_errorname``).
_SQLITE: dict[str, type[IntegrityError]] = {
    "SQLITE_CONSTRAINT_UNIQUE": UniqueViolation,
    "SQLITE_CONSTRAINT_PRIMARYKEY": UniqueViolation,
    "SQLITE_CONSTRAINT_FOREIGNKEY": ForeignKeyViolation,
    "SQLITE_CONSTRAINT_NOTNULL": NotNullViolation,
}

# "UNIQUE constraint failed: subscribers.email, subscribers.list" → table and columns; only the
# table.column form: for a CHECK SQLite writes the expression (`length(email) > 3`)
_SQLITE_COLUMNS = re.compile(r"constraint failed: (?P<columns>\w+\.\w+(?:, \w+\.\w+)*)$")
# "CHECK constraint failed: t_status_check": the name, if the constraint has one
_SQLITE_CHECK = re.compile(r"constraint failed: (?P<constraint>\w+)$")
# PostgreSQL's detail: 'Key (email, list)=(...) already exists.'
_POSTGRES_KEY = re.compile(r"^Key \((?P<columns>.*?)\)=\(")
_IDENTIFIER = re.compile(r"\w+")
# from the first double quote to the last one: a value may contain quotes too
_QUOTED = re.compile(r'".*"', re.DOTALL)


def integrity_error(exc: BaseException) -> IntegrityError | None:
    """The integrity error matching the driver's exception, or ``None`` if it isn't one."""
    sqlite_name = getattr(exc, "sqlite_errorname", None)
    if isinstance(sqlite_name, str):
        return _from_sqlite(exc, sqlite_name)

    sqlstate = getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None)
    if isinstance(sqlstate, str) and sqlstate.startswith("23"):
        return _from_sqlstate(exc, sqlstate)

    # another DB-API driver (PEP 249): its integrity exceptions are called IntegrityError
    if any(cls.__name__ == "IntegrityError" for cls in type(exc).__mro__):
        return IntegrityError()
    return None


def data_error(exc: BaseException) -> DataError | None:
    """The data error matching the driver's exception (SQLSTATE class 22), or ``None`` if it isn't one.

    Only the first line of the message, without the values: the ``DETAIL`` and ``HINT`` lines
    that follow may contain them too.
    """
    sqlstate = getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None)
    if isinstance(sqlstate, str):
        if not sqlstate.startswith("22"):
            return None
    elif not any(cls.__name__ == "DataError" for cls in type(exc).__mro__):  # another DB-API driver
        return None
    primary = getattr(getattr(exc, "diag", None), "message_primary", None) or str(exc)
    first_line = primary.strip().splitlines()[0] if primary.strip() else "invalid value"
    message = _QUOTED.sub('"…"', first_line)
    return DataError(f"{message[:1].upper()}{message[1:]}.", sqlstate if isinstance(sqlstate, str) else None)


def _from_sqlite(exc: BaseException, name: str) -> IntegrityError | None:
    if not name.startswith("SQLITE_CONSTRAINT"):
        return None
    kind = _SQLITE.get(name, IntegrityError)
    if name == "SQLITE_CONSTRAINT_CHECK":
        check = _SQLITE_CHECK.search(str(exc))
        return kind(constraint=check["constraint"] if check else None)
    match = _SQLITE_COLUMNS.search(str(exc))
    if match is None:
        return kind()
    qualified = [column.partition(".") for column in match["columns"].split(", ")]
    return kind(qualified[0][0], [column for _, _, column in qualified])  # one constraint, one table


def _from_sqlstate(exc: BaseException, sqlstate: str) -> IntegrityError:
    kind = _SQLSTATE.get(sqlstate, IntegrityError)
    diag = getattr(exc, "diag", None)
    table = getattr(diag, "table_name", None)
    constraint = getattr(diag, "constraint_name", None)
    columns: list[str] = []
    column = getattr(diag, "column_name", None)
    if column:
        columns = [column]
    else:
        match = _POSTGRES_KEY.match(getattr(diag, "message_detail", None) or "")
        if match is not None:
            parts = [part.strip().strip('"') for part in match["columns"].split(",")]
            # an index on an expression (`lower(email)`) has no column names: better no
            # columns than wrong ones
            if all(_IDENTIFIER.fullmatch(part) for part in parts):
                columns = parts
    return kind(table, columns, constraint)
