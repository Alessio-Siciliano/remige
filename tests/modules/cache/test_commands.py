"""The cache:table, cache:clear and cache:prune commands, and the provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, CacheProvider, Config, ConfigError, DatabaseProvider
from remige.modules.cache import Cache, DatabaseCache, MemoryCache, _cache_from_config

from ...helpers import TEST_APP_KEY


def test_cache_table_uses_cache_table(app: Application, tmp_path: Path) -> None:
    (migration,) = (tmp_path / "migrations").glob("*_create_cache_table.py")
    text = migration.read_text(encoding="utf-8")
    assert 'self.schema.create("cache_app")' in text
    assert 'table.string("key").primary()' in text


def test_cache_table_with_a_project_stub(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "cache.table.stub").write_text("# table {{ table }}\n", encoding="utf-8")
    config = Config({"STUBS_PATH": str(stubs), "CACHE_TABLE": "my_cache"})
    app = Application(providers=[CacheProvider], config=config)
    assert app.console.run(["cache:table", "--path", str(tmp_path / "m")]) == 0
    (migration,) = (tmp_path / "m").glob("*.py")
    assert migration.read_text(encoding="utf-8") == "# table my_cache\n"
    out = capsys.readouterr().out
    assert f"Created: {migration}" in out
    assert "Next: remige migrate" in out


def test_cache_clear(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    cache = app.resolve(Cache)
    cache.set("a", 1)
    assert app.console.run(["cache:clear"]) == 0
    assert "Cache emptied." in capsys.readouterr().out
    assert not cache.has("a")


def test_cache_clear_in_production_asks_for_confirmation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config(
        {
            "APP_ENV": "production",
            "DATABASE_URL": f"sqlite:///{tmp_path / 'app.sqlite3'}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "APP_KEY": TEST_APP_KEY,
            "CACHE_DRIVER": "database",
        }
    )
    app = Application(providers=[DatabaseProvider, CacheProvider], config=config)
    assert app.console.run(["cache:table"]) == 0
    assert app.console.run(["migrate", "--force"]) == 0
    cache = app.resolve(Cache)
    cache.set("a", 1)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert app.console.run(["cache:clear"]) == 1
    assert "Nothing deleted." in capsys.readouterr().out
    assert cache.has("a")
    assert app.console.run(["cache:clear", "--force"]) == 0
    assert not cache.has("a")


def test_cache_prune(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    cache = app.resolve(Cache)
    cache.set("expired", 1, ttl=-1)
    cache.set("valid", 1, ttl=60)
    assert app.console.run(["cache:prune"]) == 0
    assert "Deleted 1 expired key." in capsys.readouterr().out
    assert cache.has("valid")


@pytest.mark.parametrize("command", ["cache:clear", "cache:prune"])
def test_commands_without_the_table(tmp_path: Path, command: str, capsys: pytest.CaptureFixture[str]) -> None:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
            "APP_KEY": TEST_APP_KEY,
            "CACHE_DRIVER": "database",
        }
    )
    app = Application(providers=[DatabaseProvider, CacheProvider], config=config)
    assert app.console.run([command, "--force"] if command == "cache:clear" else [command]) == 1
    out = capsys.readouterr().out
    assert out.startswith("Error: The cache in the database doesn't answer")
    assert "remige cache:table" in out


@pytest.mark.parametrize("command", ["cache:clear", "cache:prune"])
def test_commands_with_the_cache_in_memory(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    app = Application(providers=[CacheProvider], config=Config({}))
    assert app.console.run([command]) == 0
    assert "CACHE_DRIVER=memory: the cache lives in the memory" in capsys.readouterr().out


def test_provider_memory_and_default_ttl() -> None:
    app = Application(providers=[CacheProvider], config=Config({"CACHE_TTL": "30"}))
    cache = app.resolve(Cache)
    assert isinstance(cache, MemoryCache)
    assert cache.default_ttl == 30.0
    assert app.resolve(Cache) is cache  # singleton


def test_provider_database(app: Application) -> None:
    cache = app.resolve(Cache)
    assert isinstance(cache, DatabaseCache)
    assert cache.table == "cache_app"
    assert cache.default_ttl is None


def test_wrong_settings() -> None:
    app = Application(providers=[], config=Config({}))
    with pytest.raises(ConfigError, match="Invalid CACHE_DRIVER 'redis'. Allowed: memory, database."):
        _cache_from_config(Config({"CACHE_DRIVER": "redis"}), app)
    with pytest.raises(
        ConfigError,
        match="CACHE_DRIVER=database keeps the cache in the database, but the database module is not active",
    ):
        _cache_from_config(Config({"APP_KEY": TEST_APP_KEY, "CACHE_DRIVER": "database"}), app)
    with pytest.raises(ConfigError):
        Application(providers=[CacheProvider], config=Config({"CACHE_TTL": "soon"}))
