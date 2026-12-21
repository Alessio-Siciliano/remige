"""The :class:`Cache` interface, the :class:`Lock` and the encoding of values.

Each driver implements a few basic operations on **text** (read, write, "add if missing",
increment, delete); everything else (``remember``, ``many``, the locks, the async versions) is
written here once, the same for every driver.

Values are always stored as JSON, with the same encoding as queued jobs: so the cache in memory
and the one in the database behave the same way, and a value that can't be stored fails right
away, in development too.
"""

from __future__ import annotations

import asyncio
import json
import math
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Iterable, Mapping
from datetime import timedelta
from types import TracebackType
from typing import Any

from ...exceptions import RemigeError
from ..queue.payload import PayloadError, UnsupportedValue, decode, encode

#: the maximum length of a key (the ``key`` column of the table).
MAX_KEY_LENGTH = 255
#: the prefix of the lock keys.
LOCK_PREFIX = "remige:lock:"
#: how often, in seconds, a busy lock tries again.
LOCK_POLL = 0.1
#: the range of a counter (``increment``): a 64-bit integer, the ``BIGINT`` of the databases.
MIN_INTEGER, MAX_INTEGER = -(2**63), 2**63 - 1

#: a duration: seconds, or a ``timedelta``.
TTL = float | timedelta | None

_MISSING: Any = object()


class CacheError(RemigeError):
    """The cache doesn't answer (e.g. the table in the database is missing)."""


class CacheValueError(TypeError):
    """A value the cache can't store: a connection, a client, an open file..."""


class LockTimeout(RemigeError):
    """The lock stayed busy for the whole wait."""


