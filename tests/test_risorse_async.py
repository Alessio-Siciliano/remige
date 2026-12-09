"""Risorse con metodi asincroni (asyncpg, AsyncSession di SQLAlchemy, Motor, redis.asyncio).

``commit``/``rollback``/``close`` sono coroutine: Remige deve attenderle nei
contesti async e, in quelli sincroni, segnalarlo invece di perderle in silenzio.
"""

from __future__ import annotations

import asyncio
import unittest
import warnings

from remige import Application, AsyncResourceError, get_active_scope, with_db
from remige.http.asgi import ASGIScope, Message, Receive, RemigeMiddleware, Send


class FakeAsyncConnection:
    """Connessione asincrona finta: tutti i metodi del ciclo di vita sono coroutine."""

    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0
        self.is_closed = False

    async def commit(self) -> None:
        await asyncio.sleep(0)
        self.commits += 1

    async def rollback(self) -> None:
        await asyncio.sleep(0)
        self.rollbacks += 1

    async def close(self) -> None:
        await asyncio.sleep(0)
        self.is_closed = True


class FakeAcloseClient:
    """Client con ``aclose()`` asincrono e ``close()`` deprecato (stile redis.asyncio)."""

    def __init__(self) -> None:
        self.closed_with: str | None = None

    async def aclose(self) -> None:
        self.closed_with = "aclose"

    def close(self) -> None:
        self.closed_with = "close"


class WithDbAsyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self.app = Application()
        self.app.register("db", FakeAsyncConnection, scope="scoped")

    def test_commit_asincrono_viene_atteso(self) -> None:
        @with_db()
        async def salva(db: FakeAsyncConnection | None = None) -> FakeAsyncConnection:
            assert db is not None
            return db

        conn = asyncio.run(self.app.run_in_context_async(salva))

        self.assertEqual((conn.commits, conn.rollbacks), (1, 0))

    def test_rollback_asincrono_viene_atteso(self) -> None:
        catturata: list[FakeAsyncConnection] = []

        @with_db()
        async def esplode(db: FakeAsyncConnection | None = None) -> None:
            assert db is not None
            catturata.append(db)
            raise ValueError("errore")

        with self.assertRaises(ValueError):
            asyncio.run(self.app.run_in_context_async(esplode))

        self.assertEqual((catturata[0].commits, catturata[0].rollbacks), (0, 1))

    def test_connessione_async_in_funzione_sync_solleva_errore_chiaro(self) -> None:
        eseguita: list[bool] = []

        @with_db()
        def sincrona(db: FakeAsyncConnection | None = None) -> None:
            eseguita.append(True)

        with warnings.catch_warnings():
            warnings.simplefilter("error")  # nessun "coroutine was never awaited"
            with self.assertRaises(AsyncResourceError), self.assertLogs("remige", "WARNING"):
                self.app.run_in_context(sincrona)

        self.assertEqual(eseguita, [])  # la funzione non parte: niente lavoro senza commit


class ChiusuraAsyncTest(unittest.TestCase):
    def test_scope_async_attende_close_asincrono(self) -> None:
        app = Application()
        app.register("db", FakeAsyncConnection, scope="scoped")

        async def scenario() -> FakeAsyncConnection:
            async with app.scope_async():
                conn: FakeAsyncConnection = get_active_scope().resolve("db")
            return conn

        self.assertTrue(asyncio.run(scenario()).is_closed)

    def test_scope_async_preferisce_aclose(self) -> None:
        app = Application()
        app.register("client", FakeAcloseClient, scope="scoped")

        async def scenario() -> FakeAcloseClient:
            async with app.scope_async():
                client: FakeAcloseClient = get_active_scope().resolve("client")
            return client

        self.assertEqual(asyncio.run(scenario()).closed_with, "aclose")

    def test_scope_sync_con_close_asincrono_registra_warning_senza_runtimewarning(self) -> None:
        app = Application()
        app.register("db", FakeAsyncConnection, scope="scoped")

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            with self.assertLogs("remige", "WARNING") as log, app.scope():
                conn: FakeAsyncConnection = app.resolve("db")

        self.assertFalse(conn.is_closed)
        self.assertIn("scope_async", log.output[0])

    def test_shutdown_async_chiude_gli_app_singleton_asincroni(self) -> None:
        app = Application()
        app.register("pool", FakeAsyncConnection, scope="app_singleton")
        pool: FakeAsyncConnection = app.resolve("pool")

        asyncio.run(app.shutdown_async())

        self.assertTrue(pool.is_closed)

    def test_lifespan_del_middleware_chiude_gli_app_singleton_asincroni(self) -> None:
        app = Application()
        app.register("pool", FakeAsyncConnection, scope="app_singleton")
        pool: FakeAsyncConnection = app.resolve("pool")

        async def app_interna(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
            await receive()
            await send({"type": "lifespan.shutdown.complete"})

        async def receive() -> Message:
            return {"type": "lifespan.shutdown"}

        async def send(message: Message) -> None:
            pass

        middleware = RemigeMiddleware(app_interna, application=app)
        asyncio.run(middleware({"type": "lifespan"}, receive, send))

        self.assertTrue(pool.is_closed)


if __name__ == "__main__":
    unittest.main()
