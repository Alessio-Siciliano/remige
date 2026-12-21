"""The behaviour of the cache, the same with CACHE_DRIVER=memory and CACHE_DRIVER=database."""

from __future__ import annotations

import enum
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from remige.modules.cache import Cache, CacheValueError, LockTimeout

from .conftest import FakeClock


@dataclass
class Product:
    name: str
    price: Decimal


class Status(enum.Enum):
    ACTIVE = "active"


# -- reading and writing ---------------------------------------------------------------------------


def test_set_get_delete_clear(cache: Cache) -> None:
    cache.set("a", 1)
    cache.set("b", {"x": [1, 2]})
    assert cache.get("a") == 1
    assert cache.get("b") == {"x": [1, 2]}
    assert cache.get("missing") is None
    assert cache.get("missing", "default") == "default"
    assert cache.has("a") and not cache.has("missing")
    assert cache.delete("a") is True
    assert cache.delete("a") is False
    cache.clear()
    assert not cache.has("b")


def test_set_replaces(cache: Cache) -> None:
    cache.set("a", 1, ttl=10)
    cache.set("a", 2)
    assert cache.get("a") == 2


def test_values_are_json_and_come_back_as_copies(cache: Cache) -> None:
    items = [1, 2]
    cache.set("list", items)
    items.append(3)  # changing the original doesn't change the cache
    copy = cache.get("list")
    assert copy == [1, 2]
    copy.append(9)
    assert cache.get("list") == [1, 2]


def test_supported_types(cache: Cache) -> None:
    values = {
        "text": "café",
        "integer": 7,
        "float": 1.5,
        "null": None,
        "boolean": True,
        "date": date(2026, 12, 12),
        "time": datetime(2026, 12, 12, 8, 30),
        "duration": timedelta(minutes=5),
        "amount": Decimal("9.99"),
        "id": UUID("12345678-1234-5678-1234-567812345678"),
        "bytes": b"\x00\x01",
        "tuple": (1, "a"),
        "enum": Status.ACTIVE,
        "dataclass": Product("pen", Decimal("1.20")),
    }
    cache.set_many(values)
    assert cache.many(values) == values


def test_stored_none_is_different_from_missing(cache: Cache) -> None:
    cache.set("empty", None)
    assert cache.has("empty")
    assert cache.get("empty", "default") is None


def test_a_value_that_cant_be_stored_fails_right_away(cache: Cache) -> None:
    with pytest.raises(CacheValueError, match=r"cache\['conn'\]: a value of type lock"):
        cache.set("conn", threading.Lock())
    assert not cache.has("conn")


def test_sets_and_non_string_keys_are_not_stored(cache: Cache) -> None:
    with pytest.raises(CacheValueError, match="type set"):
        cache.set("set", {1, 2})
    with pytest.raises(CacheValueError, match=r"the value of 'map'.*dict keys must be strings"):
        cache.set("map", {1: "one"})


def test_invalid_keys(cache: Cache) -> None:
    with pytest.raises(ValueError, match="non-empty string"):
        cache.get("")
    with pytest.raises(ValueError, match="too long"):
        cache.set("x" * 256, 1)
    cache.set("x" * 255, 1)
    assert cache.get("x" * 255) == 1
    with pytest.raises(TypeError, match="list of keys"):
        cache.many("ab")


# -- many and set_many ---------------------------------------------------------------------------


def test_many(cache: Cache) -> None:
    cache.set_many({"user:1": "Anna", "user:2": "Bruno"}, ttl=60)
    assert cache.many(["user:2", "user:9", "user:1"]) == {
        "user:2": "Bruno",
        "user:9": None,
        "user:1": "Anna",
    }
    assert list(cache.many(["user:2", "user:9", "user:1"])) == ["user:2", "user:9", "user:1"]
    assert cache.many(["user:9"], default=0) == {"user:9": 0}
    assert cache.many([]) == {}
    assert cache.many(["user:1", "user:1"]) == {"user:1": "Anna"}
    cache.set_many({})


