"""Il comportamento della cache, uguale con CACHE_DRIVER=memory e CACHE_DRIVER=database."""

from __future__ import annotations

import enum
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from remige.modules.cache import Cache, CacheValueError, LockTimeout

from .conftest import OrologioFinto


@dataclass
class Prodotto:
    nome: str
    prezzo: Decimal


class Stato(enum.Enum):
    ATTIVO = "attivo"


# -- leggere e scrivere ----------------------------------------------------------------------------


def test_set_get_delete_clear(cache: Cache) -> None:
    cache.set("a", 1)
    cache.set("b", {"x": [1, 2]})
    assert cache.get("a") == 1
    assert cache.get("b") == {"x": [1, 2]}
    assert cache.get("manca") is None
    assert cache.get("manca", "default") == "default"
    assert cache.has("a") and not cache.has("manca")
    assert cache.delete("a") is True
    assert cache.delete("a") is False
    cache.clear()
    assert not cache.has("b")


def test_set_sostituisce(cache: Cache) -> None:
    cache.set("a", 1, ttl=10)
    cache.set("a", 2)
    assert cache.get("a") == 2


def test_i_valori_sono_json_e_tornano_copie(cache: Cache) -> None:
    lista = [1, 2]
    cache.set("lista", lista)
    lista.append(3)  # cambiare l'originale non cambia la cache
    copia = cache.get("lista")
    assert copia == [1, 2]
    copia.append(9)
    assert cache.get("lista") == [1, 2]


def test_tipi_supportati(cache: Cache) -> None:
    valori = {
        "testo": "ciao è",
        "intero": 7,
        "decimale": 1.5,
        "nulla": None,
        "booleano": True,
        "data": date(2026, 12, 12),
        "ora": datetime(2026, 12, 12, 8, 30),
        "durata": timedelta(minutes=5),
        "importo": Decimal("9.99"),
        "id": UUID("12345678-1234-5678-1234-567812345678"),
        "byte": b"\x00\x01",
        "tupla": (1, "a"),
        "enum": Stato.ATTIVO,
        "dataclass": Prodotto("penna", Decimal("1.20")),
    }
    cache.set_many(valori)
    assert cache.many(valori) == valori


def test_none_salvato_e_diverso_da_mancante(cache: Cache) -> None:
    cache.set("vuoto", None)
    assert cache.has("vuoto")
    assert cache.get("vuoto", "default") is None


def test_un_valore_non_salvabile_da_errore_subito(cache: Cache) -> None:
    with pytest.raises(CacheValueError, match=r"cache\['conn'\]: un valore di tipo lock"):
        cache.set("conn", threading.Lock())
    assert not cache.has("conn")


def test_set_e_chiavi_non_testo_non_si_salvano(cache: Cache) -> None:
    with pytest.raises(CacheValueError, match="tipo set"):
        cache.set("insieme", {1, 2})
    with pytest.raises(CacheValueError, match=r"il valore di 'mappa'.*dict keys must be strings"):
        cache.set("mappa", {1: "uno"})


def test_chiavi_non_valide(cache: Cache) -> None:
    with pytest.raises(ValueError, match="testo non vuoto"):
        cache.get("")
    with pytest.raises(ValueError, match="troppo lunga"):
        cache.set("x" * 256, 1)
    cache.set("x" * 255, 1)
    assert cache.get("x" * 255) == 1
    with pytest.raises(TypeError, match="lista di chiavi"):
        cache.many("ab")


# -- many e set_many -----------------------------------------------------------------------------


def test_many(cache: Cache) -> None:
    cache.set_many({"utente:1": "Anna", "utente:2": "Bruno"}, ttl=60)
    assert cache.many(["utente:2", "utente:9", "utente:1"]) == {
        "utente:2": "Bruno",
        "utente:9": None,
        "utente:1": "Anna",
    }
    assert list(cache.many(["utente:2", "utente:9", "utente:1"])) == ["utente:2", "utente:9", "utente:1"]
    assert cache.many(["utente:9"], default=0) == {"utente:9": 0}
    assert cache.many([]) == {}
    assert cache.many(["utente:1", "utente:1"]) == {"utente:1": "Anna"}
    cache.set_many({})


