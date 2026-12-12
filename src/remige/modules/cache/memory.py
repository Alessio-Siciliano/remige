"""La cache nella memoria del processo: :class:`MemoryCache` (``CACHE_DRIVER=memory``)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable

from .base import Cache


class MemoryCache(Cache):
    """La cache nella memoria del processo, sicura tra thread.

    Ogni processo ha la sua: due worker di uvicorn, o due pod, non si vedono. Va bene in
    sviluppo, nei test e con un processo solo; con più processi serve ``CACHE_DRIVER=database``.

    Args:
        default_ttl: la durata predefinita in secondi (``None``: nessuna scadenza).
        clock: l'ora, in secondi; sostituibile nei test per far passare il tempo.
    """

    same_process = True

    def __init__(self, default_ttl: float | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__(default_ttl, clock)
        self._items: dict[str, tuple[str, float | None]] = {}
        self._lock = threading.Lock()

    def _alive(self, key: str, now: float) -> str | None:
        item = self._items.get(key)
        if item is None:
            return None
        text, expires_at = item
        if expires_at is not None and now >= expires_at:
            return None
        return text

    def _read(self, keys: list[str], now: float) -> dict[str, str]:
        with self._lock:
            found = {key: self._alive(key, now) for key in keys}
        return {key: text for key, text in found.items() if text is not None}

    def _write(self, items: dict[str, str], expires_at: float | None) -> None:
        with self._lock:
            for key, text in items.items():
                self._items[key] = (text, expires_at)

    def _add(self, key: str, text: str, expires_at: float | None, now: float) -> bool:
        with self._lock:
            if self._alive(key, now) is not None:
                return False
            self._items[key] = (text, expires_at)
            return True

    def _increment(self, key: str, by: int, expires_at: float | None, now: float) -> int:
        with self._lock:
            current = self._alive(key, now)
            if current is None:
                self._items[key] = (str(by), expires_at)
                return by
            number = json.loads(current)
            if isinstance(number, bool) or not isinstance(number, int):
                raise TypeError(f"increment(): la chiave {key!r} non contiene un intero.")
            self._items[key] = (str(number + by), self._items[key][1])
            return number + by

    def _delete(self, key: str, text: str | None = None) -> bool:
        with self._lock:
            item = self._items.get(key)
            if item is None or (text is not None and item[0] != text):
                return False
            del self._items[key]
            return True

    def _clear(self) -> None:
        with self._lock:
            self._items.clear()

    def _prune(self, now: float) -> int:
        with self._lock:
            expired = [key for key, (_, at) in self._items.items() if at is not None and now >= at]
            for key in expired:
                del self._items[key]
        return len(expired)