def test_many_with_lots_of_keys(cache: Cache) -> None:
    # with the database they go in several queries (500 keys at a time)
    values = {f"k{number}": number for number in range(1234)}
    cache.set_many(values)
    assert cache.many(values) == values


# -- expiry --------------------------------------------------------------------------------------


def test_expiry(cache: Cache, clock: FakeClock) -> None:
    cache.set("short", "x", ttl=10)
    cache.set("timedelta", "y", ttl=timedelta(minutes=1))
    cache.set("forever", "z")
    clock.forward(9.9)
    assert cache.many(["short", "timedelta", "forever"]) == {"short": "x", "timedelta": "y", "forever": "z"}
    clock.forward(0.1)
    assert cache.get("short") is None and not cache.has("short")
    clock.forward(50)
    assert cache.get("timedelta") is None
    assert cache.get("forever") == "z"


def test_default_ttl(cache: Cache, clock: FakeClock) -> None:
    cache.default_ttl = 30
    cache.set("a", 1)
    cache.set("b", 1, ttl=60)
    clock.forward(30)
    assert cache.many(["a", "b"]) == {"a": None, "b": 1}


def test_prune(cache: Cache, clock: FakeClock) -> None:
    cache.set("expires", 1, ttl=10)
    cache.set("stays", 1, ttl=100)
    cache.set("forever", 1)
    assert cache.prune() == 0
    clock.forward(10)
    assert cache.prune() == 1
    assert cache.prune() == 0
    assert cache.many(["stays", "forever"]) == {"stays": 1, "forever": 1}


# -- remember ------------------------------------------------------------------------------------


def test_remember(cache: Cache, clock: FakeClock) -> None:
    calls: list[int] = []

    def compute() -> list[int]:
        calls.append(1)
        return [len(calls)]

    assert cache.remember("k", compute, ttl=10) == [1]
    assert cache.remember("k", compute, ttl=10) == [1]
    clock.forward(10)
    assert cache.remember("k", compute, ttl=10) == [2]
    assert len(calls) == 2


def test_remember_returns_the_stored_copy(cache: Cache) -> None:
    value = cache.remember("tuple", lambda: (1, 2))
    assert value == (1, 2) == cache.get("tuple")


def test_remember_with_lock(cache: Cache) -> None:
    assert cache.remember("k", lambda: "one", lock=True) == "one"
    assert cache.remember("k", lambda: "two", lock=True) == "one"
    assert not cache.has("remige:lock:remember:k")  # the lock was released


def test_remember_with_lock_checks_again_after_waiting(cache: Cache) -> None:
    # another process holds the lock and stores the value while we wait
    other = cache.lock("remember:k")
    assert other.acquire()

    def store_and_release() -> None:
        cache.set("k", "the other's")
        other.release()

    timer = threading.Timer(0.15, store_and_release)
    timer.start()
    try:
        assert cache.remember("k", lambda: "mine", lock=True) == "the other's"
    finally:
        timer.join()


