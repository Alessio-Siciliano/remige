"""Integrazione ASGI: uno scope Remige per ogni richiesta HTTP o connessione WebSocket.

:class:`RemigeMiddleware` avvolge qualsiasi applicazione ASGI (FastAPI, Starlette,
Litestar, Quart, ...) senza dipendere da nessuna di esse. Per ogni richiesta apre
uno scope isolato: i servizi ``scoped`` (connessioni, sessioni, ...) sono unici per
la richiesta e vengono chiusi alla fine della risposta.

Esempio con FastAPI::

    from fastapi import FastAPI
    from remige.asgi import RemigeMiddleware

    api = FastAPI()
    api.add_middleware(RemigeMiddleware, application=app)

Per i controlli di salute di Kubernetes (``/livez``, ``/readyz``, ``/healthz``) c'è
:func:`health_app`, da montare nella tua app::

    api.mount("/health", health_app(app))

Attenzione al nome: in ASGI anche il dizionario della richiesta si chiama
"scope". Qui lo chiamiamo ``asgi_scope`` per non confonderlo con lo
:class:`~remige.container.Scope` di Remige.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, MutableMapping
from typing import TYPE_CHECKING, Any

from . import _trace

if TYPE_CHECKING:
    from .application import Application

# Tipi ASGI minimi, compatibili con quelli di Starlette (nessuna dipendenza esterna).
ASGIScope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[ASGIScope, Receive, Send], Awaitable[None]]

#: tipi di connessione ASGI per cui si apre uno scope Remige.
SCOPED_CONNECTION_TYPES = frozenset({"http", "websocket"})

# Messaggi con cui l'app interna chiude il lifespan: in entrambi i casi il server si sta
# spegnendo, quindi chiudiamo comunque gli ``app_singleton``.
_SHUTDOWN_MESSAGES = frozenset({"lifespan.shutdown.complete", "lifespan.shutdown.failed"})


class RemigeMiddleware:
    """Middleware ASGI che apre uno scope Remige per ogni richiesta.

    - ``http`` e ``websocket``: la richiesta (o l'intera connessione WebSocket)
      gira dentro ``application.scope_async()``. A fine risposta le risorse
      ``scoped`` vengono chiuse, anche se l'endpoint solleva un'eccezione.
    - ``lifespan``: inoltrato all'applicazione interna. Quando questa chiude lo
      spegnimento del server (``lifespan.shutdown.complete`` o ``.failed``), il
      middleware chiama prima ``application.shutdown_async()``, così gli
      ``app_singleton`` vengono chiusi (anche quelli con chiusura asincrona).

    Args:
        app: l'applicazione ASGI da avvolgere.
        application: l'``Application`` Remige con i servizi registrati.
        shutdown_on_lifespan: se ``False``, non chiude gli ``app_singleton``
            allo spegnimento (utile se lo gestisci tu).
    """

    def __init__(self, app: ASGIApp, application: Application, *, shutdown_on_lifespan: bool = True) -> None:
        self.app = app
        self.application = application
        self.shutdown_on_lifespan = shutdown_on_lifespan

    async def __call__(self, asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
        connection_type = asgi_scope["type"]

        if connection_type in SCOPED_CONNECTION_TYPES:
            # ogni richiesta è un pezzo di storia nel log: continua quella di `traceparent`, se arriva
            with _trace.traced(_trace.from_traceparent(_header(asgi_scope, b"traceparent"))):
                async with self.application.scope_async():
                    await self.app(asgi_scope, receive, send)
            return

        if connection_type == "lifespan" and self.shutdown_on_lifespan:
            await self.app(asgi_scope, receive, self._lifespan_send(send))
            return

        await self.app(asgi_scope, receive, send)

    def _lifespan_send(self, send: Send) -> Send:
        """Avvolge ``send`` per chiudere gli ``app_singleton`` allo spegnimento del server."""

        async def wrapped_send(message: Message) -> None:
            if message["type"] in _SHUTDOWN_MESSAGES:
                await self.application.shutdown_async()
            await send(message)

        return wrapped_send


def _header(asgi_scope: ASGIScope, name: bytes) -> str | None:
    """Il valore dell'intestazione ``name`` (in minuscolo, come in ASGI), o ``None``."""
    for key, value in asgi_scope.get("headers") or []:
        if key == name:
            return bytes(value).decode("latin-1")
    return None


def health_app(application: Application) -> ASGIApp:
    """Un'app ASGI con ``/livez``, ``/readyz`` e ``/healthz``, da montare dove vuoi.

    Con FastAPI o Starlette::

        api.mount("/health", health_app(app))   # /health/livez, /health/readyz, /health/healthz

    Conta solo l'ultimo pezzo del percorso, quindi funziona montata ovunque (anche da sola, come
    app principale di un server). Accetta ``GET`` e ``HEAD``. I controlli girano in un thread,
    senza fermare il ciclo di eventi; ``/livez`` risponde subito, senza controllare niente.

    Raises:
        ConfigError: se manca ``HealthProvider``.
    """
    from .modules.health import health_of
    from .modules.health.http import HealthEndpoints, body

    health = health_of(application)
    endpoints = HealthEndpoints(health, application.config)

    async def app(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
        if asgi_scope["type"] == "lifespan":  # da sola, come app principale: si chiude e basta
            while (await receive())["type"] != "lifespan.shutdown":
                await send({"type": "lifespan.startup.complete"})
            health.drain()
            await send({"type": "lifespan.shutdown.complete"})
            return
        if asgi_scope["type"] != "http":
            return
        method = asgi_scope.get("method", "GET")
        if method not in ("GET", "HEAD"):
            status, content = 405, {"status": "fail", "detail": "solo GET e HEAD"}
        else:
            headers = dict(asgi_scope.get("headers") or [])
            raw = headers.get(b"authorization")
            authorization = raw.decode("latin-1") if raw else None
            path = str(asgi_scope.get("path", ""))
            if path.rstrip("/").endswith("livez"):
                status, content = endpoints.respond(path)
            else:  # i controlli possono bloccare (database, rete): in un thread
                status, content = await asyncio.to_thread(endpoints.respond, path, authorization)
        data = body(content)
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(data)).encode()),
                    (b"cache-control", b"no-store"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": b"" if method == "HEAD" else data})

    return app
