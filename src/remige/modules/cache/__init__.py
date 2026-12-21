"""Cache: keep expensive results aside, with an expiry.

Turn it on with :class:`CacheProvider` and ask for a :class:`Cache` in the constructor::

    class Rates:
        def __init__(self, cache: Cache, client: CurrencyClient) -> None:
            self.cache = cache
            self.client = client

        def euro_dollar(self) -> float:
            # downloaded at most once every 10 minutes
            return self.cache.remember("rate:eur-usd", self.client.fetch_rate, ttl=600)

Settings (environment variables or ``.env``):

    ``CACHE_DRIVER``  ``memory`` (default: in the process memory) or ``database`` (in a table,
                      shared by every process and pod)
    ``CACHE_TTL``     the default duration in seconds (empty: no expiry)
    ``CACHE_TABLE``   the table of ``CACHE_DRIVER=database`` (default ``cache``)

Values are stored as JSON, with both drivers: you always read copies.

The package:

- ``base.py``: the :class:`Cache` interface, the :class:`Lock` and the errors;
- ``memory.py``: :class:`MemoryCache`;
- ``database.py``: :class:`DatabaseCache`;
- ``commands.py``: ``cache:table``, ``cache:clear``, ``cache:prune``.
"""

from __future__ import annotations

from ...application import Application
from ...config import Config
from ...exceptions import ConfigError
from ...provider import ServiceProvider
from ..security.keys import signing_keys
from .base import Cache, CacheError, CacheValueError, Lock, LockTimeout
from .commands import CACHE_COMMANDS, CacheClearCommand, CachePruneCommand, CacheTableCommand
from .database import DatabaseCache
from .memory import MemoryCache


class CacheProvider(ServiceProvider):
    """Registers the :class:`Cache` chosen by ``CACHE_DRIVER`` (singleton) and the ``cache:*`` commands."""

    def register(self) -> None:
        self.app.singleton(Cache, cache_from_config)

    def boot(self) -> None:
        # Build the service now: a wrong setting stops the startup, not the first request.
        self.app.resolve(Cache)
        self.app.console.add(*CACHE_COMMANDS)


def cache_from_config(config: Config, app: Application) -> Cache:
    """Builds the :class:`Cache` chosen by the ``CACHE_*`` settings."""
    driver = config.get_str("CACHE_DRIVER", "memory").lower()
    default_ttl = config.get_float("CACHE_TTL", None)
    if driver == "memory":
        return MemoryCache(default_ttl=default_ttl)
    if driver == "database":
        from ..database import Database

        if not app.container.is_registered(Database):
            from .._activation import inactive

            raise ConfigError(
                inactive(app, "database", "CACHE_DRIVER=database keeps the cache in the database")
            )
        return DatabaseCache(
            app.resolve(Database),
            signing_keys(config, "CACHE_DRIVER=database signs the values it saves"),
            table=config.get_str("CACHE_TABLE", "cache"),
            default_ttl=default_ttl,
        )
    raise ConfigError(f"Invalid CACHE_DRIVER '{driver}'. Allowed: memory, database.")


__all__ = [
    "CACHE_COMMANDS",
    "Cache",
    "CacheClearCommand",
    "CacheError",
    "CacheProvider",
    "CachePruneCommand",
    "CacheTableCommand",
    "CacheValueError",
    "DatabaseCache",
    "Lock",
    "LockTimeout",
    "MemoryCache",
    "cache_from_config",
]
