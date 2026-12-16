"""What concerns only CACHE_DRIVER=database: the table, the rows, the errors."""

from __future__ import annotations

from dataclasses import make_dataclass
from pathlib import Path

import pytest

from remige import Application
from remige.modules.cache import CacheError, CacheValueError, DatabaseCache, MemoryCache
from remige.modules.database import Connection, Database

from .conftest import FakeClock


@pytest.fixture
def cache(app: Application, clock: FakeClock) -> DatabaseCache:
    return DatabaseCache(app.resolve(Database), "cache_app", clock=clock)


def rows(app: Application) -> list[dict[str, object]]:
    with app.scope():
        return app.resolve(Connection).fetch_all('SELECT * FROM "cache_app" ORDER BY "key"')


def test_the_rows_in_the_table(app: Application, cache: DatabaseCache, clock: FakeClock) -> None:
    cache.set("user:1", {"name": "Anna"}, ttl=60)
    cache.set("forever", [1, 2])
    assert rows(app) == [
        {"key": "forever", "value": "[1,2]", "expires_at": None},
        {"key": "user:1", "value": '{"name":"Anna"}', "expires_at": 1_800_000_060_000},
    ]


def test_reading_does_not_write(app: Application, cache: DatabaseCache, clock: FakeClock) -> None:
    cache.set("a", 1, ttl=10)
    clock.forward(10)
    assert cache.get("a") is None
    assert len(rows(app)) == 1  # the expired row stays, until cache:prune deletes it
    assert cache.prune() == 1
    assert rows(app) == []


def test_two_processes_see_the_same_values(app: Application, clock: FakeClock) -> None:
    pod_a = DatabaseCache(app.resolve(Database), "cache_app", clock=clock)
    pod_b = DatabaseCache(app.resolve(Database), "cache_app", clock=clock)
    pod_a.set("rate", 1.08)
    assert pod_b.get("rate") == 1.08
    assert pod_a.add("job:7", "a") and not pod_b.add("job:7", "b")
    assert pod_b.increment("visits") == 1 and pod_a.increment("visits") == 2


def test_classes_of_main_refused(cache: DatabaseCache, monkeypatch: pytest.MonkeyPatch) -> None:
    # another pod couldn't import them: the cache in memory accepts them, the one in the database doesn't
    import __main__

    Data = make_dataclass("Data", [("x", int)])
    Data.__module__ = "__main__"
    monkeypatch.setattr(__main__, "Data", Data, raising=False)
    with pytest.raises(CacheValueError, match="__main__"):
        cache.set("data", Data(1))
    memory = MemoryCache()
    memory.set("data", Data(1))
    assert memory.get("data") == Data(1)


def test_missing_table(tmp_path: Path) -> None:
    cache = DatabaseCache(Database(f"sqlite:///{tmp_path / 'empty.sqlite3'}"))
    explanation = "table 'cache'.*remige cache:table, then remige migrate"
    with pytest.raises(CacheError) as error:
        cache.get("a")
    # only the table: increment has nothing to do with it (#51)
    assert str(error.value) == (
        "The cache in the database doesn't answer (table 'cache': no such table: cache). "
        "Does the table exist? Create it with: remige cache:table, then remige migrate."
    )
    with pytest.raises(CacheError, match=explanation):
        cache.set("a", 1)


async def test_missing_table_async(tmp_path: Path) -> None:
    cache = DatabaseCache(Database(f"sqlite:///{tmp_path / 'empty.sqlite3'}"))
    with pytest.raises(CacheError, match="remige cache:table"):
        await cache.get_async("a")


def test_connection_impossible(tmp_path: Path) -> None:
    cache = DatabaseCache(Database(f"sqlite:///{tmp_path / 'missing' / 'db.sqlite3'}"))
    with pytest.raises(CacheError, match="doesn't answer"):
        cache.get("a")


async def test_async_connection_impossible(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database = Database(f"sqlite:///{tmp_path / 'db.sqlite3'}")

    def without_async() -> None:
        raise RuntimeError("no async driver")

    monkeypatch.setattr(database, "connect_async", without_async)
    with pytest.raises(CacheError, match="no async driver"):
        await DatabaseCache(database).get_async("a")


def test_increment_in_memory_on_a_non_integer_value() -> None:
    memory = MemoryCache()
    memory.set("name", "Anna")
    with pytest.raises(TypeError, match="'name' doesn't hold an integer"):
        memory.increment("name")


@pytest.mark.parametrize(
    ("url", "placeholder", "integer"),
    [
        ("sqlite:///cache.sqlite3", "?", 'CAST(CAST("cache"."value" AS INTEGER) AS TEXT) = "cache"."value"'),
        ("postgresql://localhost/app", "%s", '"cache"."value" ~ \'^-{0,1}[0-9]+$\''),
    ],
)
def test_increment_checks_the_integer_in_the_same_statement(url: str, placeholder: str, integer: str) -> None:
    sql, params = DatabaseCache(Database(url))._increment_sql("n", 1, None, 0)
    assert f"OR {integer} RETURNING" in sql
    # a "?" in the regex would become one placeholder too many: one per parameter
    assert sql.count(placeholder) == len(params)
