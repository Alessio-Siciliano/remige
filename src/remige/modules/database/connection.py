"""La connessione di una richiesta: query con righe come dizionari, commit e rollback."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Protocol

#: parametri di una query, posizionali o per nome, con i segnaposto del driver.
Params = Sequence[Any] | dict[str, Any]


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
    """

    def __init__(
        self, raw: DBAPIConnection, release: Callable[[DBAPIConnection], None] | None = None
    ) -> None:
        self.raw = raw
        self._release = release
        self._closed = False

    def execute(self, sql: str, params: Params = ()) -> Any:
        """Esegue una query e restituisce il cursore del driver."""
        cursor = self.raw.cursor()
        if params:
            cursor.execute(sql, params)
        else:
            # senza parametri il driver non cerca segnaposto: `LIKE 'a%'` funziona anche con psycopg
            cursor.execute(sql)
        return cursor

    def fetch_all(self, sql: str, params: Params = ()) -> list[dict[str, Any]]:
        """Tutte le righe del risultato, ognuna come ``{colonna: valore}``."""
        cursor = self.execute(sql, params)
        columns = [column[0] for column in cursor.description or ()]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]

    def fetch_one(self, sql: str, params: Params = ()) -> dict[str, Any] | None:
        """La prima riga del risultato come dizionario, o ``None`` se non ce ne sono."""
        cursor = self.execute(sql, params)
        row = cursor.fetchone()
        if row is None:
            return None
        columns = [column[0] for column in cursor.description or ()]
        return dict(zip(columns, row, strict=True))

    def fetch_value(self, sql: str, params: Params = ()) -> Any:
        """Il primo valore della prima riga (es. ``SELECT count(*) ...``), o ``None``."""
        row = self.execute(sql, params).fetchone()
        return None if row is None else row[0]

    def commit(self) -> None:
        self.raw.commit()

    def rollback(self) -> None:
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
    """Il cursore di una connessione asincrona: ``description`` e letture con ``await``."""

    @property
    def description(self) -> Any: ...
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
    ) -> None:
        self._opener = opener
        self._release = release
        self._raw: AsyncDBAPIConnection | None = None

    async def raw(self) -> AsyncDBAPIConnection:
        """La connessione asincrona del driver, aperta al primo utilizzo."""
        if self._raw is None:
            self._raw = await self._opener()
        return self._raw

    async def execute(self, sql: str, params: Params = ()) -> AsyncCursor:
        """Esegue una query e restituisce il cursore del driver."""
        raw = await self.raw()
        # senza parametri il driver non cerca segnaposto: `LIKE 'a%'` funziona
        return await raw.execute(sql, params or None)

    async def fetch_all(self, sql: str, params: Params = ()) -> list[dict[str, Any]]:
        """Tutte le righe del risultato, ognuna come ``{colonna: valore}``."""
        cursor = await self.execute(sql, params)
        columns = [column[0] for column in cursor.description or ()]
        return [dict(zip(columns, row, strict=True)) for row in await cursor.fetchall()]

    async def fetch_one(self, sql: str, params: Params = ()) -> dict[str, Any] | None:
        """La prima riga del risultato come dizionario, o ``None`` se non ce ne sono."""
        cursor = await self.execute(sql, params)
        row = await cursor.fetchone()
        if row is None:
            return None
        columns = [column[0] for column in cursor.description or ()]
        return dict(zip(columns, row, strict=True))

    async def fetch_value(self, sql: str, params: Params = ()) -> Any:
        """Il primo valore della prima riga, o ``None``."""
        row = await (await self.execute(sql, params)).fetchone()
        return None if row is None else row[0]

    async def commit(self) -> None:
        if self._raw is not None:
            await self._raw.commit()

    async def rollback(self) -> None:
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