def test_many_con_tante_chiavi(cache: Cache) -> None:
    # con il database vanno in più query (500 chiavi per volta)
    valori = {f"k{numero}": numero for numero in range(1234)}
    cache.set_many(valori)
    assert cache.many(valori) == valori


# -- scadenza ------------------------------------------------------------------------------------


def test_scadenza(cache: Cache, orologio: OrologioFinto) -> None:
    cache.set("breve", "x", ttl=10)
    cache.set("timedelta", "y", ttl=timedelta(minutes=1))
    cache.set("sempre", "z")
    orologio.avanti(9.9)
    assert cache.many(["breve", "timedelta", "sempre"]) == {"breve": "x", "timedelta": "y", "sempre": "z"}
    orologio.avanti(0.1)
    assert cache.get("breve") is None and not cache.has("breve")
    orologio.avanti(50)
    assert cache.get("timedelta") is None
    assert cache.get("sempre") == "z"


def test_ttl_predefinito(cache: Cache, orologio: OrologioFinto) -> None:
    cache.default_ttl = 30
    cache.set("a", 1)
    cache.set("b", 1, ttl=60)
    orologio.avanti(30)
    assert cache.many(["a", "b"]) == {"a": None, "b": 1}


def test_prune(cache: Cache, orologio: OrologioFinto) -> None:
    cache.set("scade", 1, ttl=10)
    cache.set("resta", 1, ttl=100)
    cache.set("sempre", 1)
    assert cache.prune() == 0
    orologio.avanti(10)
    assert cache.prune() == 1
    assert cache.prune() == 0
    assert cache.many(["resta", "sempre"]) == {"resta": 1, "sempre": 1}


# -- remember ------------------------------------------------------------------------------------


def test_remember(cache: Cache, orologio: OrologioFinto) -> None:
    chiamate: list[int] = []

    def calcola() -> list[int]:
        chiamate.append(1)
        return [len(chiamate)]

    assert cache.remember("k", calcola, ttl=10) == [1]
    assert cache.remember("k", calcola, ttl=10) == [1]
    orologio.avanti(10)
    assert cache.remember("k", calcola, ttl=10) == [2]
    assert len(chiamate) == 2


def test_remember_restituisce_la_copia_salvata(cache: Cache) -> None:
    valore = cache.remember("tupla", lambda: (1, 2))
    assert valore == (1, 2) == cache.get("tupla")


def test_remember_con_lock(cache: Cache) -> None:
    assert cache.remember("k", lambda: "uno", lock=True) == "uno"
    assert cache.remember("k", lambda: "due", lock=True) == "uno"
    assert not cache.has("remige:lock:remember:k")  # il lucchetto è stato liberato


def test_remember_con_lock_ricontrolla_dopo_aver_aspettato(cache: Cache) -> None:
    # un altro processo ha il lucchetto e salva il valore mentre noi aspettiamo
    altro = cache.lock("remember:k")
    assert altro.acquire()

    def salva_e_libera() -> None:
        cache.set("k", "dell'altro")
        altro.release()

    timer = threading.Timer(0.15, salva_e_libera)
    timer.start()
    try:
        assert cache.remember("k", lambda: "mio", lock=True) == "dell'altro"
    finally:
        timer.join()