class Cache(ABC):
    """The cache: values with an expiry, read and written by key.

    Args:
        default_ttl: the duration when ``ttl`` isn't given, in seconds (``None``: forever).
        clock: the time, in seconds; replaceable in tests to make time pass.
    """

    #: the cache in memory is read only by this process: it accepts classes of ``__main__`` too.
    same_process = False

    def __init__(self, default_ttl: float | None = None, clock: Callable[[], float] = time.time) -> None:
        self.default_ttl = default_ttl
        self.clock = clock

    # -- the basic operations, one per driver ---------------------------------------------------
    # Values are already JSON text; ``expires_at`` is the expiry time (``None``: never).

    @abstractmethod
    def _read(self, keys: list[str], now: float) -> dict[str, str]:
        """The values among ``keys`` that haven't expired: ``{key: text}`` (missing keys are left out)."""

    @abstractmethod
    def _write(self, items: dict[str, str], expires_at: float | None) -> None:
        """Stores (or replaces) the values."""

    @abstractmethod
    def _add(self, key: str, text: str, expires_at: float | None, now: float) -> bool:
        """Stores only if the key is missing (or expired), atomically; ``True`` if it stored."""

    @abstractmethod
    def _increment(self, key: str, by: int, expires_at: float | None, now: float) -> int:
        """Adds ``by``, atomically; if the key is missing (or expired) it starts from 0.

        If the key is there and doesn't hold an integer: ``TypeError``, without touching it.
        """

    @abstractmethod
    def _delete(self, key: str, text: str | None = None) -> bool:
        """Deletes the key (with ``text``: only if the value is that one); ``True`` if it was there."""

    @abstractmethod
    def _clear(self) -> None:
        """Empties everything."""

    @abstractmethod
    def _prune(self, now: float) -> int:
        """Deletes the expired keys; returns how many."""

    # the async versions: by default they call the normal ones (the cache in memory waits for nothing)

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

    # -- reading ------------------------------------------------------------------------------

    def get(self, key: str, default: Any = None) -> Any:
        """The value of ``key``, or ``default`` if it's missing or expired. It never writes anything."""
        return self.many([key], default)[key]

    def many(self, keys: Iterable[str], default: Any = None) -> dict[str, Any]:
        """The values of several keys together (with the database: a single query).

        Returns ``{key: value}`` with every key asked for, in order; ``default`` for the ones
        that are missing or expired.
        """
        wanted = _keys(keys)
        return self._decoded(wanted, self._read(_unique(wanted), self.clock()), default)

    def has(self, key: str) -> bool:
        """``True`` if ``key`` is there and hasn't expired."""
        return self.get(key, _MISSING) is not _MISSING

    # -- writing ------------------------------------------------------------------------------

    def set(self, key: str, value: Any, ttl: TTL = None) -> None:
        """Stores ``value`` for ``ttl`` seconds (or a ``timedelta``; ``None``: ``CACHE_TTL``)."""
        self.set_many({key: value}, ttl)

    def set_many(self, values: Mapping[str, Any], ttl: TTL = None) -> None:
        """Stores several values together, with the same duration."""
        items = {_key(key): self._dumps(key, value) for key, value in values.items()}
        if items:
            self._write(items, self._expires_at(ttl))

    def add(self, key: str, value: Any, ttl: TTL = None) -> bool:
        """Stores ``value`` only if ``key`` is missing; ``True`` if it stored it.

        It's atomic: if several processes (or pods) try at the same instant, only one succeeds.
        """
        now = self.clock()
        return self._add(_key(key), self._dumps(key, value), self._expires_at(ttl, now), now)

    def increment(self, key: str, by: int = 1, ttl: TTL = None) -> int:
        """Adds ``by`` to the number in ``key`` and returns the result.

        If ``key`` is missing (or expired) it starts from 0 and lasts ``ttl``; if it's there, its
        expiry doesn't change. Atomic: two processes incrementing together lose no count.

        Raises:
            TypeError: if ``key`` holds anything but an integer (a text, a decimal, ``True``);
                the value stays as it is.
        """
        now = self.clock()
        return self._increment(_key(key), _integer(by), self._expires_at(ttl, now), now)

    def decrement(self, key: str, by: int = 1, ttl: TTL = None) -> int:
        """Like :meth:`increment`, backwards."""
        return self.increment(key, -_integer(by), ttl)

    def delete(self, key: str) -> bool:
        """Deletes ``key``; ``True`` if it was there."""
        return self._delete(_key(key))

    def clear(self) -> None:
        """Empties the whole cache (locks included)."""
        self._clear()

    def prune(self) -> int:
        """Deletes the expired keys and returns how many (``remige cache:prune``)."""
        return self._prune(self.clock())

    # -- remember ------------------------------------------------------------------------------

    def remember(self, key: str, factory: Callable[[], Any], ttl: TTL = None, *, lock: bool = False) -> Any:
        """The value of ``key``; if it's missing, computes it with ``factory()``, stores it and returns it.

        With ``lock=True``, when the value is missing only one process at a time computes it
        (across every pod) and the others wait for the result; if the computation takes more than
        10 seconds, the ones waiting stop waiting and compute it too.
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
            value = self.get(key, _MISSING)  # someone else computed it meanwhile
            return self._store(key, factory(), ttl) if value is _MISSING else value
        finally:
            guard.release()

    # -- locks ---------------------------------------------------------------------------------

    def lock(self, name: str, seconds: float = 10, wait: float = 10) -> Lock:
        """A shared lock: one process at a time, across every pod.

        Args:
            name: the name of the lock.
            seconds: after how many seconds it releases itself, if its holder stops without
                releasing it (a pod shut down halfway).
            wait: how many seconds to wait for it to be free, with ``with``; then :class:`LockTimeout`.
        """
        return Lock(self, name, seconds, wait)

    def lock_async(self, name: str, seconds: float = 10, wait: float = 10) -> Lock:
        """Like :meth:`lock`, to use with ``async with``."""
        return Lock(self, name, seconds, wait)

    # -- the async versions --------------------------------------------------------------------

    async def get_async(self, key: str, default: Any = None) -> Any:
        """Like :meth:`get`."""
        return (await self.many_async([key], default))[key]

    async def many_async(self, keys: Iterable[str], default: Any = None) -> dict[str, Any]:
        """Like :meth:`many`."""
        wanted = _keys(keys)
        return self._decoded(wanted, await self._read_async(_unique(wanted), self.clock()), default)

    async def has_async(self, key: str) -> bool:
        """Like :meth:`has`."""
        return await self.get_async(key, _MISSING) is not _MISSING

    async def set_async(self, key: str, value: Any, ttl: TTL = None) -> None:
        """Like :meth:`set`."""
        await self.set_many_async({key: value}, ttl)

    async def set_many_async(self, values: Mapping[str, Any], ttl: TTL = None) -> None:
        """Like :meth:`set_many`."""
        items = {_key(key): self._dumps(key, value) for key, value in values.items()}
        if items:
            await self._write_async(items, self._expires_at(ttl))

    async def add_async(self, key: str, value: Any, ttl: TTL = None) -> bool:
        """Like :meth:`add`."""
        now = self.clock()
        return await self._add_async(_key(key), self._dumps(key, value), self._expires_at(ttl, now), now)

    async def increment_async(self, key: str, by: int = 1, ttl: TTL = None) -> int:
        """Like :meth:`increment`."""
        now = self.clock()
        return await self._increment_async(_key(key), _integer(by), self._expires_at(ttl, now), now)

    async def decrement_async(self, key: str, by: int = 1, ttl: TTL = None) -> int:
        """Like :meth:`decrement`."""
        return await self.increment_async(key, -_integer(by), ttl)

    async def delete_async(self, key: str) -> bool:
        """Like :meth:`delete`."""
        return await self._delete_async(_key(key))

    async def remember_async(
        self,
        key: str,
        factory: Callable[[], Awaitable[Any]],
        ttl: TTL = None,
        *,
        lock: bool = False,
    ) -> Any:
        """Like :meth:`remember`, with an ``async`` ``factory``."""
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

    # -- internals ------------------------------------------------------------------------------

    def _store(self, key: str, value: Any, ttl: TTL) -> Any:
        """Stores the value computed by ``remember`` and returns its copy, as ``get`` will."""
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
                f"The cache can't store {exc.where}: a value of type {exc.kind}. Store data "
                "(texts, numbers, dates, lists, dicts, dataclasses), not connections, clients or files."
            ) from None
        except PayloadError as exc:
            raise CacheValueError(f"The cache can't store the value of {key!r}: {exc}") from None
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _decoded(keys: list[str], found: dict[str, str], default: Any) -> dict[str, Any]:
        return {key: _loads(found[key]) if key in found else default for key in keys}


#: how long ``remember(..., lock=True)`` holds the lock, and how long whoever finds it busy waits.
REMEMBER_LOCK_SECONDS = 10.0


class Lock:
    """A shared lock, created by :meth:`Cache.lock`.

    It's a cache key (``remige:lock:<name>``) holding a random code of whoever took it: taking it
    is a :meth:`Cache.add`, so only one succeeds; releasing it deletes the key only if the code is
    still its own. It releases itself after ``seconds`` seconds.

    Every :meth:`acquire` has a new code: a ``Lock`` taken again after it expired never releases
    the lock that someone else took meanwhile.
    """

    def __init__(self, cache: Cache, name: str, seconds: float, wait: float) -> None:
        if not _finite(seconds) or seconds <= 0:
            raise ValueError(f"lock('{name}'): seconds is a number of seconds above 0, not {seconds!r}.")
        if not _finite(wait) or wait < 0:
            raise ValueError(f"lock('{name}'): wait is a number of seconds, 0 or more, not {wait!r}.")
        self.cache = cache
        self.name = name
        self.key = _length(f"{LOCK_PREFIX}{name}")
        self.seconds = seconds
        self.wait = wait
        #: the code of its holder, new at every :meth:`acquire`: only the holder can release it.
        self.owner = ""
        self.acquired = False

    def acquire(self, wait: float | None = None) -> bool:
        """Tries to take it, waiting at most ``wait`` seconds (default: the lock's own).

        ``wait=0`` tries only once. ``True`` if it took it.

        Raises:
            RuntimeError: if this ``Lock`` already holds it (release it first).
        """
        text = self._new_owner()
        deadline = time.monotonic() + (self.wait if wait is None else wait)
        while True:
            now = self.cache.clock()
            if self.cache._add(self.key, text, now + self.seconds, now):
                self.acquired = True
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(LOCK_POLL, remaining))

    def release(self) -> bool:
        """Releases it, if it's still its own; ``False`` if it expired meanwhile (maybe taken by others)."""
        if not self.acquired:
            return False
        self.acquired = False
        return self.cache._delete(self.key, json.dumps(self.owner))

    async def acquire_async(self, wait: float | None = None) -> bool:
        """Like :meth:`acquire`, without blocking the event loop while it waits."""
        text = self._new_owner()
        deadline = time.monotonic() + (self.wait if wait is None else wait)
        while True:
            now = self.cache.clock()
            if await self.cache._add_async(self.key, text, now + self.seconds, now):
                self.acquired = True
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(LOCK_POLL, remaining))

    async def release_async(self) -> bool:
        """Like :meth:`release`."""
        if not self.acquired:
            return False
        self.acquired = False
        return await self.cache._delete_async(self.key, json.dumps(self.owner))

    def _new_owner(self) -> str:
        """A new code for this attempt, as the JSON text to store."""
        if self.acquired:
            raise RuntimeError(f"The lock '{self.name}' is already held by this Lock: release it first.")
        self.owner = uuid.uuid4().hex
        return json.dumps(self.owner)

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
        return f"The lock '{self.name}' stayed busy for {self.wait:g} s."


