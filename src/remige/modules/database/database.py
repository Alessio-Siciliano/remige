"""Come aprire le connessioni: :class:`Database` e i driver per ogni tipo di database SQL."""

from __future__ import annotations

import importlib
import importlib.util
import logging
import sqlite3
import sys
import threading
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, ClassVar, cast
from urllib.parse import urlsplit

from ...exceptions import ConfigError

if TYPE_CHECKING:
    import asyncio
from .connection import AsyncConnection, AsyncCursor, AsyncDBAPIConnection, Connection, DBAPIConnection
from .pool import (
    AsyncPool,
    AsyncPoolDriver,
    Pool,
    PoolDriver,
    PoolSettings,
    pool_postgres,
    pool_postgres_async,
)

#: una funzione che riceve l'URL del database e apre una connessione DB-API.
Driver = Callable[[str], DBAPIConnection]
#: la versione asincrona: riceve l'URL e restituisce (con ``await``) una connessione asincrona.
AsyncDriver = Callable[[str], Awaitable[AsyncDBAPIConnection]]


class Database:
    """Sa come aprire connessioni verso il database indicato dall'URL.

    Controlla subito che esista un driver per l'URL e che il suo pacchetto sia installato:
    un errore di configurazione ferma l'avvio dell'applicazione, non la prima richiesta.

    Con ``pool`` le connessioni vengono da un pool (vedi :mod:`.pool`), creato al primo uso:
    :meth:`connect` ne presta una e :meth:`Connection.close` la restituisce. Il pool si chiude
    con l'applicazione (``app.shutdown()`` / ``await app.shutdown_async()``).
    """

    #: driver disponibili, per schema dell'URL (``sqlite://...``).
    drivers: ClassVar[dict[str, Driver]] = {}
    #: driver asincroni, per schema dell'URL: li usa :class:`AsyncConnection`.
    async_drivers: ClassVar[dict[str, AsyncDriver]] = {}
    #: il pacchetto Python richiesto da ogni driver, con il comando per installarlo.
    requirements: ClassVar[dict[str, tuple[str, str]]] = {}
    #: pool di connessioni, per schema dell'URL (``DB_POOL=true``).
    pool_drivers: ClassVar[dict[str, PoolDriver]] = {}
    #: pool asincroni, per schema dell'URL: li usa :class:`AsyncConnection`.
    async_pool_drivers: ClassVar[dict[str, AsyncPoolDriver]] = {}
    #: il pacchetto richiesto dal pool, con il comando per installarlo.
    pool_requirements: ClassVar[dict[str, tuple[str, str]]] = {}
    #: il segnaposto dei parametri di ogni driver, per ``db.insert``/``update``/``delete``.
    placeholders: ClassVar[dict[str, str]] = {}

    def __init__(self, url: str, pool: PoolSettings | None = None) -> None:
        self.url = url
        scheme = urlsplit(url).scheme
        if scheme not in self.drivers:
            available = ", ".join(sorted(self.drivers)) or "nessuno"
            raise ConfigError(
                f"Nessun driver per il database '{scheme}' (DATABASE_URL={without_password(url)}). "
                f"Disponibili: {available}."
            )
        if scheme in self.requirements:
            package, install = self.requirements[scheme]
            if not _installed(package):
                raise ConfigError(
                    f"DATABASE_URL={without_password(url)} richiede il pacchetto '{package}': "
                    f"installalo con `{install}`."
                )
        if pool is not None:
            if scheme not in self.pool_drivers:
                raise ConfigError(
                    f"DB_POOL=true non è disponibile per il database '{scheme}': "
                    "il pool incluso è quello di PostgreSQL."
                )
            if scheme in self.pool_requirements:
                package, install = self.pool_requirements[scheme]
                if not _installed(package):
                    raise ConfigError(
                        f"DB_POOL=true richiede il pacchetto '{package}': installalo con `{install}`."
                    )
        self.scheme = scheme
        self.pool_settings = pool
        self._driver = self.drivers[scheme]
        self._pool: Pool | None = None
        self._pool_lock = threading.Lock()
        self._async_pool: AsyncPool | None = None
        self._async_pool_task: asyncio.Future[AsyncPool] | None = None  # apre il pool asincrono

    @classmethod
    def register_driver(
        cls,
        scheme: str,
        driver: Driver,
        *,
        async_driver: AsyncDriver | None = None,
        requires: tuple[str, str] | None = None,
        pool: PoolDriver | None = None,
        async_pool: AsyncPoolDriver | None = None,
        pool_requires: tuple[str, str] | None = None,
        placeholder: str = "?",
    ) -> None:
        """Aggiunge un driver: ``driver(url)`` deve restituire una connessione DB-API.

        Args:
            scheme: lo schema dell'URL, es. ``"mysql"`` per ``mysql://...``.
            driver: la funzione che apre la connessione.
            async_driver: la versione asincrona, per :class:`AsyncConnection` (facoltativa).
            requires: ``(pacchetto, comando per installarlo)``, controllato all'avvio.
            pool: crea il pool di connessioni, per ``DB_POOL=true`` (facoltativo).
            async_pool: la versione asincrona del pool (facoltativa).
            pool_requires: il pacchetto richiesto dal pool, controllato all'avvio.
            placeholder: il segnaposto dei parametri del driver (``paramstyle`` della PEP 249):
                ``"?"`` (``qmark``, es. sqlite3, pyodbc) o ``"%s"`` (``format``, es. psycopg, pymysql).
        """
        cls.drivers[scheme] = driver
        cls.placeholders[scheme] = placeholder
        if async_driver is not None:
            cls.async_drivers[scheme] = async_driver
        if requires is not None:
            cls.requirements[scheme] = requires
        if pool is not None:
            cls.pool_drivers[scheme] = pool
        if async_pool is not None:
            cls.async_pool_drivers[scheme] = async_pool
        if pool_requires is not None:
            cls.pool_requirements[scheme] = pool_requires

    def connect(self) -> Connection:
        """Apre una nuova connessione o, con il pool, ne prende una in prestito."""
        placeholder = self.placeholder
        if self.pool_settings is None:
            return Connection(self._driver(self.url), placeholder=placeholder)
        pool = self._sync_pool()
        return Connection(pool.getconn(), release=pool.putconn, placeholder=placeholder)

    @property
    def placeholder(self) -> str:
        """Il segnaposto dei parametri del driver: ``?`` (SQLite) o ``%s`` (PostgreSQL)."""
        return self.placeholders.get(self.scheme, "?")

    def connect_async(self) -> AsyncConnection:
        """Una connessione asincrona, che si collega al primo ``await``.

        Raises:
            ConfigError: se il database non ha un driver asincrono.
        """
        async_driver = self.async_drivers.get(self.scheme)
        if async_driver is None:
            raise ConfigError(f"Il database '{self.scheme}' non ha un driver asincrono: usa Connection.")
        if self.pool_settings is not None and self.scheme in self.async_pool_drivers:
            return AsyncConnection(
                self._borrow_async, release=self._give_back_async, placeholder=self.placeholder
            )
        url = self.url
        return AsyncConnection(lambda: async_driver(url), placeholder=self.placeholder)

    def close(self) -> None:
        """Chiude il pool, se c'è: la chiama ``app.shutdown()``.

        Il pool asincrono si chiude solo con ``await app.shutdown_async()``.
        """
        with self._pool_lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.close()
        if self._async_pool is not None:
            logging.getLogger("remige").warning(
                "Remige: il pool asincrono del database si chiude con `await app.shutdown_async()`.",
                extra={"event.name": "remige.service.not_closed", "remige.service.name": "database"},
            )

    async def aclose(self) -> None:
        """Chiude i pool, sincrono e asincrono: la chiama ``await app.shutdown_async()``."""
        async_pool, self._async_pool, self._async_pool_task = self._async_pool, None, None
        if async_pool is not None:
            await async_pool.close()
        self.close()

    # -- pool ----------------------------------------------------------------

    def _sync_pool(self) -> Pool:
        with self._pool_lock:  # più thread possono chiedere la prima connessione insieme
            if self._pool is None:
                assert self.pool_settings is not None
                self._pool = self.pool_drivers[self.scheme](self.url, self.pool_settings)
            return self._pool

    async def _borrow_async(self) -> AsyncDBAPIConnection:
        import asyncio

        pool = self._async_pool
        if pool is None:
            # le richieste che arrivano insieme aspettano lo stesso pool, non ne aprono uno a testa
            task = self._async_pool_task
            if task is None:
                assert self.pool_settings is not None
                driver = self.async_pool_drivers[self.scheme]
                task = self._async_pool_task = asyncio.ensure_future(driver(self.url, self.pool_settings))
            try:
                # shield: se questa richiesta viene annullata, l'apertura continua per le altre
                pool = await asyncio.shield(task)
            except Exception:
                self._async_pool_task = None  # apertura fallita: la prossima richiesta ci riprova
                raise
            self._async_pool = pool
        return await pool.getconn()

    async def _give_back_async(self, conn: AsyncDBAPIConnection) -> None:
        if self._async_pool is None:  # il pool è già stato chiuso: chiudi la connessione
            await conn.close()
        else:
            await self._async_pool.putconn(conn)