def test_remember_with_lock_busy_too_long_computes_anyway(
    cache: Cache, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("remige.modules.cache.base.REMEMBER_LOCK_SECONDS", 0.05)
    assert cache.lock("remember:k").acquire()
    assert cache.remember("k", lambda: "computed", lock=True) == "computed"


# -- add and increment ---------------------------------------------------------------------------


def test_add(cache: Cache, clock: FakeClock) -> None:
    assert cache.add("email:42", "sent", ttl=60) is True
    assert cache.add("email:42", "again", ttl=60) is False
    assert cache.get("email:42") == "sent"
    clock.forward(60)  # expired: counts as missing
    assert cache.add("email:42", "renewed", ttl=60) is True
    assert cache.get("email:42") == "renewed"


def test_add_from_many_threads_stores_one(cache: Cache) -> None:
    succeeded: list[int] = []
    ready = threading.Barrier(8)

    def attempt(number: int) -> None:
        ready.wait()
        if cache.add("unique", number):
            succeeded.append(number)

    threads = [threading.Thread(target=attempt, args=(number,)) for number in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(succeeded) == 1
    assert cache.get("unique") == succeeded[0]


def test_increment_and_decrement(cache: Cache, clock: FakeClock) -> None:
    assert cache.increment("visits") == 1
    assert cache.increment("visits") == 2
    assert cache.increment("visits", 10) == 12
    assert cache.decrement("visits") == 11
    assert cache.decrement("visits", 20) == -9
    assert cache.get("visits") == -9
    assert cache.decrement("new") == -1


def test_increment_ttl_only_on_creation(cache: Cache, clock: FakeClock) -> None:
    assert cache.increment("attempts:ip", ttl=60) == 1
    clock.forward(50)
    assert cache.increment("attempts:ip", ttl=60) == 2  # doesn't move the expiry
    clock.forward(10)
    assert cache.get("attempts:ip") is None
    assert cache.increment("attempts:ip", ttl=60) == 1  # expired: starts over


def test_increment_on_a_value_stored_with_set(cache: Cache) -> None:
    cache.set("counter", 41)
    assert cache.increment("counter") == 42
    cache.set("balance", -3)
    assert cache.increment("balance") == -2
    assert cache.decrement("balance", 5) == -7


@pytest.mark.parametrize("value", ["Anna", "41", 1.5, True, None, [1]])
def test_increment_on_a_key_that_doesnt_hold_an_integer(cache: Cache, value: object) -> None:
    cache.set("name", value)
    with pytest.raises(TypeError) as error:
        cache.increment("name")
    assert str(error.value) == "increment(): the key 'name' doesn't hold an integer."
    assert cache.get("name", "missing") == value  # untouched: nothing overwritten


async def test_increment_async_on_a_key_that_doesnt_hold_an_integer(cache: Cache) -> None:
    cache.set("name", "Anna")
    with pytest.raises(TypeError, match="'name' doesn't hold an integer"):
        await cache.increment_async("name")
    assert cache.get("name") == "Anna"


def test_increment_on_an_expired_text_starts_over(cache: Cache, clock: FakeClock) -> None:
    cache.set("name", "Anna", ttl=60)
    clock.forward(61)
    assert cache.increment("name") == 1  # expired means missing: the text no longer counts


def test_increment_from_many_threads_loses_no_count(cache: Cache) -> None:
    ready = threading.Barrier(8)

    def count() -> None:
        ready.wait()
        for _ in range(25):
            cache.increment("counts")

    threads = [threading.Thread(target=count) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert cache.get("counts") == 200


def test_increment_wants_an_integer(cache: Cache) -> None:
    with pytest.raises(TypeError, match="integer"):
        cache.increment("x", 1.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="integer"):
        cache.increment("x", True)


# -- locks ---------------------------------------------------------------------------------------


def test_lock_with_with(cache: Cache) -> None:
    with cache.lock("report", seconds=30) as lock:
        assert lock.acquired
        assert cache.has("remige:lock:report")
        with pytest.raises(LockTimeout, match="The lock 'report' stayed busy for 0 s"):
            with cache.lock("report", wait=0):
                pass  # pragma: no cover
    assert not lock.acquired
    assert not cache.has("remige:lock:report")


def test_lock_acquire_and_release(cache: Cache) -> None:
    first = cache.lock("import")
    second = cache.lock("import")
    assert first.acquire(wait=0)
    assert not second.acquire(wait=0)
    assert not second.release()  # not its own: it doesn't release it
    assert cache.has("remige:lock:import")
    assert first.release()
    assert second.acquire(wait=0)
    second.release()


def test_lock_waits_until_free(cache: Cache) -> None:
    first = cache.lock("queue")
    assert first.acquire()
    timer = threading.Timer(0.15, first.release)
    timer.start()
    try:
        with cache.lock("queue", wait=5) as second:
            assert second.acquired
    finally:
        timer.join()


def test_lock_expires_by_itself(cache: Cache, clock: FakeClock) -> None:
    stopped = cache.lock("sync", seconds=10)
    assert stopped.acquire()  # a pod shuts down without releasing it
    new = cache.lock("sync", seconds=10)
    assert not new.acquire(wait=0)
    clock.forward(10)
    assert new.acquire(wait=0)
    assert not stopped.release()  # expired and taken by another: it doesn't touch it
    assert new.release()


def test_a_lock_reused_after_it_expired_never_releases_the_next_one(cache: Cache, clock: FakeClock) -> None:
    # the same Lock object, kept and used again: before, the second user got the same code, and
    # the release of the first one deleted the lock of the second
    shared = cache.lock("sync", seconds=10)
    assert shared.acquire(wait=0)
    first_code = shared.owner
    clock.forward(10)  # expired while its first user still runs
    with pytest.raises(RuntimeError, match="The lock 'sync' is already held by this Lock: release it first"):
        shared.acquire(wait=0)
    other = cache.lock("sync", seconds=10)
    assert other.acquire(wait=0)  # expired: someone else takes it
    assert not shared.release()  # not its own any more: the other's lock stays
    assert cache.has("remige:lock:sync")
    assert other.release()
    assert shared.acquire(wait=0)
    assert shared.owner != first_code  # a new code at every acquire
    assert shared.release()


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"seconds": 0}, "seconds is a number of seconds above 0, not 0"),
        ({"seconds": -5}, "seconds is a number of seconds above 0, not -5"),
        ({"seconds": float("nan")}, "seconds .* not nan"),  # it would never expire
        ({"seconds": float("inf")}, "seconds .* not inf"),
        ({"seconds": True}, "seconds .* not True"),
        ({"wait": -1}, "wait is a number of seconds, 0 or more, not -1"),
        ({"wait": float("nan")}, "wait is a number of seconds, 0 or more, not nan"),
    ],
)
def test_a_lock_needs_real_durations(cache: Cache, options: dict[str, float], message: str) -> None:
    with pytest.raises(ValueError, match=f"lock\\('report'\\): {message}"):
        cache.lock("report", **options)
    with pytest.raises(ValueError, match=f"lock\\('report'\\): {message}"):
        cache.lock_async("report", **options)


