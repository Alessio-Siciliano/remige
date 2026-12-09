"""Test di :class:`remige.http.RemigeMiddleware`, senza framework web.

Le "applicazioni ASGI" qui sotto sono semplici coroutine: bastano per verificare
che ogni richiesta abbia il proprio scope, che le risorse ``scoped`` vengano
chiuse a fine richiesta e che il lifespan chiuda gli ``app_singleton``.
"""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from remige import Application, NoActiveScopeError, get_active_scope
from remige.http.asgi import ASGIScope, Message, Receive, RemigeMiddleware, Send

from ._helpers import FakeResource


async def _receive_vuoto() -> Message:
    return {"type": "http.request", "body": b"", "more_body": False}


class _Raccoglitore:
    """``send`` finto che memorizza i messaggi inviati."""

    def __init__(self) -> None:
        self.messaggi: list[Message] = []

    async def __call__(self, message: Message) -> None:
        self.messaggi.append(message)


def _http(path: str = "/") -> ASGIScope:
    return {"type": "http", "method": "GET", "path": path}


class RichiesteHttpTest(unittest.TestCase):
    def setUp(self) -> None:
        FakeResource.reset()
        self.app = Application()
        self.app.register("conn", FakeResource, scope="scoped")

    def test_ogni_richiesta_ha_uno_scope_e_risorse_chiuse_a_fine_richiesta(self) -> None:
        visti: list[tuple[int, int]] = []

        async def endpoint(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
            prima = get_active_scope().resolve("conn")
            seconda = get_active_scope().resolve("conn")
            visti.append((prima.uid, seconda.uid))
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        middleware = RemigeMiddleware(endpoint, application=self.app)

        async def scenario() -> None:
            await middleware(_http(), _receive_vuoto, _Raccoglitore())
            await middleware(_http(), _receive_vuoto, _Raccoglitore())

        asyncio.run(scenario())

        self.assertEqual(visti, [(1, 1), (2, 2)])  # stessa istanza nella richiesta, nuova tra richieste
        self.assertEqual(FakeResource.closed, [1, 2])

    def test_richieste_concorrenti_hanno_scope_isolati(self) -> None:
        barrier = asyncio.Barrier(2)
        risultati: dict[str, int] = {}

        async def endpoint(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
            mia = get_active_scope().resolve("conn")
            await barrier.wait()  # entrambe le richieste sono "dentro" nello stesso momento
            risultati[asgi_scope["path"]] = get_active_scope().resolve("conn").uid
            self.assertEqual(mia.uid, risultati[asgi_scope["path"]])

        middleware = RemigeMiddleware(endpoint, application=self.app)

        async def scenario() -> None:
            await asyncio.gather(
                middleware(_http("/a"), _receive_vuoto, _Raccoglitore()),
                middleware(_http("/b"), _receive_vuoto, _Raccoglitore()),
            )

        asyncio.run(scenario())

        self.assertEqual(len(set(risultati.values())), 2)
        self.assertEqual(sorted(FakeResource.closed), [1, 2])

    def test_eccezione_nell_endpoint_chiude_comunque_lo_scope(self) -> None:
        async def endpoint(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
            get_active_scope().resolve("conn")
            raise RuntimeError("errore nell'endpoint")

        middleware = RemigeMiddleware(endpoint, application=self.app)

        with self.assertRaises(RuntimeError):
            asyncio.run(middleware(_http(), _receive_vuoto, _Raccoglitore()))
        self.assertEqual(FakeResource.closed, [1])

    def test_websocket_ha_uno_scope_per_tutta_la_connessione(self) -> None:
        uid: list[int] = []

        async def endpoint(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
            uid.append(get_active_scope().resolve("conn").uid)
            await asyncio.sleep(0)
            uid.append(get_active_scope().resolve("conn").uid)

        middleware = RemigeMiddleware(endpoint, application=self.app)
        asyncio.run(middleware({"type": "websocket", "path": "/ws"}, _receive_vuoto, _Raccoglitore()))

        self.assertEqual(uid, [1, 1])
        self.assertEqual(FakeResource.closed, [1])


class LifespanTest(unittest.TestCase):
    def setUp(self) -> None:
        FakeResource.reset()
        self.app = Application()
        self.app.register("client", FakeResource, scope="app_singleton")

    def _avvia(
        self, risposta_shutdown: str, middleware_kwargs: dict[str, Any] | None = None
    ) -> _Raccoglitore:
        """Simula avvio e spegnimento del server; l'app interna risponde con ``risposta_shutdown``."""
        richieste_scope: list[bool] = []

        async def app_interna(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
            try:
                get_active_scope()
                richieste_scope.append(True)
            except NoActiveScopeError:
                richieste_scope.append(False)
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": risposta_shutdown})
                    return

        messaggi_server: list[Message] = [{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}]

        async def receive() -> Message:
            return messaggi_server.pop(0)

        inviati = _Raccoglitore()
        middleware = RemigeMiddleware(app_interna, application=self.app, **(middleware_kwargs or {}))

        async def scenario() -> None:
            # Crea l'app_singleton come farebbe una richiesta durante la vita del server.
            with self.app.scope():
                self.app.resolve("client")
            await middleware({"type": "lifespan"}, receive, inviati)

        asyncio.run(scenario())
        self.assertEqual(richieste_scope, [False])  # il lifespan non apre uno scope
        return inviati

    def test_shutdown_completo_chiude_gli_app_singleton(self) -> None:
        inviati = self._avvia("lifespan.shutdown.complete")

        self.assertEqual(FakeResource.closed, [1])
        self.assertEqual(
            [m["type"] for m in inviati.messaggi],
            ["lifespan.startup.complete", "lifespan.shutdown.complete"],
        )

    def test_shutdown_fallito_chiude_comunque_gli_app_singleton(self) -> None:
        self._avvia("lifespan.shutdown.failed")

        self.assertEqual(FakeResource.closed, [1])

    def test_shutdown_disattivato_non_chiude_gli_app_singleton(self) -> None:
        self._avvia("lifespan.shutdown.complete", {"shutdown_on_lifespan": False})

        self.assertEqual(FakeResource.closed, [])


if __name__ == "__main__":
    unittest.main()