def _date_as_text(value: date) -> str:
    return value.isoformat()


def _datetime_as_text(value: datetime) -> str:
    return value.isoformat(" ")


# SQLite non ha un tipo per le date: le salva come testo. Gli adattatori predefiniti di sqlite3
# che lo fanno sono deprecati da Python 3.12 (DeprecationWarning a ogni data scritta); questi
# scrivono lo stesso testo, così i database esistenti si leggono come prima. sqlite3 non ha
# adattatori per connessione: valgono per tutto il processo, con lo stesso risultato di quelli
# predefiniti.
sqlite3.register_adapter(date, _date_as_text)
sqlite3.register_adapter(datetime, _datetime_as_text)


def connect_sqlite(url: str) -> sqlite3.Connection:
    """Driver SQLite: ``sqlite:///relativo.db``, ``sqlite:////assoluto.db``, ``sqlite:///:memory:``."""
    path = url.split("://", 1)[1]
    path = path[1:] if path.startswith("/") else path  # sqlite:///x.db -> x.db, sqlite:////x.db -> /x.db
    # check_same_thread=False: con i server web la connessione può essere creata in un thread
    # e chiusa da Remige in un altro, a fine richiesta. Resta comunque di una sola richiesta.
    # Chiavi esterne attive: SQLite le ignora se non lo si chiede a ogni connessione. Il PRAGMA
    # non ha effetto dentro una transazione, quindi va eseguito prima di aprirla.
    # autocommit=False: c'è sempre una transazione aperta, anche per CREATE/ALTER TABLE, così
    # rollback() annulla anche le modifiche allo schema (serve alle migrazioni).
    conn = sqlite3.connect(path or ":memory:", check_same_thread=False, autocommit=True)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        if path not in ("", ":memory:"):
            _use_wal(conn)
        conn.autocommit = False
    except BaseException:
        conn.close()  # una connessione mai consegnata a nessuno: la chiude chi l'ha aperta
        raise
    return conn


