"""The connection of a request: queries with rows as dictionaries, commit and rollback."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any, NoReturn, Protocol, overload

from .errors import data_error, integrity_error

if TYPE_CHECKING:
    from .query import AsyncQuery, Query

#: the parameters of a query, positional or by name, with the driver's placeholders.
Params = Sequence[Any] | dict[str, Any]
#: rows to insert: a ``{column: value}`` dictionary or a list of dictionaries.
Rows = dict[str, Any] | Sequence[dict[str, Any]]


class DBAPIConnection(Protocol):
    """A DB-API 2.0 connection (PEP 249), like those of sqlite3 or psycopg."""

    def cursor(self) -> Any: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def close(self) -> None: ...


class Connection:
    """The connection of a request: queries with results as dictionaries, commit and rollback.

    It wraps a DB-API connection of the driver, reachable from :attr:`raw` for
    the driver's own features.

    Args:
        raw: the driver's connection.
        release: with the pool, the function that gives it back to the pool. At the end of the
            request :meth:`close` calls this instead of closing the connection.
        placeholder: the driver's parameter placeholder (``?`` for SQLite, ``%s`` for
            PostgreSQL), used by :meth:`insert`, :meth:`update` and :meth:`delete`.
    """

    def __init__(
        self,
        raw: DBAPIConnection,
        release: Callable[[DBAPIConnection], None] | None = None,
        placeholder: str = "?",
    ) -> None:
        self.raw = raw
        self._release = release
        self._closed = False
        self.placeholder = placeholder
        #: the current transaction has already run something (and on SQLite has an open read)
        self._started = False

    def execute(self, sql: str, params: Params = ()) -> Any:
        """Runs a query and returns the driver's cursor.

        On SQLite, if the transaction has only read and another connection writes, the first
        write starts again from the latest data instead of failing: see :func:`_stale_read`.

        Raises:
            IntegrityError: (or a subclass, like :class:`UniqueViolation`) if the database
                rejects the row because of a constraint.
            DataError: if it refuses a value (not valid for the type, too long, out of range);
                the driver's other exceptions come through as they are.
        """
        try:
            cursor = self._execute(sql, params)
        except Exception as exc:
            if not _stale_read(exc, self._started):
                _reraise(exc)
            self.raw.rollback()  # the transaction wrote nothing: nothing is lost
            try:
                cursor = self._execute(sql, params)
            except Exception as retry:
                _reraise(retry)
        self._started = True
        return cursor

    def _execute(self, sql: str, params: Params) -> Any:
        cursor = self.raw.cursor()
        if params:
            cursor.execute(sql, params)
        else:
            # without parameters the driver looks for no placeholders: `LIKE 'a%'` works with psycopg too
            cursor.execute(sql)
        return cursor

    @overload
    def fetch_all(self, sql: str, params: Params = ()) -> list[dict[str, Any]]: ...
    @overload
    def fetch_all[T](self, sql: str, params: Params = (), *, into: Callable[..., T]) -> list[T]: ...
    def fetch_all(
        self, sql: str, params: Params = (), *, into: Callable[..., Any] | None = None
    ) -> list[Any]:
        """All the rows of the result, each as ``{column: value}``.

        With ``into`` every row becomes an object, ``into(**row)``: a dataclass, a
        Pydantic model, ... ::

            users = db.fetch_all("SELECT id, name FROM users", into=User)   # list[User]
        """
        cursor = self.execute(sql, params)
        columns = [column[0] for column in cursor.description or ()]
        return _build([dict(zip(columns, row, strict=True)) for row in cursor.fetchall()], into)

    @overload
    def fetch_one(self, sql: str, params: Params = ()) -> dict[str, Any] | None: ...
    @overload
    def fetch_one[T](self, sql: str, params: Params = (), *, into: Callable[..., T]) -> T | None: ...
    def fetch_one(self, sql: str, params: Params = (), *, into: Callable[..., Any] | None = None) -> Any:
        """The first row of the result as a dictionary (or as ``into``), or ``None`` if there are none."""
        cursor = self.execute(sql, params)
        row = cursor.fetchone()
        if row is None:
            return None
        columns = [column[0] for column in cursor.description or ()]
        return _build_one(dict(zip(columns, row, strict=True)), into)

    def fetch_value(self, sql: str, params: Params = ()) -> Any:
        """The first value of the first row (e.g. ``SELECT count(*) ...``), or ``None``."""
        row = self.execute(sql, params).fetchone()
        return None if row is None else row[0]

    def table(self, name: str) -> Query[dict[str, Any]]:
        """A query on a table, with the query builder::

        db.table("users").where("active", True).order_by("name").get()
        """
        from .query import Query  # here: query.py imports this module

        return Query(self, name)

    # -- writing without SQL -------------------------------------------------

    def insert(self, table: str, rows: Rows) -> int:
        """Inserts one or more rows and returns how many.

        The parameter placeholder is the driver's: the same call works on
        SQLite and PostgreSQL::

            db.insert("settings", {"key": "language", "value": "it"})
            db.insert("roles", [{"name": "admin"}, {"name": "editor"}])
        """
        statements = _insert_statements(table, rows, self.placeholder)
        for sql, params in statements:
            self.execute(sql, params)
        return len(statements)

    def update(self, table: str, values: dict[str, Any], where: dict[str, Any]) -> int:
        """Updates the rows that match ``where`` and returns how many (see :meth:`delete`).

        ::

            db.update("settings", {"value": "en"}, where={"key": "language"})
        """
        sql, params = _update_statement(table, values, where, self.placeholder)
        return int(self.execute(sql, params).rowcount)

    def delete(self, table: str, where: dict[str, Any]) -> int:
        """Deletes the rows that match ``where`` and returns how many.

        ``where`` is ``{column: value}``, joined with ``AND``; a list means ``IN (...)``, ``None``
        means ``IS NULL``. It can't be empty: to empty a table write the SQL.

        ::

            db.delete("settings", where={"key": ["language", "theme"]})
        """
        sql, params = _delete_statement(table, where, self.placeholder)
        return int(self.execute(sql, params).rowcount)

    def commit(self) -> None:
        self._started = False
        try:
            self.raw.commit()
        except Exception as exc:
            _reraise(exc)  # a constraint checked only at the end (DEFERRABLE)

    def rollback(self) -> None:
        self._started = False
        self.raw.rollback()

    def close(self) -> None:
        """Closes the connection, or gives it back to the pool. Remige calls it at the end of the scope."""
        if self._closed:
            return
        self._closed = True
        if self._release is None:
            self.raw.close()
            return
        # uncommitted changes must not pass on to the next request
        try:
            self.raw.rollback()
        except Exception:  # noqa: BLE001 - broken connection: the pool discards it by itself
            pass
        self._release(self.raw)


class AsyncCursor(Protocol):
    """The cursor of an async connection: ``description``, ``rowcount`` and reads with ``await``."""

    @property
    def description(self) -> Any: ...
    @property
    def rowcount(self) -> int: ...
    async def fetchall(self) -> list[Any]: ...
    async def fetchone(self) -> Any: ...


class AsyncDBAPIConnection(Protocol):
    """An async connection, like ``psycopg.AsyncConnection``."""

    async def execute(self, query: Any, params: Any = None) -> AsyncCursor: ...
    async def commit(self) -> None: ...
    async def rollback(self) -> None: ...
    async def close(self) -> None: ...


class AsyncConnection:
    """The connection of a request for ``async`` code: the same methods as
    :class:`Connection`, to use with ``await``.

    It doesn't block the event loop while it waits for the database, so it's the one to use in
    ``async def`` endpoints (FastAPI, Starlette, ...) and in async commands::

        class UserRepository:
            def __init__(self, db: AsyncConnection) -> None:
                self.db = db

            async def all(self) -> list[dict[str, Any]]:
                return await self.db.fetch_all("SELECT id, name FROM users")

    It connects to the database at the first ``await``, not when it's created: so the
    Container builds it without ``await``. ``app.scope_async()`` (or the ASGI middleware)
    closes it at the end of the request.
    """

    def __init__(
        self,
        opener: Callable[[], Awaitable[AsyncDBAPIConnection]],
        release: Callable[[AsyncDBAPIConnection], Awaitable[None]] | None = None,
        placeholder: str = "?",
    ) -> None:
        self._opener = opener
        self._release = release
        self._raw: AsyncDBAPIConnection | None = None
        self.placeholder = placeholder
        self._started = False  # as in Connection

    async def raw(self) -> AsyncDBAPIConnection:
        """The driver's async connection, opened at first use."""
        if self._raw is None:
            self._raw = await self._opener()
        return self._raw

    async def execute(self, sql: str, params: Params = ()) -> AsyncCursor:
        """Runs a query and returns the driver's cursor (like :meth:`Connection.execute`)."""
        raw = await self.raw()
        try:
            # without parameters the driver looks for no placeholders: `LIKE 'a%'` works
            cursor = await raw.execute(sql, params or None)
        except Exception as exc:
            if not _stale_read(exc, self._started):
                _reraise(exc)
            await raw.rollback()  # the transaction wrote nothing: nothing is lost
            try:
                cursor = await raw.execute(sql, params or None)
            except Exception as retry:
                _reraise(retry)
        self._started = True
        return cursor

    @overload
    async def fetch_all(self, sql: str, params: Params = ()) -> list[dict[str, Any]]: ...
    @overload
    async def fetch_all[T](self, sql: str, params: Params = (), *, into: Callable[..., T]) -> list[T]: ...
    async def fetch_all(
        self, sql: str, params: Params = (), *, into: Callable[..., Any] | None = None
    ) -> list[Any]:
        """All the rows of the result, each as ``{column: value}`` (or as ``into``)."""
        cursor = await self.execute(sql, params)
        columns = [column[0] for column in cursor.description or ()]
        return _build([dict(zip(columns, row, strict=True)) for row in await cursor.fetchall()], into)

    @overload
    async def fetch_one(self, sql: str, params: Params = ()) -> dict[str, Any] | None: ...
    @overload
    async def fetch_one[T](self, sql: str, params: Params = (), *, into: Callable[..., T]) -> T | None: ...
    async def fetch_one(
        self, sql: str, params: Params = (), *, into: Callable[..., Any] | None = None
    ) -> Any:
        """The first row of the result as a dictionary (or as ``into``), or ``None``."""
        cursor = await self.execute(sql, params)
        row = await cursor.fetchone()
        if row is None:
            return None
        columns = [column[0] for column in cursor.description or ()]
        return _build_one(dict(zip(columns, row, strict=True)), into)

    async def fetch_value(self, sql: str, params: Params = ()) -> Any:
        """The first value of the first row, or ``None``."""
        row = await (await self.execute(sql, params)).fetchone()
        return None if row is None else row[0]

    def table(self, name: str) -> AsyncQuery[dict[str, Any]]:
        """A query on a table, with the query builder (see :meth:`Connection.table`)::

        await db.table("users").where("active", True).order_by("name").get()
        """
        from .query import AsyncQuery  # here: query.py imports this module

        return AsyncQuery(self, name)

    async def insert(self, table: str, rows: Rows) -> int:
        """Like :meth:`Connection.insert`."""
        statements = _insert_statements(table, rows, self.placeholder)
        for sql, params in statements:
            await self.execute(sql, params)
        return len(statements)

    async def update(self, table: str, values: dict[str, Any], where: dict[str, Any]) -> int:
        """Like :meth:`Connection.update`."""
        sql, params = _update_statement(table, values, where, self.placeholder)
        return int((await self.execute(sql, params)).rowcount)

    async def delete(self, table: str, where: dict[str, Any]) -> int:
        """Like :meth:`Connection.delete`."""
        sql, params = _delete_statement(table, where, self.placeholder)
        return int((await self.execute(sql, params)).rowcount)

    async def commit(self) -> None:
        self._started = False
        if self._raw is not None:
            try:
                await self._raw.commit()
            except Exception as exc:
                _reraise(exc)  # a constraint checked only at the end (DEFERRABLE)

    async def rollback(self) -> None:
        self._started = False
        if self._raw is not None:
            await self._raw.rollback()

    async def aclose(self) -> None:
        """Closes the connection (or gives it back to the pool), if it was opened.

        Remige calls it at the end of the scope.
        """
        if self._raw is not None:
            raw, self._raw = self._raw, None
            if self._release is None:
                await raw.close()
                return
            try:
                await raw.rollback()  # like Connection.close(): no open transactions in the pool
            except Exception:  # noqa: BLE001 - broken connection: the pool discards it by itself
                pass
            await self._release(raw)


