"""The test caches: the same test suite runs on the cache in memory and on the one in the database."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, CacheProvider, Config, DatabaseProvider
from remige.modules.cache import Cache, DatabaseCache, MemoryCache
from remige.modules.database import Database
from remige.modules.security.keys import Keys

from ...helpers import TEST_APP_KEY


class FakeClock:
    """The time of the tests, in Unix seconds: moved by hand to make keys expire."""

    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now

    def forward(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def app(tmp_path: Path) -> Application:
    """An application with SQLite and the cache table created by cache:table + migrate."""
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'app.sqlite3'}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "APP_KEY": TEST_APP_KEY,
            "CACHE_DRIVER": "database",
            "CACHE_TABLE": "cache_app",
        }
    )
    app = Application(providers=[DatabaseProvider, CacheProvider], config=config)
    assert app.console.run(["cache:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    return app


@pytest.fixture(params=["memory", "database"])
def cache(request: pytest.FixtureRequest, clock: FakeClock) -> Cache:
    if request.param == "memory":
        return MemoryCache(clock=clock)
    app: Application = request.getfixturevalue("app")
    return DatabaseCache(app.resolve(Database), Keys(TEST_APP_KEY), "cache_app", clock=clock)
