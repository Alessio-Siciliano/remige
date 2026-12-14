"""La connessione di una richiesta: query con righe come dizionari, commit e rollback."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any, NoReturn, Protocol, overload

from .errors import integrity_error

if TYPE_CHECKING:
    from .query import AsyncQuery, Query

#: parametri di una query, posizionali o per nome, con i segnaposto del driver.
Params = Sequence[Any] | dict[str, Any]
#: righe da inserire: un dizionario ``{colonna: valore}`` o una lista di dizionari.
Rows = dict[str, Any] | Sequence[dict[str, Any]]


class DBAPIConnection(Protocol):
    """Una connessione DB-API 2.0 (PEP 249), come quelle di sqlite3 o psycopg."""

    def cursor(self) -> Any: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def close(self) -> None: ...


class Connection:
    """La connessione di una richiesta: query con risultati come dizionari, commit e rollback.

    Avvolge una connessione DB-API del driver, raggiungibile da :attr:`raw` per
    le funzioni specifiche del driver.

    Args:
        raw: la connessione del driver.
        release: con il pool, la funzione che la restituisce al pool. A fine richiesta
            :meth:`close` chiama questa invece di chiudere la connessione.
        placeholder: il segnaposto dei parametri del driver (``?`` per SQLite, ``%s`` per
            PostgreSQL), usato da :meth:`insert`, :meth:`update` e :meth:`delete`.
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
        #: la transazione in corso ha già eseguito qualcosa (e su SQLite ha una lettura aperta)
        self._started = False

    def execute(self, sql: str, params: Params = ()) -> Any:
        """Esegue una query e restituisce il cursore del driver.

        Su SQLite, se la transazione ha solo letto e un'altra connessione scrive, la prima
        scrittura riparte dai dati più recenti invece di fallire: vedi :func:`_stale_read`.

        Raises:
            IntegrityError: (o una sua sottoclasse, come :class:`UniqueViolation`) se il
                database rifiuta la riga per un vincolo; le altre eccezioni del driver
                arrivano così come sono.
        """
        try:
            cursor = self._execute(sql, params)
        except Exception as exc:
            if not _stale_read(exc, self._started):
                _reraise(exc)
            self.raw.rollback()  # la transazione non ha scritto niente: non si perde nulla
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
            # senza parametri il driver non cerca segnaposto: `LIKE 'a%'` funziona anche con psycopg
            cursor.execute(sql)
        return cursor

    @overload
    def fetch_all(self, sql: str, params: Params = ()) -> list[dict[str, Any]]: ...
    @overload
    def fetch_all[T](self, sql: str, params: Params = (), *, into: Callable[..., T]) -> list[T]: ...
    def fetch_all(
        self, sql: str, params: Params = (), *, into: Callable[..., Any] | None = None
    ) -> list[Any]:
        """Tutte le righe del risultato, ognuna come ``{colonna: valore}``.

        Con ``into`` ogni riga diventa un oggetto, ``into(**riga)``: una dataclass, un
        modello Pydantic, ... ::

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
        """La prima riga del risultato come dizionario (o come ``into``), o ``None`` se non ce ne sono."""
        cursor = self.execute(sql, params)
        row = cursor.fetchone()
        if row is None:
            return None
        columns = [column[0] for column in cursor.description or ()]
        return _build_one(dict(zip(columns, row, strict=True)), into)

    def fetch_value(self, sql: str, params: Params = ()) -> Any:
        """Il primo valore della prima riga (es. ``SELECT count(*) ...``), o ``None``."""
        row = self.execute(sql, params).fetchone()
        return None if row is None else row[0]

    def table(self, name: str) -> Query[dict[str, Any]]:
        """Una query su una tabella, con il query builder::

        db.table("users").where("active", True).order_by("name").get()
        """
        from .query import Query  # qui: query.py importa questo modulo

        return Query(self, name)

    # -- scrivere senza SQL ---------------------------------------------------

    def insert(self, table: str, rows: Rows) -> int:
        """Inserisce una riga o più righe e restituisce quante.

        Il segnaposto dei parametri è quello del driver: la stessa chiamata funziona su
        SQLite e PostgreSQL::

            db.insert("settings", {"key": "lingua", "value": "it"})
            db.insert("roles", [{"name": "admin"}, {"name": "editor"}])
        """
        statements = _insert_statements(table, rows, self.placeholder)
        for sql, params in statements:
            self.execute(sql, params)
        return len(statements)

    def update(self, table: str, values: dict[str, Any], where: dict[str, Any]) -> int:
        """Aggiorna le righe che rispettano ``where`` e restituisce quante (vedi :meth:`delete`).

        ::

            db.update("settings", {"value": "en"}, where={"key": "lingua"})
        """
        sql, params = _update_statement(table, values, where, self.placeholder)
        return int(self.execute(sql, params).rowcount)

    def delete(self, table: str, where: dict[str, Any]) -> int:
        """Elimina le righe che rispettano ``where`` e restituisce quante.

        ``where`` è ``{colonna: valore}``, in ``AND``; una lista vale ``IN (...)``, ``None``
        vale ``IS NULL``. Non può essere vuoto: per svuotare una tabella scrivi l'SQL.

        ::

            db.delete("settings", where={"key": ["lingua", "tema"]})
        """
        sql, params = _delete_statement(table, where, self.placeholder)
        return int(self.execute(sql, params).rowcount)

    def commit(self) -> None:
        self._started = False
        try:
            self.raw.commit()
        except Exception as exc:
            _reraise(exc)  # un vincolo controllato solo alla fine (DEFERRABLE)

    def rollback(self) -> None:
        self._started = False
        self.raw.rollback()

    def close(self) -> None:
        """Chiude la connessione, o la restituisce al pool. La chiama Remige a fine scope."""
        if self._closed:
            return
        self._closed = True
        if self._release is None:
            self.raw.close()
            return
        # le modifiche non confermate non devono passare alla prossima richiesta
        try:
            self.raw.rollback()
        except Exception:  # noqa: BLE001 - connessione rotta: il pool la scarta da solo
            pass
        self._release(self.raw)


class AsyncCursor(Protocol):
    """Il cursore di una connessione asincrona: ``description``, ``rowcount`` e letture con ``await``."""

    @property
    def description(self) -> Any: ...
    @property
    def rowcount(self) -> int: ...
    async def fetchall(self) -> list[Any]: ...
    async def fetchone(self) -> Any: ...


class AsyncDBAPIConnection(Protocol):
    """Una connessione asincrona, come ``psycopg.AsyncConnection``."""

    async def execute(self, query: Any, params: Any = None) -> AsyncCursor: ...
    async def commit(self) -> None: ...
    async def rollback(self) -> None: ...
    async def close(self) -> None: ...


class AsyncConnection:
    """La connessione di una richiesta per il codice ``async``: gli stessi metodi di
    :class:`Connection`, da usare con ``await``.

    Non blocca l'event loop mentre aspetta il database, quindi è quella da usare negli
    endpoint ``async def`` (FastAPI, Starlette, ...) e nei comandi async::

        class UtenteRepository:
            def __init__(self, db: AsyncConnection) -> None:
                self.db = db

            async def tutti(self) -> list[dict[str, Any]]:
                return await self.db.fetch_all("SELECT id, name FROM users")

    Si collega al database al primo ``await``, non quando viene creata: così il
    Container la costruisce senza ``await``. La chiude ``app.scope_async()`` (o il
    middleware ASGI) alla fine della richiesta.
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
        self._started = False  # come in Connection

    async def raw(self) -> AsyncDBAPIConnection:
        """La connessione asincrona del driver, aperta al primo utilizzo."""
        if self._raw is None:
            self._raw = await self._opener()
        return self._raw

    async def execute(self, sql: str, params: Params = ()) -> AsyncCursor:
        """Esegue una query e restituisce il cursore del driver (come :meth:`Connection.execute`)."""
        raw = await self.raw()
        try:
            # senza parametri il driver non cerca segnaposto: `LIKE 'a%'` funziona
            cursor = await raw.execute(sql, params or None)
        except Exception as exc:
            if not _stale_read(exc, self._started):
                _reraise(exc)
            await raw.rollback()  # la transazione non ha scritto niente: non si perde nulla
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
        """Tutte le righe del risultato, ognuna come ``{colonna: valore}`` (o come ``into``)."""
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
        """La prima riga del risultato come dizionario (o come ``into``), o ``None``."""
        cursor = await self.execute(sql, params)
        row = await cursor.fetchone()
        if row is None:
            return None
        columns = [column[0] for column in cursor.description or ()]
        return _build_one(dict(zip(columns, row, strict=True)), into)

    async def fetch_value(self, sql: str, params: Params = ()) -> Any:
        """Il primo valore della prima riga, o ``None``."""
        row = await (await self.execute(sql, params)).fetchone()
        return None if row is None else row[0]

    def table(self, name: str) -> AsyncQuery[dict[str, Any]]:
        """Una query su una tabella, con il query builder (vedi :meth:`Connection.table`)::

        await db.table("users").where("active", True).order_by("name").get()
        """
        from .query import AsyncQuery  # qui: query.py importa questo modulo

        return AsyncQuery(self, name)

    async def insert(self, table: str, rows: Rows) -> int:
        """Come :meth:`Connection.insert`."""
        statements = _insert_statements(table, rows, self.placeholder)
        for sql, params in statements:
            await self.execute(sql, params)
        return len(statements)

    async def update(self, table: str, values: dict[str, Any], where: dict[str, Any]) -> int:
        """Come :meth:`Connection.update`."""
        sql, params = _update_statement(table, values, where, self.placeholder)
        return int((await self.execute(sql, params)).rowcount)

    async def delete(self, table: str, where: dict[str, Any]) -> int:
        """Come :meth:`Connection.delete`."""
        sql, params = _delete_statement(table, where, self.placeholder)
        return int((await self.execute(sql, params)).rowcount)

    async def commit(self) -> None:
        self._started = False
        if self._raw is not None:
            try:
                await self._raw.commit()
            except Exception as exc:
                _reraise(exc)  # un vincolo controllato solo alla fine (DEFERRABLE)

    async def rollback(self) -> None:
        self._started = False
        if self._raw is not None:
            await self._raw.rollback()

    async def aclose(self) -> None:
        """Chiude la connessione (o la restituisce al pool), se è stata aperta.

        La chiama Remige a fine scope.
        """
        if self._raw is not None:
            raw, self._raw = self._raw, None
            if self._release is None:
                await raw.close()
                return
            try:
                await raw.rollback()  # come Connection.close(): niente transazioni aperte nel pool
            except Exception:  # noqa: BLE001 - connessione rotta: il pool la scarta da solo
                pass
            await self._release(raw)


