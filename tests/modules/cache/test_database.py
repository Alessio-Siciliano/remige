"""What concerns only CACHE_DRIVER=database: the table, the rows, the errors."""

from __future__ import annotations

from dataclasses import make_dataclass
from pathlib import Path

import pytest

from remige import Application
from remige.modules.cache import CacheError, CacheValueError, DatabaseCache, MemoryCache
from remige.modules.database import Connection, Database
from remige.modules.security.keys import Keys

from ...helpers import TEST_APP_KEY
from .conftest import FakeClock


@pytest.fixture
def cache(app: Application, clock: FakeClock) -> DatabaseCache:
    return DatabaseCache(app.resolve(Database), Keys(TEST_APP_KEY), "cache_app", clock=clock)


def rows(app: Application) -> list[dict[str, object]]:
    with app.scope():
        return app.resolve(Connection).fetch_all('SELECT * FROM "cache_app" ORDER BY "key"')


def test_the_rows_in_the_table(app: Application, cache: DatabaseCache, clock: FakeClock) -> None:
    cache.set("user:1", {"name": "Anna"}, ttl=60)
    cache.set("forever", [1, 2])
    cache.set("visits", 41)
    found = rows(app)
    assert [(row["key"], row["expires_at"]) for row in found] == [
        ("forever", None),
        ("user:1", 1_800_000_060_000),
        ("visits", None),
    ]
    # signed and still readable: v1.<signature>.<JSON>; an integer as it is, for increment
    assert str(found[0]["value"]).startswith("v1.") and str(found[0]["value"]).endswith(".[1,2]")
    assert str(found[1]["value"]).endswith('.{"name":"Anna"}')
    assert found[2]["value"] == "41"


def write_row(app: Application, key: str, value: str) -> None:
    with app.scope():
        db = app.resolve(Connection)
        db.execute('INSERT INTO "cache_app" ("key", "value", "expires_at") VALUES (?, ?, NULL)', (key, value))
        db.commit()


def test_a_value_not_signed_by_the_application_counts_as_missing(
    app: Application, cache: DatabaseCache, clock: FakeClock
) -> None:
    """Written into the table by someone else, or changed: never read, nothing is imported."""
    cache.set("price", 10.5)
    with app.scope():
        db = app.resolve(Connection)
        db.execute("""UPDATE "cache_app" SET "value" = replace("value", '10.5', '0.01')""")
        db.commit()
    write_row(app, "user", '{"__remige__":"dataclass","class":"tests.no_such_module:User","fields":{}}')
    other = DatabaseCache(app.resolve(Database), Keys("another-key-another-key-another-key-12"), "cache_app")
    other.set("flag", True)
    assert cache.many(["price", "user", "flag"], "missing") == {
        "price": "missing",
        "user": "missing",
        "flag": "missing",
    }
    # the row is still there for the database: add (decided in SQL) doesn't replace it, set does
    assert not cache.add("price", 20.0)
    cache.set("price", 20.0)
    assert cache.get("price") == 20.0


async def test_a_value_not_signed_counts_as_missing_async(app: Application, cache: DatabaseCache) -> None:
    write_row(app, "user", '"admin"')
    assert await cache.get_async("user") is None


def test_integers_are_saved_as_they_are(app: Application, cache: DatabaseCache) -> None:
    """increment adds in SQL: integers stay unsigned (a number can't build or import anything)."""
    write_row(app, "visits", "41")
    assert cache.get("visits") == 41
    assert cache.increment("visits") == 42
    cache.set("visits", 7)
    assert cache.increment("visits", 3) == 10
    cache.set("total", 7.5)  # not an integer: signed, and increment refuses it as before
    with pytest.raises(TypeError, match="doesn't hold an integer"):
        cache.increment("total")


def test_the_previous_keys_still_open_the_values(app: Application, clock: FakeClock) -> None:
    old = DatabaseCache(app.resolve(Database), Keys(TEST_APP_KEY), "cache_app", clock=clock)
    old.set("user:1", {"name": "Anna"})
    rotated_keys = Keys("the-new-key-the-new-key-the-new-key-123", (TEST_APP_KEY,))
    rotated = DatabaseCache(app.resolve(Database), rotated_keys, "cache_app", clock=clock)
    assert rotated.get("user:1") == {"name": "Anna"}


def test_a_lock_is_released_by_its_holder(cache: DatabaseCache) -> None:
    lock = cache.lock("report", 10)
    assert lock.acquire(wait=0)
    assert not cache.lock("report", 10).acquire(wait=0)
    assert lock.release()  # the code it compares is signed the same way
    assert cache.lock("report", 10).acquire(wait=0)


def test_reading_does_not_write(app: Application, cache: DatabaseCache, clock: FakeClock) -> None:
    cache.set("a", 1, ttl=10)
    clock.forward(10)
    assert cache.get("a") is None
    assert len(rows(app)) == 1  # the expired row stays, until cache:prune deletes it
    assert cache.prune() == 1
    assert rows(app) == []


def test_two_processes_see_the_same_values(app: Application, clock: FakeClock) -> None:
    pod_a = DatabaseCache(app.resolve(Database), Keys(TEST_APP_KEY), "cache_app", clock=clock)
    pod_b = DatabaseCache(app.resolve(Database), Keys(TEST_APP_KEY), "cache_app", clock=clock)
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
    cache = DatabaseCache(Database(f"sqlite:///{tmp_path / 'empty.sqlite3'}"), Keys(TEST_APP_KEY))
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
    cache = DatabaseCache(Database(f"sqlite:///{tmp_path / 'empty.sqlite3'}"), Keys(TEST_APP_KEY))
    with pytest.raises(CacheError, match="remige cache:table"):
        await cache.get_async("a")


def test_connection_impossible(tmp_path: Path) -> None:
    cache = DatabaseCache(Database(f"sqlite:///{tmp_path / 'missing' / 'db.sqlite3'}"), Keys(TEST_APP_KEY))
    with pytest.raises(CacheError, match="doesn't answer"):
        cache.get("a")


async def test_async_connection_impossible(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database = Database(f"sqlite:///{tmp_path / 'db.sqlite3'}")

    def without_async() -> None:
        raise RuntimeError("no async driver")

    monkeypatch.setattr(database, "connect_async", without_async)
    with pytest.raises(CacheError, match="no async driver"):
        await DatabaseCache(database, Keys(TEST_APP_KEY)).get_async("a")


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
    sql, params = DatabaseCache(Database(url), Keys(TEST_APP_KEY))._increment_sql("n", 1, None, 0)
    # the integer first, then the range: the sum never leaves 64 bits
    range_check = f'CASE WHEN {integer} THEN CAST("cache"."value" AS BIGINT) <= {placeholder} ELSE 1 = 0 END'
    assert f"OR {range_check} RETURNING" in sql
    assert params[-1] == 2**63 - 2  # the largest value that can still take +1
    # a "?" in the regex would become one placeholder too many: one per parameter
    assert sql.count(placeholder) == len(params)