def _key(key: str) -> str:
    """A key the cache's functions write: not one of the locks', which only :class:`Lock` writes
    (a ``delete`` would release someone else's lock). Reading them is allowed (``has``)."""
    if isinstance(key, str) and key.startswith(LOCK_PREFIX):
        raise ValueError(
            f"The keys that start with '{LOCK_PREFIX}' belong to the locks: "
            f"use cache.lock({key.removeprefix(LOCK_PREFIX)!r})."
        )
    return _length(key)


def _length(key: str) -> str:
    if not isinstance(key, str) or not key:
        raise ValueError(f"A cache key is a non-empty string, not {key!r}.")
    if len(key) > MAX_KEY_LENGTH:
        raise ValueError(f"Cache key too long ({len(key)} characters, at most {MAX_KEY_LENGTH}).")
    return key


def out_of_range(key: str) -> str:
    """The message of a counter that would leave the 64-bit range."""
    return (
        f"increment(): the key {key!r} would go past the range of a 64-bit integer "
        f"({MIN_INTEGER} to {MAX_INTEGER})."
    )


def _finite(value: object) -> bool:
    """A real number (not ``True``, NaN or infinity)."""
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _keys(keys: Iterable[str]) -> list[str]:
    if isinstance(keys, str):
        raise TypeError("many() wants a list of keys: many(['a', 'b']), not many('a').")
    return [_length(key) for key in keys]  # reading: the locks' keys too


def _unique(keys: list[str]) -> list[str]:
    return list(dict.fromkeys(keys))


def _integer(by: int) -> int:
    if isinstance(by, bool) or not isinstance(by, int):
        raise TypeError(f"increment() adds an integer, not {by!r}.")
    if not MIN_INTEGER <= by <= MAX_INTEGER:
        raise ValueError(f"increment() adds a 64-bit integer, not {by}.")
    return by


def _loads(text: str) -> Any:
    return decode(json.loads(text))