def test_remember_con_lock_occupato_troppo_a_lungo_calcola_lo_stesso(
    cache: Cache, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("remige.modules.cache.base.REMEMBER_LOCK_SECONDS", 0.05)
    assert cache.lock("remember:k").acquire()
    assert cache.remember("k", lambda: "calcolato", lock=True) == "calcolato"


# -- add e increment -----------------------------------------------------------------------------


def test_add(cache: Cache, orologio: OrologioFinto) -> None:
    assert cache.add("email:42", "inviata", ttl=60) is True
    assert cache.add("email:42", "di nuovo", ttl=60) is False
    assert cache.get("email:42") == "inviata"
    orologio.avanti(60)  # scaduta: conta come assente
    assert cache.add("email:42", "rinnovata", ttl=60) is True
    assert cache.get("email:42") == "rinnovata"


def test_add_da_tanti_thread_ne_salva_uno(cache: Cache) -> None:
    riusciti: list[int] = []
    pronti = threading.Barrier(8)

    def prova(numero: int) -> None:
        pronti.wait()
        if cache.add("unico", numero):
            riusciti.append(numero)

    threads = [threading.Thread(target=prova, args=(numero,)) for numero in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(riusciti) == 1
    assert cache.get("unico") == riusciti[0]


def test_increment_e_decrement(cache: Cache, orologio: OrologioFinto) -> None:
    assert cache.increment("visite") == 1
    assert cache.increment("visite") == 2
    assert cache.increment("visite", 10) == 12
    assert cache.decrement("visite") == 11
    assert cache.decrement("visite", 20) == -9
    assert cache.get("visite") == -9
    assert cache.decrement("nuova") == -1


def test_increment_ttl_solo_alla_creazione(cache: Cache, orologio: OrologioFinto) -> None:
    assert cache.increment("tentativi:ip", ttl=60) == 1
    orologio.avanti(50)
    assert cache.increment("tentativi:ip", ttl=60) == 2  # non sposta la scadenza
    orologio.avanti(10)
    assert cache.get("tentativi:ip") is None
    assert cache.increment("tentativi:ip", ttl=60) == 1  # scaduta: riparte da capo


def test_increment_su_un_valore_salvato_con_set(cache: Cache) -> None:
    cache.set("contatore", 41)
    assert cache.increment("contatore") == 42
    cache.set("saldo", -3)
    assert cache.increment("saldo") == -2
    assert cache.decrement("saldo", 5) == -7


@pytest.mark.parametrize("valore", ["Anna", "41", 1.5, True, None, [1]])
def test_increment_su_una_chiave_che_non_contiene_un_intero(cache: Cache, valore: object) -> None:
    cache.set("nome", valore)
    with pytest.raises(TypeError) as errore:
        cache.increment("nome")
    assert str(errore.value) == "increment(): la chiave 'nome' non contiene un intero."
    assert cache.get("nome", "mancante") == valore  # intatto: niente sovrascritto


async def test_increment_async_su_una_chiave_che_non_contiene_un_intero(cache: Cache) -> None:
    cache.set("nome", "Anna")
    with pytest.raises(TypeError, match="'nome' non contiene un intero"):
        await cache.increment_async("nome")
    assert cache.get("nome") == "Anna"


def test_increment_su_un_testo_scaduto_riparte_da_capo(cache: Cache, orologio: OrologioFinto) -> None:
    cache.set("nome", "Anna", ttl=60)
    orologio.avanti(61)
    assert cache.increment("nome") == 1  # scaduta vuol dire mancante: il testo non conta più


def test_increment_da_tanti_thread_non_perde_conti(cache: Cache) -> None:
    pronti = threading.Barrier(8)

    def conta() -> None:
        pronti.wait()
        for _ in range(25):
            cache.increment("conti")

    threads = [threading.Thread(target=conta) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert cache.get("conti") == 200


def test_increment_vuole_un_intero(cache: Cache) -> None:
    with pytest.raises(TypeError, match="intero"):
        cache.increment("x", 1.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="intero"):
        cache.increment("x", True)


# -- lucchetti -----------------------------------------------------------------------------------


def test_lock_con_with(cache: Cache) -> None:
    with cache.lock("report", seconds=30) as lucchetto:
        assert lucchetto.acquired
        assert cache.has("remige:lock:report")
        with pytest.raises(LockTimeout, match="'report' è rimasto occupato per 0 s"):
            with cache.lock("report", wait=0):
                pass  # pragma: no cover
    assert not lucchetto.acquired
    assert not cache.has("remige:lock:report")


def test_lock_acquire_e_release(cache: Cache) -> None:
    primo = cache.lock("import")
    secondo = cache.lock("import")
    assert primo.acquire(wait=0)
    assert not secondo.acquire(wait=0)
    assert not secondo.release()  # non è suo: non lo libera
    assert cache.has("remige:lock:import")
    assert primo.release()
    assert secondo.acquire(wait=0)
    secondo.release()


def test_lock_aspetta_che_si_liberi(cache: Cache) -> None:
    primo = cache.lock("coda")
    assert primo.acquire()
    timer = threading.Timer(0.15, primo.release)
    timer.start()
    try:
        with cache.lock("coda", wait=5) as secondo:
            assert secondo.acquired
    finally:
        timer.join()


def test_lock_scade_da_solo(cache: Cache, orologio: OrologioFinto) -> None:
    fermato = cache.lock("sync", seconds=10)
    assert fermato.acquire()  # un pod si spegne senza liberarlo
    nuovo = cache.lock("sync", seconds=10)
    assert not nuovo.acquire(wait=0)
    orologio.avanti(10)
    assert nuovo.acquire(wait=0)
    assert not fermato.release()  # scaduto e preso da un altro: non lo tocca
    assert nuovo.release()


def test_lock_solo_uno_alla_volta_tra_thread(cache: Cache) -> None:
    dentro: list[int] = []
    massimo: list[int] = []
    pronti = threading.Barrier(5)

    def lavora() -> None:
        pronti.wait()
        with cache.lock("sezione", wait=10):
            dentro.append(1)
            massimo.append(len(dentro))
            threading.Event().wait(0.01)
            dentro.pop()

    threads = [threading.Thread(target=lavora) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(massimo) == 5 and max(massimo) == 1


# -- async ---------------------------------------------------------------------------------------


async def test_async(cache: Cache, orologio: OrologioFinto) -> None:
    await cache.set_async("a", [1], ttl=10)
    await cache.set_many_async({"b": 2, "c": 3})
    await cache.set_many_async({})
    assert await cache.get_async("a") == [1]
    assert await cache.get_async("manca", 0) == 0
    assert await cache.many_async(["a", "b", "z"]) == {"a": [1], "b": 2, "z": None}
    assert await cache.has_async("b")
    assert await cache.delete_async("b") is True
    assert not await cache.has_async("b")
    assert await cache.add_async("d", 1) is True
    assert await cache.add_async("d", 2) is False
    assert await cache.increment_async("n", 5) == 5
    assert await cache.decrement_async("n", 2) == 3
    orologio.avanti(10)
    assert await cache.get_async("a") is None


async def test_remember_async(cache: Cache) -> None:
    chiamate: list[int] = []

    async def calcola() -> int:
        chiamate.append(1)
        return 42

    assert await cache.remember_async("k", calcola) == 42
    assert await cache.remember_async("k", calcola) == 42
    assert await cache.remember_async("l", calcola, lock=True) == 42
    assert await cache.remember_async("l", calcola, lock=True) == 42
    assert len(chiamate) == 2


async def test_remember_async_con_lock_ricontrolla(cache: Cache) -> None:
    assert cache.lock("remember:k").acquire()
    cache.set("k", "dell'altro")  # l'altro ha salvato ma tiene ancora il lucchetto
    cache.delete("remige:lock:remember:k")

    async def mio() -> str:
        return "mio"  # pragma: no cover

    # il valore c'è già: non serve neanche il lucchetto
    assert await cache.remember_async("k", mio, lock=True) == "dell'altro"


async def test_remember_async_con_lock_occupato(cache: Cache, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("remige.modules.cache.base.REMEMBER_LOCK_SECONDS", 0.05)
    assert cache.lock("remember:k").acquire()

    async def calcola() -> str:
        return "calcolato"

    assert await cache.remember_async("k", calcola, lock=True) == "calcolato"


async def test_remember_async_con_lock_trova_il_valore_dopo_il_lucchetto(
    cache: Cache, monkeypatch: pytest.MonkeyPatch
) -> None:
    letture = 0
    originale = cache.get_async

    async def get_lento(key: str, default: object = None) -> object:
        nonlocal letture
        letture += 1
        if letture == 1:  # la prima lettura non lo trova; intanto un altro lo salva
            valore = await originale(key, default)
            cache.set(key, "dell'altro")
            return valore
        return await originale(key, default)

    monkeypatch.setattr(cache, "get_async", get_lento)

    async def mio() -> str:
        return "mio"  # pragma: no cover

    assert await cache.remember_async("k", mio, lock=True) == "dell'altro"


async def test_lock_async(cache: Cache) -> None:
    async with cache.lock_async("report") as lucchetto:
        assert lucchetto.acquired
        altro = cache.lock_async("report", wait=0.15)
        with pytest.raises(LockTimeout):
            async with altro:
                pass  # pragma: no cover
    assert not cache.has("remige:lock:report")
    primo = cache.lock_async("x")
    assert await primo.acquire_async(wait=0)
    assert not await cache.lock_async("x").acquire_async(wait=0)
    assert await primo.release_async()
