"""Pool di connessioni: connessioni tenute aperte e prestate alle richieste.

Senza pool ogni richiesta apre una connessione e la chiude alla fine. Con il pool
l'applicazione tiene aperte alcune connessioni per tutta la sua vita: ogni richiesta ne
prende una in prestito e a fine richiesta la restituisce, senza chiuderla. Si risparmia
il tempo di connessione (per PostgreSQL in rete: autenticazione, TLS, ...) e il server
non riceve mai più di ``DB_POOL_MAX`` connessioni da questa applicazione.

Si attiva con le impostazioni::

    DB_POOL=true
    DB_POOL_MIN=1        # connessioni sempre aperte
    DB_POOL_MAX=10       # al massimo; oltre, le richieste aspettano
    DB_POOL_TIMEOUT=30   # secondi di attesa per una connessione libera, poi errore

Il pool incluso è quello di PostgreSQL (``psycopg_pool``, nell'extra ``remige[postgres]``):
controlla la connessione prima di prestarla, ricrea quelle cadute e le rinnova dopo un'ora.
SQLite non ne ha bisogno: aprire un file locale costa pochissimo. Per altri database:
``Database.register_driver(..., pool=..., async_pool=...)``.
"""

from __future__ import annotations

import importlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol, cast

from ...config import Config
from ...exceptions import ConfigError
from .connection import AsyncDBAPIConnection, DBAPIConnection


@dataclass(frozen=True)
class PoolSettings:
    """Le dimensioni del pool, dalle impostazioni ``DB_POOL_*``."""

    min_size: int = 1
    max_size: int = 10
    timeout: float = 30.0

    def __post_init__(self) -> None:
        if self.min_size < 0 or self.max_size < 1 or self.min_size > self.max_size:
            raise ConfigError(
                f"Pool non valido: DB_POOL_MIN={self.min_size}, DB_POOL_MAX={self.max_size} "
                "(serve 0 <= DB_POOL_MIN <= DB_POOL_MAX e DB_POOL_MAX >= 1)."
            )
        if self.timeout <= 0:
            raise ConfigError(f"DB_POOL_TIMEOUT deve essere maggiore di zero (è {self.timeout}).")

    @classmethod
    def from_config(cls, config: Config) -> PoolSettings | None:
        """Le impostazioni del pool, o ``None`` se ``DB_POOL`` non è attivo."""
        if not config.get_bool("DB_POOL", False):
            return None
        timeout = config.get_float("DB_POOL_TIMEOUT", None)
        return cls(
            min_size=config.get_int("DB_POOL_MIN", 1),
            max_size=config.get_int("DB_POOL_MAX", 10),
            timeout=30.0 if timeout is None else timeout,
        )


class Pool(Protocol):
    """Un pool sincrono: presta (``getconn``) e riprende (``putconn``) connessioni DB-API."""

    def getconn(self) -> DBAPIConnection: ...
    def putconn(self, conn: DBAPIConnection) -> None: ...
    def close(self) -> None: ...


class AsyncPool(Protocol):
    """La versione asincrona di :class:`Pool`."""

    async def getconn(self) -> AsyncDBAPIConnection: ...
    async def putconn(self, conn: AsyncDBAPIConnection) -> None: ...
    async def close(self) -> None: ...


#: crea il pool: riceve l'URL del database e le dimensioni.
PoolDriver = Callable[[str, PoolSettings], Pool]
#: la versione asincrona, che si apre con ``await`` (serve un event loop attivo).
AsyncPoolDriver = Callable[[str, PoolSettings], Awaitable[AsyncPool]]


def pool_postgres(url: str, settings: PoolSettings) -> Pool:
    """Il pool di PostgreSQL: ``psycopg_pool.ConnectionPool``."""
    psycopg_pool = _psycopg_pool()
    return cast(
        Pool,
        psycopg_pool.ConnectionPool(
            url,
            min_size=settings.min_size,
            max_size=settings.max_size,
            timeout=settings.timeout,
            check=psycopg_pool.ConnectionPool.check_connection,  # scarta le connessioni cadute
            name="remige",
            open=True,
        ),
    )


async def pool_postgres_async(url: str, settings: PoolSettings) -> AsyncPool:
    """Il pool asincrono di PostgreSQL: ``psycopg_pool.AsyncConnectionPool``."""
    psycopg_pool = _psycopg_pool()
    pool = psycopg_pool.AsyncConnectionPool(
        url,
        min_size=settings.min_size,
        max_size=settings.max_size,
        timeout=settings.timeout,
        check=psycopg_pool.AsyncConnectionPool.check_connection,
        name="remige-async",
        open=False,  # si apre qui sotto, dentro l'event loop
    )
    await pool.open()
    return cast(AsyncPool, pool)


def _psycopg_pool() -> Any:
    try:
        return importlib.import_module("psycopg_pool")
    except ImportError:
        raise ConfigError(
            "DB_POOL=true richiede il pacchetto psycopg_pool: "
            'installalo con `pip install "remige[postgres]"`.'
        ) from None
