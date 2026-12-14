"""La cache nel database su un PostgreSQL vero: più pod che leggono e scrivono insieme."""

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


@pytest.fixture
def app(postgres_url: str, tmp_path: Path) -> Iterator[Application]:
    suffisso = uuid.uuid4().hex[:8]
    config = Config(
        {
            "DATABASE_URL": postgres_url,
            "CACHE_DRIVER": "database",
            "CACHE_TABLE": f"cache_{suffisso}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "MIGRATIONS_TABLE": f"migrations_{suffisso}",
        }
    )
    app = Application(providers=[DatabaseProvider, CacheProvider], config=config)
    assert app.console.run(["cache:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    yield app
    assert app.console.run(["migrate:reset", "--force"]) == 0
    with app.scope():
        db = app.resolve(Connection)
        db.execute(f'DROP TABLE IF EXISTS "migrations_{suffisso}"')
        db.commit()


def pod(app: Application) -> DatabaseCache:
    """Un'altra cache sulla stessa tabella: come un altro pod."""
    cache = app.resolve(Cache)
    assert isinstance(cache, DatabaseCache)
    return DatabaseCache(app.resolve(Database), cache.table)


def insieme(quanti: int, lavoro: Callable[[int], object]) -> None:
    pronti = threading.Barrier(quanti)

    def parti(numero: int) -> None:
        pronti.wait()
        lavoro(numero)

    threads = [threading.Thread(target=parti, args=(numero,)) for numero in range(quanti)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def test_valori_scadenze_e_many(app: Application) -> None:
    cache = pod(app)
    cache.set_many({f"k{n}": {"n": n} for n in range(1200)}, ttl=60)
    assert pod(app).many([f"k{n}" for n in range(1200)]) == {f"k{n}": {"n": n} for n in range(1200)}
    cache.set("scaduta", 1, ttl=-1)
    assert pod(app).get("scaduta") is None
    assert cache.prune() == 1


def test_dieci_pod_add_ne_salva_uno(app: Application) -> None:
    riusciti: list[int] = []

    def prova(numero: int) -> None:
        if pod(app).add("email:42", numero, ttl=60):
            riusciti.append(numero)

    insieme(10, prova)
    assert len(riusciti) == 1
    assert pod(app).get("email:42") == riusciti[0]


def test_add_su_una_chiave_scaduta(app: Application) -> None:
    cache = pod(app)
    cache.set("vecchia", "a", ttl=-1)
    assert cache.add("vecchia", "b", ttl=60)
    assert not cache.add("vecchia", "c", ttl=60)
    assert cache.get("vecchia") == "b"


def test_dieci_pod_increment_non_perdono_conti(app: Application) -> None:
    def conta(numero: int) -> None:
        cache = pod(app)
        for _ in range(20):
            cache.increment("visite", ttl=60)

    insieme(10, conta)
    assert pod(app).get("visite") == 200
    assert pod(app).decrement("visite", 50) == 150


@pytest.mark.parametrize("valore", ["Anna", "41", 1.5, True, None, [1]])
def test_increment_su_una_chiave_che_non_contiene_un_intero(app: Application, valore: object) -> None:
    """Lo stesso TypeError della cache in memoria e di SQLite, e il valore resta (#51)."""
    cache = pod(app)
    cache.set("nome", valore)
    with pytest.raises(TypeError) as errore:
        cache.increment("nome")
    assert str(errore.value) == "increment(): la chiave 'nome' non contiene un intero."
    assert cache.get("nome", "mancante") == valore


async def test_increment_async_su_un_testo(app: Application) -> None:
    cache = pod(app)
    cache.set("nome", "Anna")
    with pytest.raises(TypeError, match="'nome' non contiene un intero"):
        await cache.increment_async("nome")
    cache.set("saldo", -3)
    assert await cache.increment_async("saldo") == -2


def test_dieci_pod_un_lucchetto(app: Application) -> None:
    dentro: list[int] = []
    massimo: list[int] = []

    def lavora(numero: int) -> None:
        with pod(app).lock("report", seconds=30, wait=20):
            dentro.append(numero)
            massimo.append(len(dentro))
            threading.Event().wait(0.02)
            dentro.pop()

    insieme(10, lavora)
    assert len(massimo) == 10 and max(massimo) == 1


def test_remember_con_lock_calcola_una_volta(app: Application) -> None:
    calcoli: list[int] = []

    def lento() -> str:
        calcoli.append(1)
        threading.Event().wait(0.3)
        return "report"

    risultati: list[str] = []
    insieme(5, lambda numero: risultati.append(pod(app).remember("report", lento, ttl=60, lock=True)))
    assert risultati == ["report"] * 5
    assert len(calcoli) == 1


async def test_async_su_postgres(app: Application) -> None:
    database = app.resolve(Database)
    cache = DatabaseCache(database, pod(app).table)
    try:
        await cache.set_many_async({"a": 1, "b": [2]}, ttl=60)
        assert await cache.many_async(["a", "b", "c"]) == {"a": 1, "b": [2], "c": None}
        aggiunti = await asyncio.gather(*(cache.add_async("unico", n) for n in range(5)))
        assert aggiunti.count(True) == 1
        conti = await asyncio.gather(*(cache.increment_async("n") for _ in range(5)))
        assert sorted(conti) == [1, 2, 3, 4, 5]
        async with cache.lock_async("x"):
            assert not await cache.lock_async("x").acquire_async(wait=0)
    finally:
        await database.aclose()