def test_the_keys_of_the_locks_are_only_read(cache: Cache) -> None:
    with cache.lock("report"):
        assert cache.has("remige:lock:report")  # reading tells whether it's taken
        writes: list[Callable[[], object]] = [
            lambda: cache.delete("remige:lock:report"),  # it would release someone else's lock
            lambda: cache.set("remige:lock:report", "mine"),
            lambda: cache.set_many({"remige:lock:report": "mine"}),
            lambda: cache.add("remige:lock:report", "mine"),
            lambda: cache.increment("remige:lock:report"),
        ]
        for write in writes:
            with pytest.raises(ValueError, match="belong to the locks: use cache.lock\\('report'\\)"):
                write()
        assert cache.has("remige:lock:report")


def test_a_counter_stays_a_64_bit_integer(cache: Cache) -> None:
    cache.set("big", 2**63 - 2)
    assert cache.increment("big") == 2**63 - 1
    with pytest.raises(OverflowError, match="'big' would go past the range of a 64-bit integer"):
        cache.increment("big")
    assert cache.get("big") == 2**63 - 1  # untouched
    cache.set("small", -(2**63) + 1)
    assert cache.decrement("small") == -(2**63)
    with pytest.raises(OverflowError, match="'small' would go past"):
        cache.decrement("small")
    with pytest.raises(ValueError, match="adds a 64-bit integer, not 9223372036854775808"):
        cache.increment("new", 2**63)
    cache.set("name", "Anna")
    with pytest.raises(TypeError, match="'name' doesn't hold an integer"):
        cache.increment("name")


