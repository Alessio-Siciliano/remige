"""La prova che conta: lo scope ``scoped`` è isolato tra contesti concorrenti.

Due task asincroni (e due thread) vengono forzati a stare *contemporaneamente*
dentro il proprio scope tramite una barriera. Ciascuno deve vedere la propria
istanza ``scoped``, mai quella dell'altro. È esattamente la race condition che un
Singleton globale introdurrebbe e che Remige evita con i ``contextvars``.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from remige import Application, get_active_scope

from ..helpers import FakeResource


@pytest.fixture
def app(app: Application) -> Application:
    """L'``Application`` vuota condivisa, con ``FakeResource`` registrata come ``scoped``."""
    app.register(FakeResource, scope="scoped")
    return app


async def test_due_task_concorrenti_hanno_scope_isolati(app: Application) -> None:
    barrier = asyncio.Barrier(2)
    risultati: dict[str, tuple[int, int]] = {}

    async def lavoro(chiave: str) -> None:
        async def job() -> None:
            primo = get_active_scope().resolve(FakeResource)
            # Forza entrambi i task a essere dentro il proprio scope insieme.
            await barrier.wait()
            secondo = get_active_scope().resolve(FakeResource)
            risultati[chiave] = (primo.uid, secondo.uid)

        await app.run_in_context_async(job)

    # gather avvolge ogni coroutine in un task, con la propria copia del contesto
    await asyncio.gather(lavoro("A"), lavoro("B"))

    # Dentro lo stesso scope: stessa istanza (stesso uid).
    assert risultati["A"][0] == risultati["A"][1]
    assert risultati["B"][0] == risultati["B"][1]
    # Tra scope concorrenti: istanze diverse -> nessuna contaminazione.
    assert risultati["A"][0] != risultati["B"][0]
    # Entrambe le connessioni sono state chiuse a fine scope.
    assert len(FakeResource.closed) == 2


def test_due_thread_concorrenti_hanno_scope_isolati(app: Application) -> None:
    barrier = threading.Barrier(2)
    risultati: dict[str, tuple[FakeResource, FakeResource]] = {}

    def lavoro(chiave: str) -> None:
        def job() -> None:
            primo = get_active_scope().resolve(FakeResource)
            barrier.wait()
            secondo = get_active_scope().resolve(FakeResource)
            risultati[chiave] = (primo, secondo)

        app.run_in_context(job)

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