#: per quanto si riprova a passare un file nuovo al modo WAL, se un'altra connessione lo sta facendo
_WAL_WAIT = 5.0


def _use_wal(conn: sqlite3.Connection) -> None:
    """Mette il file in modo WAL: chi legge non blocca chi scrive.

    Senza, la transazione sempre aperta di una connessione che ha solo letto impedisce il commit
    di un'altra: per esempio la coda nel database, che salva il job con una connessione sua
    (#44), o il worker e lo scheduler che scrivono mentre l'API legge. È un'impostazione del
    file: resta per chi lo apre dopo, quindi di solito c'è già e non si scrive niente.

    Cambiare modo vuole il file tutto per sé, e SQLite non aspetta: se due connessioni aprono
    insieme un file nuovo (API, worker e scheduler che partono insieme, o i controlli di salute
    in parallelo), una riceve subito "database is locked". Allora riprova finché il file è in
    WAL, cambiato da lei o dall'altra.
    """
    import time

    deadline = time.monotonic() + _WAL_WAIT
    while True:
        try:
            if conn.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


async def connect_sqlite_async(url: str) -> AsyncDBAPIConnection:
    """Driver SQLite asincrono: sqlite3 eseguito in un thread, così l'event loop non si blocca.

    La libreria standard non ha un driver SQLite asincrono; per SQLite, che lavora su un file
    locale, un thread per operazione è la soluzione consigliata (è quello che fa aiosqlite).
    """
    import asyncio  # solo qui: asyncio pesa all'avvio

    return _ThreadedConnection(await asyncio.to_thread(connect_sqlite, url))


