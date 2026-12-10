"""Cache: tenere da parte risultati costosi, con scadenza.

Attivala con :class:`CacheProvider` e chiedi una :class:`Cache` nel costruttore::

    class Cambi:
        def __init__(self, cache: Cache, client: ClientValute) -> None:
            self.cache = cache
            self.client = client

        def euro_dollaro(self) -> float:
            # calcolato al massimo una volta ogni 10 minuti
            return self.cache.remember("cambio:eur-usd", self.client.scarica_cambio, ttl=600)

    =================  =====================================================
    ``CACHE_DRIVER``     Implementazione
    =================  =====================================================
    ``memory``           :class:`MemoryCache`: in memoria nel processo (default)
    =================  =====================================================

Impostazioni: ``CACHE_TTL``, la durata predefinita in secondi (vuota: nessuna scadenza).

La cache in memoria vive nel singolo processo: con più processi (es. più worker
di un server web) ognuno ha la propria. Una cache condivisa, come Redis, si
aggiunge implementando l'interfaccia :class:`Cache`.
"""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

from ..config import Config
from ..exceptions import ConfigError
from ..provider import ServiceProvider

_MISSING = object()


class Cache(ABC):
    """Interfaccia della cache. ``ttl`` è la durata in secondi; ``None`` usa quella predefinita."""

    @abstractmethod
    def get(self, key: str, default: Any = None) -> Any:
        """Il valore di ``key``, o ``default`` se manca o è scaduto."""

    @abstractmethod
    def set(self, key: str, value: Any, ttl: float | None = None) -> None:
        """Salva ``value`` per ``ttl`` secondi."""

    @abstractmethod
    def delete(self, key: str) -> bool:
        """Elimina ``key``; ``True`` se c'era."""

    @abstractmethod
    def clear(self) -> None:
        """Svuota la cache."""

    def has(self, key: str) -> bool:
        """``True`` se ``key`` è presente e non scaduta."""
        return self.get(key, _MISSING) is not _MISSING

    def remember(self, key: str, factory: Callable[[], Any], ttl: float | None = None) -> Any:
        """Il valore di ``key``; se manca, lo calcola con ``factory()``, lo salva e lo restituisce."""
        value = self.get(key, _MISSING)
        if value is _MISSING:
            value = factory()
            self.set(key, value, ttl)
        return value


class MemoryCache(Cache):
    """Cache in memoria nel processo, sicura tra thread.

    Args:
        default_ttl: durata predefinita in secondi (``None``: nessuna scadenza).
        clock: la funzione che dà l'ora corrente, sostituibile nei test.
    """

    def __init__(self, default_ttl: float | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.default_ttl = default_ttl
        self._clock = clock
        self._items: dict[str, tuple[Any, float | None]] = {}
        self._lock = threading.Lock()

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return default
            value, expires_at = item
            if expires_at is not None and self._clock() >= expires_at:
                del self._items[key]
                return default
            return value

    def set(self, key: str, value: Any, ttl: float | None = None) -> None:
        duration = self.default_ttl if ttl is None else ttl
        expires_at = None if duration is None else self._clock() + duration
        with self._lock:
            self._items[key] = (value, expires_at)

    def delete(self, key: str) -> bool:
        with self._lock:
            return self._items.pop(key, None) is not None

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


class CacheProvider(ServiceProvider):
    """Registra la :class:`Cache` scelta da ``CACHE_DRIVER`` (singleton)."""

    def register(self) -> None:
        self.app.singleton(Cache, cache_from_config)

    def boot(self) -> None:
        # Crea subito il servizio: un'impostazione sbagliata ferma l'avvio, non la prima richiesta.
        self.app.resolve(Cache)


def cache_from_config(config: Config) -> Cache:
    """Crea la :class:`Cache` indicata dalle impostazioni ``CACHE_*``."""
    driver = config.get_str("CACHE_DRIVER", "memory").lower()
    if driver == "memory":
        return MemoryCache(default_ttl=config.get_float("CACHE_TTL", None))
    raise ConfigError(f"CACHE_DRIVER '{driver}' non valido. Ammessi: memory.")
