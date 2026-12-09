"""Test dei decoratori ``@inject`` e ``@with_db``, versioni sync e async."""

from __future__ import annotations

import asyncio
import unittest

from remige import Application, inject, with_db

from ._helpers import FakeResource


class InjectTest(unittest.TestCase):
    def setUp(self) -> None:
        FakeResource.reset()
        self.app = Application()
        self.app.register("servizio", lambda: "valore-iniettato", scope="scoped")

    def test_inject_valorizza_il_kwarg(self) -> None:
        @inject("servizio")
        def funzione(servizio=None):
            return servizio

        with self.app.scope():
            self.assertEqual(funzione(), "valore-iniettato")

    def test_inject_non_sovrascrive_argomento_esplicito(self) -> None:
        @inject("servizio")
        def funzione(servizio=None):
            return servizio

        with self.app.scope():
            self.assertEqual(funzione(servizio="passato-a-mano"), "passato-a-mano")

    def test_inject_kwarg_name_personalizzato(self) -> None:
        @inject("servizio", kwarg_name="dep")
        def funzione(dep=None):
            return dep

        with self.app.scope():
            self.assertEqual(funzione(), "valore-iniettato")

    def test_inject_async(self) -> None:
        @inject("servizio")
        async def funzione(servizio=None):
            await asyncio.sleep(0)
            return servizio

        async def main():
            async with self.app.scope_async():
                return await funzione()

        self.assertEqual(asyncio.run(main()), "valore-iniettato")


class WithDbTest(unittest.TestCase):
    def setUp(self) -> None:
        FakeResource.reset()
        self.app = Application()
        self.app.register("db", FakeResource, scope="scoped")

    def test_commit_su_successo(self) -> None:
        @with_db()
        def crea(db=None):
            return db

        with self.app.scope():
            conn = crea()
        self.assertEqual(conn.commits, 1)
        self.assertEqual(conn.rollbacks, 0)

    def test_rollback_su_eccezione(self) -> None:
        @with_db()
        def esplode(db=None):
            raise ValueError("boom")

        with self.app.scope():
            with self.assertRaises(ValueError):
                esplode()
            conn = self.app.resolve("db")  # stessa istanza scoped
        self.assertEqual(conn.rollbacks, 1)
        self.assertEqual(conn.commits, 0)

    def test_stessa_connessione_in_piu_chiamate_dello_stesso_scope(self) -> None:
        catturate = []

        @with_db()
        def passo(db=None):
            catturate.append(db)

        with self.app.scope():
            passo()
            passo()
        self.assertIs(catturate[0], catturate[1])

    def test_with_db_async_commit(self) -> None:
        @with_db()
        async def crea(db=None):
            await asyncio.sleep(0)
            return db

        async def main():
            async with self.app.scope_async():
                return await crea()

        conn = asyncio.run(main())
        self.assertEqual(conn.commits, 1)


if __name__ == "__main__":
    unittest.main()
