"""Cache: tenere da parte risultati costosi, con una scadenza.

Attivala con :class:`CacheProvider` e chiedi una :class:`Cache` nel costruttore::

    class Cambi:
        def __init__(self, cache: Cache, client: ClientValute) -> None:
            self.cache = cache
            self.client = client

        def euro_dollaro(self) -> float:
            # scaricato al massimo una volta ogni 10 minuti
            return self.cache.remember("cambio:eur-usd", self.client.scarica_cambio, ttl=600)

Impostazioni (variabili d'ambiente o ``.env``):

    ``CACHE_DRIVER``  ``memory`` (default: nella memoria del processo) o ``database`` (in una
                      tabella, condivisa da tutti i processi e i pod)
    ``CACHE_TTL``     la durata predefinita in secondi (vuota: nessuna scadenza)
    ``CACHE_TABLE``   la tabella di ``CACHE_DRIVER=database`` (default ``cache``)

I valori si salvano come JSON, con entrambi i driver: si leggono sempre copie.

Il pacchetto:

- ``base.py``: l'interfaccia :class:`Cache`, il lucchetto :class:`Lock` e gli errori;
- ``memory.py``: :class:`MemoryCache`;
- ``database.py``: :class:`DatabaseCache`;
- ``commands.py``: ``cache:table``, ``cache:clear``, ``cache:prune``.
"""

from __future__ import annotations

from ...application import Application
from ...config import Config
from ...exceptions import ConfigError
from ...provider import ServiceProvider
from .base import Cache, CacheError, CacheValueError, Lock, LockTimeout
from .commands import CACHE_COMMANDS, CacheClearCommand, CachePruneCommand, CacheTableCommand
from .database import DatabaseCache
from .memory import MemoryCache


class CacheProvider(ServiceProvider):
    """Registra la :class:`Cache` scelta da ``CACHE_DRIVER`` (singleton) e i comandi ``cache:*``."""

    def register(self) -> None:
        self.app.singleton(Cache, cache_from_config)

    def boot(self) -> None:
        # Crea subito il servizio: un'impostazione sbagliata ferma l'avvio, non la prima richiesta.
        self.app.resolve(Cache)
        self.app.console.add(*CACHE_COMMANDS)


def cache_from_config(config: Config, app: Application) -> Cache:
    """Crea la :class:`Cache` indicata dalle impostazioni ``CACHE_*``."""
    driver = config.get_str("CACHE_DRIVER", "memory").lower()
    default_ttl = config.get_float("CACHE_TTL", None)
    if driver == "memory":
        return MemoryCache(default_ttl=default_ttl)
    if driver == "database":
        from ..database import Database

        if not app.container.is_registered(Database):
            from .._activation import inactive

            raise ConfigError(inactive(app, "database", "CACHE_DRIVER=database salva la cache nel database"))
        return DatabaseCache(
            app.resolve(Database), table=config.get_str("CACHE_TABLE", "cache"), default_ttl=default_ttl
        )
    raise ConfigError(f"CACHE_DRIVER '{driver}' non valido. Ammessi: memory, database.")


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