def _stale_read(exc: Exception, started: bool) -> bool:
    """SQLite: a transaction that has only read can't write, because another one is writing.

    In WAL mode a transaction sees the database as it was at its first read. To write it
    must take the write lock, and SQLite refuses it right away, without waiting:

    - ``SQLITE_BUSY_SNAPSHOT``: another connection committed after that read, and the
      transaction would write on stale data;
    - ``SQLITE_BUSY``, with an open read (``started``): another connection is writing.
      Waiting for it wouldn't help: after its commit the data read would be stale.

    A transaction that has already written holds the lock and never gets these errors,
    so it has nothing to lose: :meth:`Connection.execute` rolls back and retries the
    statement in a new transaction, which waits its turn and sees the latest data.
    It's what PostgreSQL does in ``READ COMMITTED``, where every statement sees the latest
    commits. Without open reads ``SQLITE_BUSY`` comes after the wait (``timeout``): it stays.
    """
    name = getattr(exc, "sqlite_errorname", None)
    return name == "SQLITE_BUSY_SNAPSHOT" or (started and name == "SQLITE_BUSY")


def _reraise(exc: Exception) -> NoReturn:
    """Raises the driver's exception again: translated into :class:`IntegrityError` or
    :class:`DataError`, if it is one.

    ``from None``: the driver's exception would print the values (``Key (email)=(ada@...)``)
    in every traceback, in the log and in ``failed_jobs``.
    """
    error = integrity_error(exc) or data_error(exc)
    if error is None:
        raise exc
    raise error from None


