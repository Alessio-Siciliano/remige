"""Test di :class:`remige.asgi.RemigeMiddleware`, senza framework web.

Le "applicazioni ASGI" qui sotto sono semplici coroutine: bastano per verificare
che ogni richiesta abbia il proprio scope, che le risorse ``scoped`` vengano
chiuse a fine richiesta e che il lifespan chiuda gli ``app_singleton``.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from remige import Application, NoActiveScopeError, get_active_scope
from remige.asgi import ASGIScope, Message, Receive, RemigeMiddleware, Send

from .helpers import FakeResource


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


# --- richieste HTTP e WebSocket ----------------------------------------------------------------


@pytest.fixture
def app_scoped(app: Application) -> Application:
    """L'``Application`` con ``FakeResource`` registrata come ``scoped``."""
    app.register(FakeResource, scope="scoped")
    return app


async def test_ogni_richiesta_ha_uno_scope_e_risorse_chiuse_a_fine_richiesta(
    app_scoped: Application,
) -> None:
    visti: list[tuple[int, int]] = []

    async def endpoint(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
        prima = get_active_scope().resolve(FakeResource)
        seconda = get_active_scope().resolve(FakeResource)
        visti.append((prima.uid, seconda.uid))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = RemigeMiddleware(endpoint, application=app_scoped)

    await middleware(_http(), _receive_vuoto, _Raccoglitore())
    await middleware(_http(), _receive_vuoto, _Raccoglitore())

    assert visti == [(1, 1), (2, 2)]  # stessa istanza nella richiesta, nuova tra richieste
    assert FakeResource.closed == [1, 2]


async def test_richieste_concorrenti_hanno_scope_isolati(app_scoped: Application) -> None:
    barrier = asyncio.Barrier(2)
    risultati: dict[str, int] = {}

    async def endpoint(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
        mia = get_active_scope().resolve(FakeResource)
        await barrier.wait()  # entrambe le richieste sono "dentro" nello stesso momento
        risultati[asgi_scope["path"]] = get_active_scope().resolve(FakeResource).uid
        assert mia.uid == risultati[asgi_scope["path"]]

    middleware = RemigeMiddleware(endpoint, application=app_scoped)

    await asyncio.gather(
        middleware(_http("/a"), _receive_vuoto, _Raccoglitore()),
        middleware(_http("/b"), _receive_vuoto, _Raccoglitore()),
    )

    assert len(set(risultati.values())) == 2
    assert sorted(FakeResource.closed) == [1, 2]


async def test_eccezione_nell_endpoint_chiude_comunque_lo_scope(app_scoped: Application) -> None:
    async def endpoint(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
        get_active_scope().resolve(FakeResource)
        raise RuntimeError("errore nell'endpoint")

    middleware = RemigeMiddleware(endpoint, application=app_scoped)

    with pytest.raises(RuntimeError, match="errore nell'endpoint"):
        await middleware(_http(), _receive_vuoto, _Raccoglitore())
    assert FakeResource.closed == [1]


async def test_websocket_ha_uno_scope_per_tutta_la_connessione(app_scoped: Application) -> None:
    uid: list[int] = []

    async def endpoint(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
        uid.append(get_active_scope().resolve(FakeResource).uid)
        await asyncio.sleep(0)
        uid.append(get_active_scope().resolve(FakeResource).uid)

    middleware = RemigeMiddleware(endpoint, application=app_scoped)
    await middleware({"type": "websocket", "path": "/ws"}, _receive_vuoto, _Raccoglitore())

    assert uid == [1, 1]
    assert FakeResource.closed == [1]


# --- lifespan ----------------------------------------------------------------------------------


@pytest.fixture
def app_singleton(app: Application) -> Application:
    """L'``Application`` con ``FakeResource`` registrata come ``app_singleton``."""
    app.register(FakeResource, scope="app_singleton")
    return app


async def _avvia(
    app: Application, risposta_shutdown: str, middleware_kwargs: dict[str, Any] | None = None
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
    middleware = RemigeMiddleware(app_interna, application=app, **(middleware_kwargs or {}))

    # Crea l'app_singleton come farebbe una richiesta durante la vita del server.
    with app.scope():
        app.resolve(FakeResource)
    await middleware({"type": "lifespan"}, receive, inviati)

    assert richieste_scope == [False]  # il lifespan non apre uno scope
    return inviati


async def test_shutdown_completo_chiude_gli_app_singleton(app_singleton: Application) -> None:
    inviati = await _avvia(app_singleton, "lifespan.shutdown.complete")

    assert FakeResource.closed == [1]
    assert [m["type"] for m in inviati.messaggi] == [
        "lifespan.startup.complete",
        "lifespan.shutdown.complete",
    ]


async def test_shutdown_fallito_chiude_comunque_gli_app_singleton(app_singleton: Application) -> None:
    await _avvia(app_singleton, "lifespan.shutdown.failed")

    assert FakeResource.closed == [1]


async def test_shutdown_disattivato_non_chiude_gli_app_singleton(app_singleton: Application) -> None:
    await _avvia(app_singleton, "lifespan.shutdown.complete", {"shutdown_on_lifespan": False})

    assert FakeResource.closed == []
