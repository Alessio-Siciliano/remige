"""La prova che conta: lo scope ``scoped`` è isolato tra contesti concorrenti.

Due task asincroni (e due thread) vengono forzati a stare *contemporaneamente*
dentro il proprio scope tramite una barriera. Ciascuno deve vedere la propria
istanza ``scoped``, mai quella dell'altro. È esattamente la race condition che un
Singleton globale introdurrebbe e che Remige evita con i ``contextvars``.
"""

from __future__ import annotations

import asyncio
import threading
import unittest

from remige import Application, get_active_scope

from ._helpers import FakeResource


class ConcorrenzaAsyncTest(unittest.TestCase):
    def setUp(self) -> None:
        FakeResource.reset()
        self.app = Application()
        self.app.register("conn", FakeResource, scope="scoped")

    def test_due_task_concorrenti_hanno_scope_isolati(self) -> None:
        barrier = asyncio.Barrier(2)
        risultati: dict[str, tuple[int, int]] = {}

        async def lavoro(chiave: str) -> None:
            async def job() -> None:
                primo = get_active_scope().resolve("conn")
                # Forza entrambi i task a essere dentro il proprio scope insieme.
                await barrier.wait()
                secondo = get_active_scope().resolve("conn")
                risultati[chiave] = (primo.uid, secondo.uid)

            await self.app.run_in_context_async(job)

        async def main() -> None:
            await asyncio.gather(lavoro("A"), lavoro("B"))

        asyncio.run(main())

        # Dentro lo stesso scope: stessa istanza (stesso uid).
        self.assertEqual(risultati["A"][0], risultati["A"][1])
        self.assertEqual(risultati["B"][0], risultati["B"][1])
        # Tra scope concorrenti: istanze diverse -> nessuna contaminazione.
        self.assertNotEqual(risultati["A"][0], risultati["B"][0])
        # Entrambe le connessioni sono state chiuse a fine scope.
        self.assertEqual(len(FakeResource.closed), 2)


class ConcorrenzaThreadTest(unittest.TestCase):
    def setUp(self) -> None:
        FakeResource.reset()
        self.app = Application()
        self.app.register("conn", FakeResource, scope="scoped")

    def test_due_thread_concorrenti_hanno_scope_isolati(self) -> None:
        barrier = threading.Barrier(2)
        risultati: dict[str, int] = {}

        def lavoro(chiave: str) -> None:
            def job() -> None:
                primo = get_active_scope().resolve("conn")
                barrier.wait()
                secondo = get_active_scope().resolve("conn")
                assert primo is secondo
                risultati[chiave] = primo.uid

            self.app.run_in_context(job)

        t1 = threading.Thread(target=lavoro, args=("A",))
        t2 = threading.Thread(target=lavoro, args=("B",))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertNotEqual(risultati["A"], risultati["B"])
        self.assertEqual(len(FakeResource.closed), 2)


if __name__ == "__main__":
    unittest.main()