# -- rows as objects --------------------------------------------------------------


def _build(rows: list[dict[str, Any]], into: Callable[..., Any] | None) -> list[Any]:
    return rows if into is None else [into(**row) for row in rows]


def _build_one(row: dict[str, Any], into: Callable[..., Any] | None) -> Any:
    return row if into is None else into(**row)


# -- the SQL of insert, update and delete ---------------------------------------


def quote(name: str) -> str:
    """A table or column name in double quotes: ``"users"``."""
    if "\x00" in name:
        raise ValueError(f"The name {name!r} holds the NUL character: no database accepts it.")
    return '"' + name.replace('"', '""') + '"'


def _insert_statements(table: str, rows: Rows, placeholder: str) -> list[tuple[str, list[Any]]]:
    rows = [rows] if isinstance(rows, dict) else list(rows)
    statements: list[tuple[str, list[Any]]] = []
    for row in rows:
        if not row:
            raise ValueError(f"insert('{table}'): a row without columns.")
        columns = ", ".join(quote(column) for column in row)
        marks = ", ".join(placeholder for _ in row)
        sql = f"INSERT INTO {quote(table)} ({columns}) VALUES ({marks})"
        statements.append((sql, list(row.values())))
    return statements


def _where(where: dict[str, Any], placeholder: str) -> tuple[str, list[Any]]:
    if not where:
        raise ValueError("Empty where: to change every row write the SQL with db.execute(...).")
    parts: list[str] = []
    params: list[Any] = []
    for column, value in where.items():
        if value is None:
            parts.append(f"{quote(column)} IS NULL")
        elif isinstance(value, list | tuple | set | frozenset):
            values = list(value)
            if not values:
                raise ValueError(f"where: the list of '{column}' is empty.")
            parts.append(f"{quote(column)} IN ({', '.join(placeholder for _ in values)})")
            params.extend(values)
        else:
            parts.append(f"{quote(column)} = {placeholder}")
            params.append(value)
    return " AND ".join(parts), params


def _update_statement(
    table: str, values: dict[str, Any], where: dict[str, Any], placeholder: str
) -> tuple[str, list[Any]]:
    if not values:
        raise ValueError(f"update('{table}'): no columns to update.")
    assignments = ", ".join(f"{quote(column)} = {placeholder}" for column in values)
    condition, params = _where(where, placeholder)
    return f"UPDATE {quote(table)} SET {assignments} WHERE {condition}", [*values.values(), *params]


def _delete_statement(table: str, where: dict[str, Any], placeholder: str) -> tuple[str, list[Any]]:
    condition, params = _where(where, placeholder)
    return f"DELETE FROM {quote(table)} WHERE {condition}", params
