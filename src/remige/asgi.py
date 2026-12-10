"""Integrazione ASGI: uno scope Remige per ogni richiesta HTTP o connessione WebSocket.

:class:`RemigeMiddleware` avvolge qualsiasi applicazione ASGI (FastAPI, Starlette,
Litestar, Quart, ...) senza dipendere da nessuna di esse. Per ogni richiesta apre
uno scope isolato, quindi dentro gli endpoint e nei servizi che chiamano
``@inject``/``@with_db`` funzionano come in :meth:`Application.run_in_context`.

Esempio con FastAPI::

    from fastapi import FastAPI
    from remige.http import RemigeMiddleware

    api = FastAPI()
    api.add_middleware(RemigeMiddleware, application=app)

Attenzione al nome: in ASGI anche il dizionario della richiesta si chiama
"scope". Qui lo chiamiamo ``asgi_scope`` per non confonderlo con lo
:class:`~remige.container.Scope` di Remige.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, MutableMapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..application import Application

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
