"""Connection pool: connections kept open and lent to requests.

Without a pool every request opens a connection and closes it at the end. With the pool
the application keeps a few connections open for its whole life: every request borrows
one and gives it back at the end, without closing it. This saves the connection time
(for PostgreSQL over the network: authentication, TLS, ...) and the server never gets
more than ``DB_POOL_MAX`` connections from this application.

Turn it on with the settings::

    DB_POOL=true
    DB_POOL_MIN=1        # connections always open
    DB_POOL_MAX=10       # at most; beyond that, requests wait
    DB_POOL_TIMEOUT=30   # seconds to wait for a free connection, then an error

The included pool is PostgreSQL's (``psycopg_pool``, in the ``remige[postgres]`` extra):
it checks the connection before lending it, recreates the dropped ones and renews them after
an hour. SQLite doesn't need one: opening a local file costs very little. For other databases:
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
    """The size of the pool, from the ``DB_POOL_*`` settings."""

    min_size: int = 1
    max_size: int = 10
    timeout: float = 30.0

    def __post_init__(self) -> None:
        if self.min_size < 0 or self.max_size < 1 or self.min_size > self.max_size:
            raise ConfigError(
                f"Invalid pool: DB_POOL_MIN={self.min_size}, DB_POOL_MAX={self.max_size} "
                "(it needs 0 <= DB_POOL_MIN <= DB_POOL_MAX and DB_POOL_MAX >= 1)."
            )
        if self.timeout <= 0:
            raise ConfigError(f"DB_POOL_TIMEOUT must be greater than zero (it is {self.timeout}).")

    @classmethod
    def from_config(cls, config: Config) -> PoolSettings | None:
        """The pool settings, or ``None`` if ``DB_POOL`` is off."""
        if not config.get_bool("DB_POOL", False):
            return None
        timeout = config.get_float("DB_POOL_TIMEOUT", None)
        return cls(
            min_size=config.get_int("DB_POOL_MIN", 1),
            max_size=config.get_int("DB_POOL_MAX", 10),
            timeout=30.0 if timeout is None else timeout,
        )


class Pool(Protocol):
    """A sync pool: it lends (``getconn``) and takes back (``putconn``) DB-API connections."""

    def getconn(self) -> DBAPIConnection: ...
    def putconn(self, conn: DBAPIConnection) -> None: ...
    def close(self) -> None: ...


class AsyncPool(Protocol):
    """The async version of :class:`Pool`."""

    async def getconn(self) -> AsyncDBAPIConnection: ...
    async def putconn(self, conn: AsyncDBAPIConnection) -> None: ...
    async def close(self) -> None: ...


#: creates the pool: it receives the database URL and the sizes.
PoolDriver = Callable[[str, PoolSettings], Pool]
#: the async version, opened with ``await`` (it needs a running event loop).
AsyncPoolDriver = Callable[[str, PoolSettings], Awaitable[AsyncPool]]


def pool_postgres(url: str, settings: PoolSettings) -> Pool:
    """The PostgreSQL pool: ``psycopg_pool.ConnectionPool``."""
    psycopg_pool = _psycopg_pool()
    return cast(
        Pool,
        psycopg_pool.ConnectionPool(
            url,
            min_size=settings.min_size,
            max_size=settings.max_size,
            timeout=settings.timeout,
            check=psycopg_pool.ConnectionPool.check_connection,  # discards dropped connections
            name="remige",
            open=True,
        ),
    )


async def pool_postgres_async(url: str, settings: PoolSettings) -> AsyncPool:
    """The async PostgreSQL pool: ``psycopg_pool.AsyncConnectionPool``."""
    psycopg_pool = _psycopg_pool()
    pool = psycopg_pool.AsyncConnectionPool(
        url,
        min_size=settings.min_size,
        max_size=settings.max_size,
        timeout=settings.timeout,
        check=psycopg_pool.AsyncConnectionPool.check_connection,
        name="remige-async",
        open=False,  # opened below, inside the event loop
    )
    await pool.open()
    return cast(AsyncPool, pool)


def _psycopg_pool() -> Any:
    try:
        return importlib.import_module("psycopg_pool")
    except ImportError:
        raise ConfigError(
            'DB_POOL=true needs the psycopg_pool package: install it with `pip install "remige[postgres]"`.'
        ) from None
