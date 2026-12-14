"""Quello che riguarda solo CACHE_DRIVER=database: la tabella, le righe, gli errori."""

from __future__ import annotations

from dataclasses import make_dataclass
from pathlib import Path

import pytest

from remige import Application
from remige.modules.cache import CacheError, CacheValueError, DatabaseCache, MemoryCache
from remige.modules.database import Connection, Database

from .conftest import OrologioFinto


@pytest.fixture
def cache(app: Application, orologio: OrologioFinto) -> DatabaseCache:
    return DatabaseCache(app.resolve(Database), "cache_app", clock=orologio)


def righe(app: Application) -> list[dict[str, object]]:
    with app.scope():
        return app.resolve(Connection).fetch_all('SELECT * FROM "cache_app" ORDER BY "key"')


def test_le_righe_nella_tabella(app: Application, cache: DatabaseCache, orologio: OrologioFinto) -> None:
    cache.set("utente:1", {"nome": "Anna"}, ttl=60)
    cache.set("sempre", [1, 2])
    assert righe(app) == [
        {"key": "sempre", "value": "[1,2]", "expires_at": None},
        {"key": "utente:1", "value": '{"nome":"Anna"}', "expires_at": 1_800_000_060_000},
    ]


def test_leggere_non_scrive(app: Application, cache: DatabaseCache, orologio: OrologioFinto) -> None:
    cache.set("a", 1, ttl=10)
    orologio.avanti(10)
    assert cache.get("a") is None
    assert len(righe(app)) == 1  # la riga scaduta resta, finché cache:prune non la cancella
    assert cache.prune() == 1
    assert righe(app) == []


def test_due_processi_vedono_gli_stessi_valori(app: Application, orologio: OrologioFinto) -> None:
    pod_a = DatabaseCache(app.resolve(Database), "cache_app", clock=orologio)
    pod_b = DatabaseCache(app.resolve(Database), "cache_app", clock=orologio)
    pod_a.set("cambio", 1.08)
    assert pod_b.get("cambio") == 1.08
    assert pod_a.add("job:7", "a") and not pod_b.add("job:7", "b")
    assert pod_b.increment("visite") == 1 and pod_a.increment("visite") == 2


def test_classi_di_main_rifiutate(cache: DatabaseCache, monkeypatch: pytest.MonkeyPatch) -> None:
    # un altro pod non potrebbe importarle: la cache in memoria le accetta, quella nel database no
    import __main__

    Dato = make_dataclass("Dato", [("x", int)])
    Dato.__module__ = "__main__"
    monkeypatch.setattr(__main__, "Dato", Dato, raising=False)
    with pytest.raises(CacheValueError, match="__main__"):
        cache.set("dato", Dato(1))
    memoria = MemoryCache()
    memoria.set("dato", Dato(1))
    assert memoria.get("dato") == Dato(1)


def test_tabella_mancante(tmp_path: Path) -> None:
    cache = DatabaseCache(Database(f"sqlite:///{tmp_path / 'vuoto.sqlite3'}"))
    spiegazione = "tabella 'cache'.*remige cache:table, poi remige migrate"
    with pytest.raises(CacheError) as errore:
        cache.get("a")
    # solo la tabella: increment non c'entra (#51)
    assert str(errore.value) == (
        "La cache nel database non risponde (tabella 'cache': no such table: cache). "
        "La tabella esiste? Si crea con: remige cache:table, poi remige migrate."
    )
    with pytest.raises(CacheError, match=spiegazione):
        cache.set("a", 1)


async def test_tabella_mancante_async(tmp_path: Path) -> None:
    cache = DatabaseCache(Database(f"sqlite:///{tmp_path / 'vuoto.sqlite3'}"))
    with pytest.raises(CacheError, match="remige cache:table"):
        await cache.get_async("a")


def test_connessione_impossibile(tmp_path: Path) -> None:
    cache = DatabaseCache(Database(f"sqlite:///{tmp_path / 'non' / 'esiste.sqlite3'}"))
    with pytest.raises(CacheError, match="non risponde"):
        cache.get("a")


async def test_connessione_async_impossibile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database = Database(f"sqlite:///{tmp_path / 'db.sqlite3'}")

    def senza_async() -> None:
        raise RuntimeError("niente driver asincrono")

    monkeypatch.setattr(database, "connect_async", senza_async)
    with pytest.raises(CacheError, match="niente driver asincrono"):
        await DatabaseCache(database).get_async("a")


def test_increment_in_memoria_su_un_valore_non_intero() -> None:
    memoria = MemoryCache()
    memoria.set("nome", "Anna")
    with pytest.raises(TypeError, match="'nome' non contiene un intero"):
        memoria.increment("nome")


@pytest.mark.parametrize(
    ("url", "segnaposto", "intero"),
    [
        ("sqlite:///cache.sqlite3", "?", 'CAST(CAST("cache"."value" AS INTEGER) AS TEXT) = "cache"."value"'),
        ("postgresql://localhost/app", "%s", '"cache"."value" ~ \'^-{0,1}[0-9]+$\''),
    ],
)
def test_increment_controlla_l_intero_nella_stessa_istruzione(url: str, segnaposto: str, intero: str) -> None:
    sql, parametri = DatabaseCache(Database(url))._increment_sql("n", 1, None, 0)
    assert f"OR {intero} RETURNING" in sql
    # un "?" nella regex diventerebbe un segnaposto di troppo: uno per parametro
    assert sql.count(segnaposto) == len(parametri)
