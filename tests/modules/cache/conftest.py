"""Le cache dei test: la stessa batteria di test gira sulla cache in memoria e su quella nel database."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, CacheProvider, Config, DatabaseProvider
from remige.modules.cache import Cache, DatabaseCache, MemoryCache
from remige.modules.database import Database


class OrologioFinto:
    """L'ora dei test, in secondi Unix: si sposta a mano per far scadere le chiavi."""

    def __init__(self) -> None:
        self.adesso = 1_800_000_000.0

    def __call__(self) -> float:
        return self.adesso

    def avanti(self, secondi: float) -> None:
        self.adesso += secondi


@pytest.fixture
def orologio() -> OrologioFinto:
    return OrologioFinto()


@pytest.fixture
def app(tmp_path: Path) -> Application:
    """Un'applicazione con SQLite e la tabella della cache creata da cache:table + migrate."""
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'app.sqlite3'}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "CACHE_DRIVER": "database",
            "CACHE_TABLE": "cache_app",
        }
    )
    app = Application(providers=[DatabaseProvider, CacheProvider], config=config)
    assert app.console.run(["cache:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    return app


@pytest.fixture(params=["memory", "database"])
def cache(request: pytest.FixtureRequest, orologio: OrologioFinto) -> Cache:
    if request.param == "memory":
        return MemoryCache(clock=orologio)
    app: Application = request.getfixturevalue("app")
    return DatabaseCache(app.resolve(Database), "cache_app", clock=orologio)