def _stale_read(exc: Exception, started: bool) -> bool:
    """SQLite: una transazione che ha solo letto non può scrivere, perché un'altra scrive.

    In modo WAL una transazione vede il database com'era alla sua prima lettura. Per scrivere
    deve prendere il lucchetto di scrittura, e SQLite glielo rifiuta subito, senza aspettare:

    - ``SQLITE_BUSY_SNAPSHOT``: un'altra connessione ha fatto commit dopo quella lettura, e la
      transazione scriverebbe su dati vecchi;
    - ``SQLITE_BUSY``, con una lettura aperta (``started``): un'altra connessione sta
      scrivendo. Aspettarla non servirebbe: dopo il suo commit i dati letti sarebbero vecchi.

    Una transazione che ha già scritto tiene il lucchetto e non riceve mai questi errori,
    quindi non ha niente da perdere: :meth:`Connection.execute` fa rollback e riprova
    l'istruzione in una transazione nuova, che aspetta il suo turno e vede i dati più recenti.
    È quello che fa PostgreSQL in ``READ COMMITTED``, dove ogni istruzione vede gli ultimi
    commit. Senza letture aperte ``SQLITE_BUSY`` arriva dopo l'attesa (``timeout``): resta.
    """
    name = getattr(exc, "sqlite_errorname", None)
    return name == "SQLITE_BUSY_SNAPSHOT" or (started and name == "SQLITE_BUSY")


