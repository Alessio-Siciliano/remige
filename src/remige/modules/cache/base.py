"""L'interfaccia :class:`Cache`, il lucchetto :class:`Lock` e la codifica dei valori.

Ogni driver implementa poche operazioni di base sul **testo** (leggere, scrivere, "aggiungi se
non c'è", incrementare, cancellare); tutto il resto (``remember``, ``many``, i lucchetti, le
versioni async) è scritto qui una volta sola, uguale per tutti i driver.

I valori si salvano sempre come JSON, con la stessa codifica dei job in coda: così la cache in
memoria e quella nel database si comportano allo stesso modo, e un valore che non si può
salvare dà errore subito, anche in sviluppo.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Iterable, Mapping
from datetime import timedelta
from types import TracebackType
from typing import Any

from ...exceptions import RemigeError
from ..queue.payload import PayloadError, UnsupportedValue, decode, encode

#: la lunghezza massima di una chiave (la colonna ``key`` della tabella).
MAX_KEY_LENGTH = 255
#: il prefisso delle chiavi dei lucchetti.
LOCK_PREFIX = "remige:lock:"
#: ogni quanti secondi un lucchetto occupato riprova.
LOCK_POLL = 0.1

#: una durata: secondi, o un ``timedelta``.
TTL = float | timedelta | None

_MISSING: Any = object()


class CacheError(RemigeError):
    """La cache non risponde (es. la tabella nel database non c'è)."""


class CacheValueError(TypeError):
    """Un valore che la cache non può salvare: una connessione, un client, un file aperto..."""


class LockTimeout(RemigeError):
    """Il lucchetto è rimasto occupato per tutto il tempo di attesa."""


class Cache(ABC):
    """La cache: valori con una scadenza, letti e scritti per chiave.

    Args:
        default_ttl: la durata quando ``ttl`` non è indicato, in secondi (``None``: per sempre).
        clock: l'ora, in secondi; sostituibile nei test per far passare il tempo.
    """

    #: la cache in memoria è letta solo da questo processo: accetta anche classi di ``__main__``.
    same_process = False

    def __init__(self, default_ttl: float | None = None, clock: Callable[[], float] = time.time) -> None:
        self.default_ttl = default_ttl
        self.clock = clock

    # -- le operazioni di base, una per driver ---------------------------------------------------
    # I valori sono già testo JSON; ``expires_at`` è l'ora di scadenza (``None``: mai).

    @abstractmethod
    def _read(self, keys: list[str], now: float) -> dict[str, str]:
        """I valori non scaduti tra ``keys``: ``{chiave: testo}`` (le chiavi mancanti non ci sono)."""

    @abstractmethod
    def _write(self, items: dict[str, str], expires_at: float | None) -> None:
        """Salva (o sostituisce) i valori."""

    @abstractmethod
    def _add(self, key: str, text: str, expires_at: float | None, now: float) -> bool:
        """Salva solo se la chiave non c'è (o è scaduta), in modo atomico; ``True`` se ha salvato."""

    @abstractmethod
    def _increment(self, key: str, by: int, expires_at: float | None, now: float) -> int:
        """Aggiunge ``by``, in modo atomico; se la chiave manca (o è scaduta) parte da 0.

        Se la chiave c'è e non contiene un intero: ``TypeError``, senza toccarla.
        """

    @abstractmethod
    def _delete(self, key: str, text: str | None = None) -> bool:
        """Cancella la chiave (con ``text``: solo se il valore è quello); ``True`` se c'era."""

    @abstractmethod
    def _clear(self) -> None:
        """Svuota tutto."""

    @abstractmethod
    def _prune(self, now: float) -> int:
        """Cancella le chiavi scadute; restituisce quante."""

    # le versioni async: di default chiamano quelle normali (la cache in memoria non aspetta niente)

    async def _read_async(self, keys: list[str], now: float) -> dict[str, str]:
        return self._read(keys, now)

    async def _write_async(self, items: dict[str, str], expires_at: float | None) -> None:
        self._write(items, expires_at)

    async def _add_async(self, key: str, text: str, expires_at: float | None, now: float) -> bool:
        return self._add(key, text, expires_at, now)

    async def _increment_async(self, key: str, by: int, expires_at: float | None, now: float) -> int:
        return self._increment(key, by, expires_at, now)

    async def _delete_async(self, key: str, text: str | None = None) -> bool:
        return self._delete(key, text)

    # -- leggere ------------------------------------------------------------------------------

    def get(self, key: str, default: Any = None) -> Any:
        """Il valore di ``key``, o ``default`` se manca o è scaduto. Non scrive mai niente."""
        return self.many([key], default)[key]

    def many(self, keys: Iterable[str], default: Any = None) -> dict[str, Any]:
        """I valori di più chiavi insieme (con il database: una query sola).

        Restituisce ``{chiave: valore}`` con tutte le chiavi chieste, nell'ordine; ``default``
        per quelle che mancano o sono scadute.
        """
        wanted = _keys(keys)
        return self._decoded(wanted, self._read(_unique(wanted), self.clock()), default)

    def has(self, key: str) -> bool:
        """``True`` se ``key`` c'è e non è scaduta."""
        return self.get(key, _MISSING) is not _MISSING

    # -- scrivere -----------------------------------------------------------------------------

    def set(self, key: str, value: Any, ttl: TTL = None) -> None:
        """Salva ``value`` per ``ttl`` secondi (o un ``timedelta``; ``None``: ``CACHE_TTL``)."""
        self.set_many({key: value}, ttl)

    def set_many(self, values: Mapping[str, Any], ttl: TTL = None) -> None:
        """Salva più valori insieme, con la stessa durata."""
        items = {_key(key): self._dumps(key, value) for key, value in values.items()}
        if items:
            self._write(items, self._expires_at(ttl))

    def add(self, key: str, value: Any, ttl: TTL = None) -> bool:
        """Salva ``value`` solo se ``key`` non c'è; ``True`` se l'ha salvato.

        È atomico: se più processi (o più pod) ci provano nello stesso istante, ci riesce uno solo.
        """
        now = self.clock()
        return self._add(_key(key), self._dumps(key, value), self._expires_at(ttl, now), now)

    def increment(self, key: str, by: int = 1, ttl: TTL = None) -> int:
        """Aggiunge ``by`` al numero in ``key`` e restituisce il risultato.

        Se ``key`` manca (o è scaduta) parte da 0 e vale ``ttl``; se c'è, la sua scadenza non
        cambia. Atomico: due processi che incrementano insieme non perdono nessun conto.

        Raises:
            TypeError: se ``key`` contiene altro che un intero (un testo, un decimale, ``True``);
                il valore resta com'è.
        """
        now = self.clock()
        return self._increment(_key(key), _integer(by), self._expires_at(ttl, now), now)

    def decrement(self, key: str, by: int = 1, ttl: TTL = None) -> int:
        """Come :meth:`increment`, all'indietro."""
        return self.increment(key, -_integer(by), ttl)

    def delete(self, key: str) -> bool:
        """Cancella ``key``; ``True`` se c'era."""
        return self._delete(_key(key))

    def clear(self) -> None:
        """Svuota tutta la cache (lucchetti compresi)."""
        self._clear()

    def prune(self) -> int:
        """Cancella le chiavi scadute e restituisce quante (``remige cache:prune``)."""
        return self._prune(self.clock())

    # -- remember ------------------------------------------------------------------------------

    def remember(self, key: str, factory: Callable[[], Any], ttl: TTL = None, *, lock: bool = False) -> Any:
        """Il valore di ``key``; se manca, lo calcola con ``factory()``, lo salva e lo restituisce.

        Con ``lock=True``, quando il valore manca lo calcola un solo processo alla volta (su
        tutti i pod) e gli altri aspettano il risultato; se il calcolo dura più di 10 secondi,
        chi aspetta smette di aspettare e calcola anche lui.
        """
        value = self.get(key, _MISSING)
        if value is not _MISSING:
            return value
        if not lock:
            return self._store(key, factory(), ttl)
        guard = self.lock(f"remember:{key}", seconds=REMEMBER_LOCK_SECONDS, wait=REMEMBER_LOCK_SECONDS)
        if not guard.acquire():
            return self._store(key, factory(), ttl)
        try:
            value = self.get(key, _MISSING)  # intanto l'ha calcolato un altro
            return self._store(key, factory(), ttl) if value is _MISSING else value
        finally:
            guard.release()

    # -- lucchetti -----------------------------------------------------------------------------

    def lock(self, name: str, seconds: float = 10, wait: float = 10) -> Lock:
        """Un lucchetto condiviso: un solo processo alla volta, su tutti i pod.

        Args:
            name: il nome del lucchetto.
            seconds: dopo quanti secondi si libera da solo, se chi lo tiene si ferma senza
                liberarlo (un pod spento a metà).
            wait: quanti secondi aspettare che si liberi, con ``with``; poi :class:`LockTimeout`.
        """
        return Lock(self, name, seconds, wait)

    def lock_async(self, name: str, seconds: float = 10, wait: float = 10) -> Lock:
        """Come :meth:`lock`, da usare con ``async with``."""
        return Lock(self, name, seconds, wait)

    # -- le versioni async ---------------------------------------------------------------------

    async def get_async(self, key: str, default: Any = None) -> Any:
        """Come :meth:`get`."""
        return (await self.many_async([key], default))[key]

    async def many_async(self, keys: Iterable[str], default: Any = None) -> dict[str, Any]:
        """Come :meth:`many`."""
        wanted = _keys(keys)
        return self._decoded(wanted, await self._read_async(_unique(wanted), self.clock()), default)

    async def has_async(self, key: str) -> bool:
        """Come :meth:`has`."""
        return await self.get_async(key, _MISSING) is not _MISSING

    async def set_async(self, key: str, value: Any, ttl: TTL = None) -> None:
        """Come :meth:`set`."""
        await self.set_many_async({key: value}, ttl)

    async def set_many_async(self, values: Mapping[str, Any], ttl: TTL = None) -> None:
        """Come :meth:`set_many`."""
        items = {_key(key): self._dumps(key, value) for key, value in values.items()}
        if items:
            await self._write_async(items, self._expires_at(ttl))

    async def add_async(self, key: str, value: Any, ttl: TTL = None) -> bool:
        """Come :meth:`add`."""
        now = self.clock()
        return await self._add_async(_key(key), self._dumps(key, value), self._expires_at(ttl, now), now)

    async def increment_async(self, key: str, by: int = 1, ttl: TTL = None) -> int:
        """Come :meth:`increment`."""
        now = self.clock()
        return await self._increment_async(_key(key), _integer(by), self._expires_at(ttl, now), now)

    async def decrement_async(self, key: str, by: int = 1, ttl: TTL = None) -> int:
        """Come :meth:`decrement`."""
        return await self.increment_async(key, -_integer(by), ttl)

    async def delete_async(self, key: str) -> bool:
        """Come :meth:`delete`."""
        return await self._delete_async(_key(key))

    async def remember_async(
        self,
        key: str,
        factory: Callable[[], Awaitable[Any]],
        ttl: TTL = None,
        *,
        lock: bool = False,
    ) -> Any:
        """Come :meth:`remember`, con una ``factory`` ``async``."""
        value = await self.get_async(key, _MISSING)
        if value is not _MISSING:
            return value
        if not lock:
            return await self._store_async(key, await factory(), ttl)
        guard = self.lock_async(f"remember:{key}", seconds=REMEMBER_LOCK_SECONDS, wait=REMEMBER_LOCK_SECONDS)
        if not await guard.acquire_async():
            return await self._store_async(key, await factory(), ttl)
        try:
            value = await self.get_async(key, _MISSING)
            return await self._store_async(key, await factory(), ttl) if value is _MISSING else value
        finally:
            await guard.release_async()

    # -- interni --------------------------------------------------------------------------------

    def _store(self, key: str, value: Any, ttl: TTL) -> Any:
        """Salva il valore calcolato da ``remember`` e restituisce la sua copia, come farà ``get``."""
        text = self._dumps(key, value)
        self._write({_key(key): text}, self._expires_at(ttl))
        return _loads(text)

    async def _store_async(self, key: str, value: Any, ttl: TTL) -> Any:
        text = self._dumps(key, value)
        await self._write_async({_key(key): text}, self._expires_at(ttl))
        return _loads(text)

    def _expires_at(self, ttl: TTL, now: float | None = None) -> float | None:
        duration = self.default_ttl if ttl is None else ttl
        if duration is None:
            return None
        seconds = duration.total_seconds() if isinstance(duration, timedelta) else float(duration)
        return (self.clock() if now is None else now) + seconds

    def _dumps(self, key: str, value: Any) -> str:
        try:
            data = encode(value, f"cache[{key!r}]", self.same_process)
        except UnsupportedValue as exc:
            raise CacheValueError(
                f"La cache non può salvare {exc.where}: un valore di tipo {exc.kind}. Salva dati "
                "(testi, numeri, date, liste, dizionari, dataclass), non connessioni, client o file."
            ) from None
        except PayloadError as exc:
            raise CacheValueError(f"La cache non può salvare il valore di {key!r}: {exc}") from None
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _decoded(keys: list[str], found: dict[str, str], default: Any) -> dict[str, Any]:
        return {key: _loads(found[key]) if key in found else default for key in keys}


#: quanto tiene il lucchetto ``remember(..., lock=True)``, e quanto aspetta chi lo trova occupato.
REMEMBER_LOCK_SECONDS = 10.0


class Lock:
    """Un lucchetto condiviso, creato da :meth:`Cache.lock`.

    È una chiave della cache (``remige:lock:<nome>``) che contiene un codice casuale di chi l'ha
    preso: prenderlo è un :meth:`Cache.add`, quindi ci riesce uno solo; liberarlo cancella la
    chiave solo se il codice è ancora il suo. Si libera da solo dopo ``seconds`` secondi.
    """

    def __init__(self, cache: Cache, name: str, seconds: float, wait: float) -> None:
        self.cache = cache
        self.name = name
        self.key = _key(f"{LOCK_PREFIX}{name}")
        self.seconds = seconds
        self.wait = wait
        #: il codice di chi lo tiene: solo lui può liberarlo.
        self.owner = uuid.uuid4().hex
        self._text = json.dumps(self.owner)
        self.acquired = False

    def acquire(self, wait: float | None = None) -> bool:
        """Prova a prenderlo, aspettando al massimo ``wait`` secondi (default: quelli del lucchetto).

        ``wait=0`` prova una volta sola. ``True`` se l'ha preso.
        """
        deadline = time.monotonic() + (self.wait if wait is None else wait)
        while True:
            now = self.cache.clock()
            if self.cache._add(self.key, self._text, now + self.seconds, now):
                self.acquired = True
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(LOCK_POLL, remaining))

    def release(self) -> bool:
        """Lo libera, se è ancora suo; ``False`` se nel frattempo era scaduto (e magari preso da altri)."""
        self.acquired = False
        return self.cache._delete(self.key, self._text)

    async def acquire_async(self, wait: float | None = None) -> bool:
        """Come :meth:`acquire`, senza bloccare il ciclo di eventi mentre aspetta."""
        deadline = time.monotonic() + (self.wait if wait is None else wait)
        while True:
            now = self.cache.clock()
            if await self.cache._add_async(self.key, self._text, now + self.seconds, now):
                self.acquired = True
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(LOCK_POLL, remaining))

    async def release_async(self) -> bool:
        """Come :meth:`release`."""
        self.acquired = False
        return await self.cache._delete_async(self.key, self._text)

    def __enter__(self) -> Lock:
        if not self.acquire():
            raise LockTimeout(self._timeout_message())
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.release()

    async def __aenter__(self) -> Lock:
        if not await self.acquire_async():
            raise LockTimeout(self._timeout_message())
        return self

    async def __aexit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        await self.release_async()

    def _timeout_message(self) -> str:
        return f"Il lucchetto '{self.name}' è rimasto occupato per {self.wait:g} s."


def _key(key: str) -> str:
    if not isinstance(key, str) or not key:
        raise ValueError(f"Una chiave della cache è un testo non vuoto, non {key!r}.")
    if len(key) > MAX_KEY_LENGTH:
        raise ValueError(f"Chiave della cache troppo lunga ({len(key)} caratteri, massimo {MAX_KEY_LENGTH}).")
    return key


def _keys(keys: Iterable[str]) -> list[str]:
    if isinstance(keys, str):
        raise TypeError("many() vuole una lista di chiavi: many(['a', 'b']), non many('a').")
    return [_key(key) for key in keys]


def _unique(keys: list[str]) -> list[str]:
    return list(dict.fromkeys(keys))


def _integer(by: int) -> int:
    if isinstance(by, bool) or not isinstance(by, int):
        raise TypeError(f"increment() aggiunge un intero, non {by!r}.")
    return by


def _loads(text: str) -> Any:
    return decode(json.loads(text))
