"""Test dei tre cicli di vita (scope), del teardown e dell'isolamento tra contesti concorrenti.

La prova che conta: due task asincroni (e due thread) vengono forzati a stare
*contemporaneamente* dentro il proprio scope tramite una barriera. Ciascuno deve vedere la
propria istanza ``scoped``, mai quella dell'altro: è la race condition che un Singleton
globale introdurrebbe e che Remige evita con i ``contextvars``.
"""

from __future__ import annotations

import asyncio
import logging
import threading

import pytest

from remige import Application, NoActiveScopeError, get_active_app, get_active_scope, resolve

from ..helpers import ChiusuraRotta, FakeResource, SenzaChiusura, SoloAclose


class Connessione(FakeResource):
    """Risorsa ``scoped``."""


class Cache(FakeResource):
    """Risorsa ``app_singleton``."""


class Dto(FakeResource):
    """Risorsa ``transient``."""


@pytest.fixture
def app(app: Application) -> Application:
    """L'``Application`` vuota condivisa, con una risorsa per ciascun ciclo di vita."""
    app.scoped(Connessione)
    app.singleton(Cache)
    app.transient(Dto)
    return app


def test_transient_crea_sempre_una_nuova_istanza(app: Application) -> None:
    with app.scope():
        a = app.resolve(Dto)
        b = app.resolve(Dto)
    assert a is not b
    assert a.uid != b.uid


def test_scoped_unico_dentro_lo_stesso_scope(app: Application) -> None:
    with app.scope():
        a = app.resolve(Connessione)
        b = app.resolve(Connessione)
        assert a is b


def test_scoped_diverso_tra_scope_diversi(app: Application) -> None:
    with app.scope():
        a = app.resolve(Connessione)
    with app.scope():
        b = app.resolve(Connessione)
    assert a is not b


def test_app_singleton_unico_tra_scope_diversi(app: Application) -> None:
    with app.scope():
        a = app.resolve(Cache)
    with app.scope():
        b = app.resolve(Cache)
    assert a is b


def test_scoped_viene_chiuso_alla_fine_dello_scope(app: Application) -> None:
    with app.scope():
        conn = app.resolve(Connessione)
        assert not conn.is_closed
    assert conn.is_closed
    assert conn.uid in FakeResource.closed


def test_app_singleton_non_chiuso_a_fine_scope_ma_a_shutdown(app: Application) -> None:
    with app.scope():
        cache = app.resolve(Cache)
    assert not cache.is_closed  # sopravvive allo scope
    app.shutdown()
    assert cache.is_closed


def test_instance_non_viene_chiusa_allo_shutdown(app: Application) -> None:
    esterna = Cache()
    app.instance(Cache, esterna)
    assert app.resolve(Cache) is esterna
    app.shutdown()
    assert not esterna.is_closed  # la possiede chi l'ha creata


def test_scoped_fuori_da_uno_scope_solleva_errore(app: Application) -> None:
    with pytest.raises(NoActiveScopeError):
        app.resolve(Connessione)


def test_resolve_e_get_active_app_dentro_uno_scope(app: Application) -> None:
    with app.scope():
        assert isinstance(resolve(Connessione), Connessione)
        assert get_active_app() is app


def test_get_active_app_fuori_da_uno_scope() -> None:
    with pytest.raises(NoActiveScopeError):
        get_active_app()


def test_servizio_senza_close(app: Application) -> None:
    app.scoped(SenzaChiusura)
    with app.scope():
        app.resolve(SenzaChiusura)


def test_solo_aclose_registra_un_warning(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    app.scoped(SoloAclose)
    with caplog.at_level(logging.WARNING, logger="remige"), app.scope():
        servizio = app.resolve(SoloAclose)
    assert not servizio.chiuso
    avvisi = [r for r in caplog.records if r.name.startswith("remige") and r.levelno >= logging.WARNING]
    assert avvisi
    assert "chiusura asincrona" in avvisi[0].getMessage()
    assert avvisi[0].__dict__["event.name"] == "remige.service.not_closed"
    assert avvisi[0].__dict__["remige.service.name"] == avvisi[0].args[0]  # type: ignore[index]


def test_close_che_fallisce_non_interrompe_lo_scope(
    app: Application, caplog: pytest.LogCaptureFixture
) -> None:
    app.scoped(ChiusuraRotta)
    with caplog.at_level(logging.WARNING, logger="remige"), app.scope():
        app.resolve(ChiusuraRotta)
    avvisi = [r for r in caplog.records if r.name.startswith("remige") and r.levelno >= logging.WARNING]
    assert avvisi
    assert "errore chiudendo" in avvisi[0].getMessage()
    assert avvisi[0].__dict__["event.name"] == "remige.service.close_failed"
    assert avvisi[0].__dict__["remige.service.name"] == avvisi[0].args[0]  # type: ignore[index]


@pytest.fixture
def app_concorrente(app: Application) -> Application:
    """L'``Application`` vuota condivisa, con ``FakeResource`` registrata come ``scoped``."""
    app.register(FakeResource, scope="scoped")
    return app


async def test_due_task_concorrenti_hanno_scope_isolati(app_concorrente: Application) -> None:
    barrier = asyncio.Barrier(2)
    risultati: dict[str, tuple[int, int]] = {}

    async def lavoro(chiave: str) -> None:
        async def job() -> None:
            primo = get_active_scope().resolve(FakeResource)
            # Forza entrambi i task a essere dentro il proprio scope insieme.
            await barrier.wait()
            secondo = get_active_scope().resolve(FakeResource)
            risultati[chiave] = (primo.uid, secondo.uid)

        await app_concorrente.run_in_context_async(job)

    # gather avvolge ogni coroutine in un task, con la propria copia del contesto
    await asyncio.gather(lavoro("A"), lavoro("B"))

    # Dentro lo stesso scope: stessa istanza (stesso uid).
    assert risultati["A"][0] == risultati["A"][1]
    assert risultati["B"][0] == risultati["B"][1]
    # Tra scope concorrenti: istanze diverse -> nessuna contaminazione.
    assert risultati["A"][0] != risultati["B"][0]
    # Entrambe le connessioni sono state chiuse a fine scope.
    assert len(FakeResource.closed) == 2


def test_due_thread_concorrenti_hanno_scope_isolati(app_concorrente: Application) -> None:
    barrier = threading.Barrier(2)
    risultati: dict[str, tuple[FakeResource, FakeResource]] = {}

    def lavoro(chiave: str) -> None:
        def job() -> None:
            primo = get_active_scope().resolve(FakeResource)
            barrier.wait()
            secondo = get_active_scope().resolve(FakeResource)
            risultati[chiave] = (primo, secondo)

        app_concorrente.run_in_context(job)

    t1 = threading.Thread(target=lavoro, args=("A",))
    t2 = threading.Thread(target=lavoro, args=("B",))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # Le verifiche stanno nel thread principale: un assert fallito in un thread non fa fallire il test.
    assert risultati["A"][0] is risultati["A"][1]
    assert risultati["B"][0] is risultati["B"][1]
    assert risultati["A"][0].uid != risultati["B"][0].uid
    assert len(FakeResource.closed) == 2