async def test_a_counter_stays_a_64_bit_integer_async(cache: Cache) -> None:
    await cache.set_async("big", 2**63 - 1)
    with pytest.raises(OverflowError, match="'big' would go past"):
        await cache.increment_async("big")
    await cache.set_async("name", "Anna")
    with pytest.raises(TypeError, match="'name' doesn't hold an integer"):
        await cache.increment_async("name")


def test_lock_only_one_at_a_time_across_threads(cache: Cache) -> None:
    inside: list[int] = []
    peak: list[int] = []
    ready = threading.Barrier(5)

    def work() -> None:
        ready.wait()
        with cache.lock("section", wait=10):
            inside.append(1)
            peak.append(len(inside))
            threading.Event().wait(0.01)
            inside.pop()

    threads = [threading.Thread(target=work) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(peak) == 5 and max(peak) == 1


# -- async ---------------------------------------------------------------------------------------


async def test_async(cache: Cache, clock: FakeClock) -> None:
    await cache.set_async("a", [1], ttl=10)
    await cache.set_many_async({"b": 2, "c": 3})
    await cache.set_many_async({})
    assert await cache.get_async("a") == [1]
    assert await cache.get_async("missing", 0) == 0
    assert await cache.many_async(["a", "b", "z"]) == {"a": [1], "b": 2, "z": None}
    assert await cache.has_async("b")
    assert await cache.delete_async("b") is True
    assert not await cache.has_async("b")
    assert await cache.add_async("d", 1) is True
    assert await cache.add_async("d", 2) is False
    assert await cache.increment_async("n", 5) == 5
    assert await cache.decrement_async("n", 2) == 3
    clock.forward(10)
    assert await cache.get_async("a") is None


async def test_remember_async(cache: Cache) -> None:
    calls: list[int] = []

    async def compute() -> int:
        calls.append(1)
        return 42

    assert await cache.remember_async("k", compute) == 42
    assert await cache.remember_async("k", compute) == 42
    assert await cache.remember_async("l", compute, lock=True) == 42
    assert await cache.remember_async("l", compute, lock=True) == 42
    assert len(calls) == 2


async def test_remember_async_with_lock_checks_again(cache: Cache) -> None:
    other = cache.lock("remember:k")
    assert other.acquire()
    cache.set("k", "the other's")  # the other one stored it but still holds the lock
    assert other.release()

    async def mine() -> str:
        return "mine"  # pragma: no cover

    # the value is already there: the lock isn't even needed
    assert await cache.remember_async("k", mine, lock=True) == "the other's"


async def test_remember_async_with_busy_lock(cache: Cache, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("remige.modules.cache.base.REMEMBER_LOCK_SECONDS", 0.05)
    assert cache.lock("remember:k").acquire()

    async def compute() -> str:
        return "computed"

    assert await cache.remember_async("k", compute, lock=True) == "computed"


async def test_remember_async_with_lock_finds_the_value_after_the_lock(
    cache: Cache, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads = 0
    original = cache.get_async

    async def slow_get(key: str, default: object = None) -> object:
        nonlocal reads
        reads += 1
        if reads == 1:  # the first read doesn't find it; meanwhile another one stores it
            value = await original(key, default)
            cache.set(key, "the other's")
            return value
        return await original(key, default)

    monkeypatch.setattr(cache, "get_async", slow_get)

    async def mine() -> str:
        return "mine"  # pragma: no cover

    assert await cache.remember_async("k", mine, lock=True) == "the other's"


async def test_lock_async(cache: Cache) -> None:
    async with cache.lock_async("report") as lock:
        assert lock.acquired
        other = cache.lock_async("report", wait=0.15)
        with pytest.raises(LockTimeout):
            async with other:
                pass  # pragma: no cover
    assert not cache.has("remige:lock:report")
    assert not await lock.release_async()  # already released by `async with`
    first = cache.lock_async("x")
    assert await first.acquire_async(wait=0)
    assert not await cache.lock_async("x").acquire_async(wait=0)
    assert await first.release_async()