class _ThreadedConnection:
    """Una connessione DB-API sincrona resa asincrona eseguendo ogni operazione in un thread."""

    def __init__(self, raw: DBAPIConnection) -> None:
        self._raw = raw

    async def execute(self, query: Any, params: Any = None) -> AsyncCursor:
        import asyncio

        def run() -> Any:
            cursor = self._raw.cursor()
            if params:
                cursor.execute(query, params)
            else:
                cursor.execute(query)
            return cursor

        return _ThreadedCursor(await asyncio.to_thread(run))

    async def commit(self) -> None:
        import asyncio

        await asyncio.to_thread(self._raw.commit)

    async def rollback(self) -> None:
        import asyncio

        await asyncio.to_thread(self._raw.rollback)

    async def close(self) -> None:
        import asyncio

        await asyncio.to_thread(self._raw.close)


class _ThreadedCursor:
    def __init__(self, cursor: Any) -> None:
        self._cursor = cursor

    @property
    def description(self) -> Any:
        return self._cursor.description

    @property
    def rowcount(self) -> int:
        return int(self._cursor.rowcount)

    async def fetchall(self) -> list[Any]:
        import asyncio

        return cast(list[Any], await asyncio.to_thread(self._cursor.fetchall))

    async def fetchone(self) -> Any:
        import asyncio

        return await asyncio.to_thread(self._cursor.fetchone)


def connect_postgres(url: str) -> DBAPIConnection:
    """Driver PostgreSQL (psycopg 3): ``postgresql://utente:password@host:5432/nome``.

    Richiede l'extra ``pip install "remige[postgres]"``.
    """
    try:
        psycopg = importlib.import_module("psycopg")
    except ImportError:
        raise ConfigError(
            f"DATABASE_URL={without_password(url)} richiede il driver PostgreSQL: "
            'installalo con `pip install "remige[postgres]"`.'
        ) from None
    return cast(DBAPIConnection, psycopg.connect(url))


async def connect_postgres_async(url: str) -> AsyncDBAPIConnection:
    """Driver PostgreSQL asincrono (``psycopg.AsyncConnection``). Richiede l'extra ``postgres``."""
    try:
        psycopg = importlib.import_module("psycopg")
    except ImportError:
        raise ConfigError(
            f"DATABASE_URL={without_password(url)} richiede il driver PostgreSQL: "
            'installalo con `pip install "remige[postgres]"`.'
        ) from None
    return cast(AsyncDBAPIConnection, await psycopg.AsyncConnection.connect(url))


def _installed(package: str) -> bool:
    """``True`` se ``package`` si può importare, senza importarlo (psycopg pesa all'avvio)."""
    if package in sys.modules:
        return sys.modules.get(package) is not None  # None: import bloccato di proposito
    return importlib.util.find_spec(package) is not None


def without_password(url: str) -> str:
    """L'URL senza password, da mostrare nei messaggi d'errore."""
    parts = urlsplit(url)
    if parts.password is None:
        return url
    return parts._replace(netloc=parts.netloc.replace(f":{parts.password}@", ":***@", 1)).geturl()


_POSTGRES = ("psycopg", 'pip install "remige[postgres]"')
_POSTGRES_POOL = ("psycopg_pool", 'pip install "remige[postgres]"')

Database.register_driver("sqlite", connect_sqlite, async_driver=connect_sqlite_async)
for _scheme in ("postgresql", "postgres"):
    Database.register_driver(
        _scheme,
        connect_postgres,
        async_driver=connect_postgres_async,
        requires=_POSTGRES,
        pool=pool_postgres,
        async_pool=pool_postgres_async,
        pool_requires=_POSTGRES_POOL,
        placeholder="%s",
    )