def _reraise(exc: Exception) -> NoReturn:
    """Rilancia l'eccezione del driver: tradotta in :class:`IntegrityError`, se lo è."""
    error = integrity_error(exc)
    if error is None:
        raise exc
    raise error from exc


# -- righe come oggetti -----------------------------------------------------------


def _build(rows: list[dict[str, Any]], into: Callable[..., Any] | None) -> list[Any]:
    return rows if into is None else [into(**row) for row in rows]


def _build_one(row: dict[str, Any], into: Callable[..., Any] | None) -> Any:
    return row if into is None else into(**row)


# -- l'SQL di insert, update e delete -------------------------------------------


def quote(name: str) -> str:
    """Un nome di tabella o colonna tra virgolette doppie: ``"users"``."""
    return '"' + name.replace('"', '""') + '"'


def _insert_statements(table: str, rows: Rows, placeholder: str) -> list[tuple[str, list[Any]]]:
    rows = [rows] if isinstance(rows, dict) else list(rows)
    statements: list[tuple[str, list[Any]]] = []
    for row in rows:
        if not row:
            raise ValueError(f"insert('{table}'): una riga senza colonne.")
        columns = ", ".join(quote(column) for column in row)
        marks = ", ".join(placeholder for _ in row)
        sql = f"INSERT INTO {quote(table)} ({columns}) VALUES ({marks})"
        statements.append((sql, list(row.values())))
    return statements


def _where(where: dict[str, Any], placeholder: str) -> tuple[str, list[Any]]:
    if not where:
        raise ValueError("where vuoto: per toccare tutte le righe scrivi l'SQL con db.execute(...).")
    parts: list[str] = []
    params: list[Any] = []
    for column, value in where.items():
        if value is None:
            parts.append(f"{quote(column)} IS NULL")
        elif isinstance(value, list | tuple | set | frozenset):
            values = list(value)
            if not values:
                raise ValueError(f"where: la lista di '{column}' è vuota.")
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
        raise ValueError(f"update('{table}'): nessuna colonna da aggiornare.")
    assignments = ", ".join(f"{quote(column)} = {placeholder}" for column in values)
    condition, params = _where(where, placeholder)
    return f"UPDATE {quote(table)} SET {assignments} WHERE {condition}", [*values.values(), *params]


def _delete_statement(table: str, where: dict[str, Any], placeholder: str) -> tuple[str, list[Any]]:
    condition, params = _where(where, placeholder)
    return f"DELETE FROM {quote(table)} WHERE {condition}", params
