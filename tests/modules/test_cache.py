"""Test della cache in memoria e del suo provider."""

from __future__ import annotations

import pytest

from remige import Application, CacheProvider, Config, ConfigError
from remige.modules.cache import Cache, MemoryCache, cache_from_config


class OrologioFinto:
    def __init__(self) -> None:
        self.adesso = 1000.0

    def __call__(self) -> float:
        return self.adesso


@pytest.fixture
def orologio() -> OrologioFinto:
    return OrologioFinto()


@pytest.fixture
def cache(orologio: OrologioFinto) -> MemoryCache:
    return MemoryCache(clock=orologio)


def test_set_get_delete_clear(cache: MemoryCache) -> None:
    cache.set("a", 1)
    assert cache.get("a") == 1
    assert cache.has("a")
    assert cache.delete("a")
    assert cache.get("a", "default") == "default"
    cache.set("b", None)  # anche None è un valore valido
    assert cache.has("b")
    cache.clear()
    assert not cache.has("b")


def test_scadenza(cache: MemoryCache, orologio: OrologioFinto) -> None:
    cache.set("a", 1, ttl=10)
    orologio.adesso += 9.9
    assert cache.get("a") == 1
    orologio.adesso += 0.1
    assert cache.get("a") is None


def test_remember_calcola_una_volta_sola(cache: MemoryCache) -> None:
    chiamate: list[int] = []

    def costoso() -> int:
        chiamate.append(1)
        return 42

    assert cache.remember("x", costoso, ttl=60) == 42
    assert cache.remember("x", costoso, ttl=60) == 42
    assert len(chiamate) == 1


def test_provider_e_ttl_predefinito() -> None:
    app = Application(providers=[CacheProvider], config=Config({"CACHE_TTL": "30"}))
    cache = app.resolve(Cache)
    assert isinstance(cache, MemoryCache)
    assert cache.default_ttl == 30.0
    assert app.resolve(Cache) is cache  # singleton
    with pytest.raises(ConfigError):
        cache_from_config(Config({"CACHE_DRIVER": "redis"}))


@pytest.mark.parametrize(
    "impostazioni",
    [{"CACHE_DRIVER": "redis"}, {"CACHE_TTL": "presto"}],
    ids=["driver-sconosciuto", "ttl-non-numerico"],
)
def test_errori_di_configurazione_fermano_l_avvio(impostazioni: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        Application(providers=[CacheProvider], config=Config(impostazioni))
