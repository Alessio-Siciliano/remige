"""I comandi cache:table, cache:clear e cache:prune, e il provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import Application, CacheProvider, Config, ConfigError, DatabaseProvider
from remige.modules.cache import Cache, DatabaseCache, MemoryCache, cache_from_config


def test_cache_table_usa_cache_table(app: Application, tmp_path: Path) -> None:
    (migrazione,) = (tmp_path / "migrations").glob("*_create_cache_table.py")
    testo = migrazione.read_text(encoding="utf-8")
    assert 'self.schema.create("cache_app")' in testo
    assert 'table.string("key").primary()' in testo


def test_cache_table_con_uno_stub_del_progetto(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "cache.table.stub").write_text("# tabella {{ table }}\n", encoding="utf-8")
    config = Config({"STUBS_PATH": str(stubs), "CACHE_TABLE": "mia_cache"})
    app = Application(providers=[CacheProvider], config=config)
    assert app.console.run(["cache:table", "--path", str(tmp_path / "m")]) == 0
    (migrazione,) = (tmp_path / "m").glob("*.py")
    assert migrazione.read_text(encoding="utf-8") == "# tabella mia_cache\n"
    assert "Ora: remige migrate" in capsys.readouterr().out


def test_cache_clear(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    cache = app.resolve(Cache)
    cache.set("a", 1)
    assert app.console.run(["cache:clear"]) == 0
    assert "Cache svuotata." in capsys.readouterr().out
    assert not cache.has("a")


def test_cache_clear_in_produzione_chiede_conferma(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config(
        {
            "APP_ENV": "production",
            "DATABASE_URL": f"sqlite:///{tmp_path / 'app.sqlite3'}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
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
    assert "Non ho cancellato niente." in capsys.readouterr().out
    assert cache.has("a")
    assert app.console.run(["cache:clear", "--force"]) == 0
    assert not cache.has("a")


def test_cache_prune(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    cache = app.resolve(Cache)
    cache.set("scaduta", 1, ttl=-1)
    cache.set("valida", 1, ttl=60)
    assert app.console.run(["cache:prune"]) == 0
    assert "Chiavi scadute cancellate: 1." in capsys.readouterr().out
    assert cache.has("valida")


@pytest.mark.parametrize("comando", ["cache:clear", "cache:prune"])
def test_comandi_senza_tabella(tmp_path: Path, comando: str, capsys: pytest.CaptureFixture[str]) -> None:
    config = Config({"DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}", "CACHE_DRIVER": "database"})
    app = Application(providers=[DatabaseProvider, CacheProvider], config=config)
    assert app.console.run([comando, "--force"] if comando == "cache:clear" else [comando]) == 1
    assert "remige cache:table" in capsys.readouterr().out


@pytest.mark.parametrize("comando", ["cache:clear", "cache:prune"])
def test_comandi_con_la_cache_in_memoria(comando: str, capsys: pytest.CaptureFixture[str]) -> None:
    app = Application(providers=[CacheProvider], config=Config({}))
    assert app.console.run([comando]) == 0
    assert "CACHE_DRIVER=memory" in capsys.readouterr().out


def test_provider_memory_e_ttl_predefinito() -> None:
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


def test_impostazioni_sbagliate() -> None:
    app = Application(providers=[], config=Config({}))
    with pytest.raises(ConfigError, match="CACHE_DRIVER 'redis' non valido. Ammessi: memory, database."):
        cache_from_config(Config({"CACHE_DRIVER": "redis"}), app)
    with pytest.raises(
        ConfigError,
        match="CACHE_DRIVER=database salva la cache nel database, but the database module is not active",
    ):
        cache_from_config(Config({"CACHE_DRIVER": "database"}), app)
    with pytest.raises(ConfigError):
        Application(providers=[CacheProvider], config=Config({"CACHE_TTL": "presto"}))
