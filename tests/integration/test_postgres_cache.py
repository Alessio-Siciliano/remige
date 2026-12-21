"""The cache in the database on a real PostgreSQL: several pods reading and writing together."""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from remige import Application, CacheProvider, Config, DatabaseProvider
from remige.modules.cache import Cache, DatabaseCache
from remige.modules.database import Connection, Database
from remige.modules.security.keys import Keys

from ..helpers import TEST_APP_KEY


@pytest.fixture
def app(postgres_url: str, tmp_path: Path) -> Iterator[Application]:
    suffix = uuid.uuid4().hex[:8]
    config = Config(
        {
            "DATABASE_URL": postgres_url,
            "APP_KEY": TEST_APP_KEY,
            "CACHE_DRIVER": "database",
            "CACHE_TABLE": f"cache_{suffix}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "MIGRATIONS_TABLE": f"migrations_{suffix}",
        }
    )
    app = Application(providers=[DatabaseProvider, CacheProvider], config=config)
    assert app.console.run(["cache:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    yield app
    assert app.console.run(["migrate:reset", "--force"]) == 0
    with app.scope():
        db = app.resolve(Connection)
        db.execute(f'DROP TABLE IF EXISTS "migrations_{suffix}"')
        db.commit()


def pod(app: Application) -> DatabaseCache:
    """Another cache on the same table: like another pod."""
    cache = app.resolve(Cache)
    assert isinstance(cache, DatabaseCache)
    return DatabaseCache(app.resolve(Database), Keys(TEST_APP_KEY), cache.table)


def together(count: int, work: Callable[[int], object]) -> None:
    ready = threading.Barrier(count)

    def start(number: int) -> None:
        ready.wait()
        work(number)

    threads = [threading.Thread(target=start, args=(number,)) for number in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def test_values_expiry_and_many(app: Application) -> None:
    cache = pod(app)
    cache.set_many({f"k{n}": {"n": n} for n in range(1200)}, ttl=60)
    assert pod(app).many([f"k{n}" for n in range(1200)]) == {f"k{n}": {"n": n} for n in range(1200)}
    cache.set("expired", 1, ttl=-1)
    assert pod(app).get("expired") is None
    assert cache.prune() == 1


def test_ten_pods_add_stores_one(app: Application) -> None:
    succeeded: list[int] = []

    def attempt(number: int) -> None:
        if pod(app).add("email:42", number, ttl=60):
            succeeded.append(number)

    together(10, attempt)
    assert len(succeeded) == 1
    assert pod(app).get("email:42") == succeeded[0]


def test_add_on_an_expired_key(app: Application) -> None:
    cache = pod(app)
    cache.set("old", "a", ttl=-1)
    assert cache.add("old", "b", ttl=60)
    assert not cache.add("old", "c", ttl=60)
    assert cache.get("old") == "b"


def test_ten_pods_increment_lose_no_count(app: Application) -> None:
    def count(number: int) -> None:
        cache = pod(app)
        for _ in range(20):
            cache.increment("visits", ttl=60)

    together(10, count)
    assert pod(app).get("visits") == 200
    assert pod(app).decrement("visits", 50) == 150


@pytest.mark.parametrize("value", ["Anna", "41", 1.5, True, None, [1]])
def test_increment_on_a_key_that_doesnt_hold_an_integer(app: Application, value: object) -> None:
    """The same TypeError as the cache in memory and SQLite, and the value stays (#51)."""
    cache = pod(app)
    cache.set("name", value)
    with pytest.raises(TypeError) as error:
        cache.increment("name")
    assert str(error.value) == "increment(): the key 'name' doesn't hold an integer."
    assert cache.get("name", "missing") == value


def test_a_counter_stays_a_64_bit_integer(app: Application) -> None:
    """The same OverflowError as the cache in memory and SQLite, not "bigint out of range"."""
    cache = pod(app)
    cache.set("big", 2**63 - 1)
    with pytest.raises(OverflowError, match="'big' would go past the range of a 64-bit integer"):
        cache.increment("big")
    cache.set("small", -(2**63))
    with pytest.raises(OverflowError, match="'small' would go past"):
        cache.decrement("small")
    assert (cache.get("big"), cache.get("small")) == (2**63 - 1, -(2**63))
    assert cache.increment("small", 2**63 - 1) == -1


async def test_increment_async_on_a_text(app: Application) -> None:
    cache = pod(app)
    cache.set("name", "Anna")
    with pytest.raises(TypeError, match="'name' doesn't hold an integer"):
        await cache.increment_async("name")
    cache.set("balance", -3)
    assert await cache.increment_async("balance") == -2


def test_ten_pods_one_lock(app: Application) -> None:
    inside: list[int] = []
    peak: list[int] = []

    def work(number: int) -> None:
        with pod(app).lock("report", seconds=30, wait=20):
            inside.append(number)
            peak.append(len(inside))
            threading.Event().wait(0.02)
            inside.pop()

    together(10, work)
    assert len(peak) == 10 and max(peak) == 1


def test_remember_with_lock_computes_once(app: Application) -> None:
    computations: list[int] = []

    def slow() -> str:
        computations.append(1)
        threading.Event().wait(0.3)
        return "report"

    results: list[str] = []
    together(5, lambda number: results.append(pod(app).remember("report", slow, ttl=60, lock=True)))
    assert results == ["report"] * 5
    assert len(computations) == 1


async def test_async_on_postgres(app: Application) -> None:
    database = app.resolve(Database)
    cache = DatabaseCache(database, Keys(TEST_APP_KEY), pod(app).table)
    try:
        await cache.set_many_async({"a": 1, "b": [2]}, ttl=60)
        assert await cache.many_async(["a", "b", "c"]) == {"a": 1, "b": [2], "c": None}
        added = await asyncio.gather(*(cache.add_async("unique", n) for n in range(5)))
        assert added.count(True) == 1
        counts = await asyncio.gather(*(cache.increment_async("n") for _ in range(5)))
        assert sorted(counts) == [1, 2, 3, 4, 5]
        async with cache.lock_async("x"):
            assert not await cache.lock_async("x").acquire_async(wait=0)
    finally:
        await database.aclose()
