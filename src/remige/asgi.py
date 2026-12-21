"""ASGI integration: a Remige scope for every HTTP request or WebSocket connection.

:class:`RemigeMiddleware` wraps any ASGI application (FastAPI, Starlette,
Litestar, Quart, ...) without depending on any of them. For every request it opens
an isolated scope: ``scoped`` services (connections, sessions, ...) are unique to
the request and are closed at the end of the response.

Example with FastAPI::

    from fastapi import FastAPI
    from remige.asgi import RemigeMiddleware

    api = FastAPI()
    api.add_middleware(RemigeMiddleware, application=app)

For Kubernetes health checks (``/livez``, ``/readyz``, ``/healthz``) there is
:func:`health_app`, to mount in your app::

    api.mount("/health", health_app(app))

Mind the name: in ASGI the request dictionary is also called "scope". Here we
call it ``asgi_scope`` so it is not confused with Remige's
:class:`~remige.container.Scope`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, MutableMapping
from typing import TYPE_CHECKING, Any

from . import _trace

if TYPE_CHECKING:
    from .application import Application

__all__ = ["RemigeMiddleware", "health_app"]

# Minimal ASGI types, compatible with Starlette's (no external dependency).
_ASGIScope = MutableMapping[str, Any]
_Message = MutableMapping[str, Any]
_Receive = Callable[[], Awaitable[_Message]]
_Send = Callable[[_Message], Awaitable[None]]
_ASGIApp = Callable[[_ASGIScope, _Receive, _Send], Awaitable[None]]

#: the ASGI connection types for which a Remige scope is opened.
_SCOPED_CONNECTION_TYPES = frozenset({"http", "websocket"})

# Messages with which the inner app ends the lifespan: in both cases the server is shutting
# down, so we close the ``app_singleton`` services anyway.
_SHUTDOWN_MESSAGES = frozenset({"lifespan.shutdown.complete", "lifespan.shutdown.failed"})


class RemigeMiddleware:
    """ASGI middleware that opens a Remige scope for every request.

    - ``http`` and ``websocket``: the request (or the whole WebSocket connection)
      runs inside ``application.scope_async()``. At the end of the response the
      ``scoped`` resources are closed, even if the endpoint raises an exception.
    - ``lifespan``: forwarded to the inner application. When it completes the
      server shutdown (``lifespan.shutdown.complete`` or ``.failed``), the
      middleware first calls ``application.shutdown_async()``, so the
      ``app_singleton`` services are closed (including those with an asynchronous close).

    Args:
        app: the ASGI application to wrap.
        application: the Remige ``Application`` with the registered services.
        shutdown_on_lifespan: if ``False``, the ``app_singleton`` services are not
            closed on shutdown (useful if you handle it yourself).
    """

    def __init__(self, app: _ASGIApp, application: Application, *, shutdown_on_lifespan: bool = True) -> None:
        self.app = app
        self.application = application
        self.shutdown_on_lifespan = shutdown_on_lifespan

    async def __call__(self, asgi_scope: _ASGIScope, receive: _Receive, send: _Send) -> None:
        connection_type = asgi_scope["type"]

        if connection_type in _SCOPED_CONNECTION_TYPES:
            # every request is a piece of a story in the log: it continues the `traceparent` one, if any
            with _trace.traced(_trace.from_traceparent(_header(asgi_scope, b"traceparent"))):
                async with self.application.scope_async():
                    await self.app(asgi_scope, receive, send)
            return

        if connection_type == "lifespan" and self.shutdown_on_lifespan:
            await self.app(asgi_scope, receive, self._lifespan_send(send))
            return

        await self.app(asgi_scope, receive, send)

    def _lifespan_send(self, send: _Send) -> _Send:
        """Wraps ``send`` to close the ``app_singleton`` services when the server shuts down."""

        async def wrapped_send(message: _Message) -> None:
            if message["type"] in _SHUTDOWN_MESSAGES:
                await self.application.shutdown_async()
            await send(message)

        return wrapped_send


def _header(asgi_scope: _ASGIScope, name: bytes) -> str | None:
    """The value of the ``name`` header (lowercase, as in ASGI), or ``None``."""
    for key, value in asgi_scope.get("headers") or []:
        if key == name:
            return bytes(value).decode("latin-1")
    return None


def health_app(application: Application) -> _ASGIApp:
    """An ASGI app with ``/livez``, ``/readyz`` and ``/healthz``, to mount wherever you like.

    With FastAPI or Starlette::

        api.mount("/health", health_app(app))   # /health/livez, /health/readyz, /health/healthz

    Only the last part of the path counts, so it works mounted anywhere (even on its own, as
    a server's main app). It accepts ``GET`` and ``HEAD``. The checks run in a thread,
    without blocking the event loop; ``/livez`` answers at once, without checking anything.

    Raises:
        ConfigError: if ``HealthProvider`` is missing.
    """
    from .modules.health import health_of
    from .modules.health.http import HealthEndpoints, body

    health = health_of(application)
    endpoints = HealthEndpoints(health, application.config)

    async def app(asgi_scope: _ASGIScope, receive: _Receive, send: _Send) -> None:
        if asgi_scope["type"] == "lifespan":  # on its own, as the main app: just shut down
            while (await receive())["type"] != "lifespan.shutdown":
                await send({"type": "lifespan.startup.complete"})
            health.drain()
            await send({"type": "lifespan.shutdown.complete"})
            return
        if asgi_scope["type"] != "http":
            return
        method = asgi_scope.get("method", "GET")
        if method not in ("GET", "HEAD"):
            status, content = 405, {"status": "fail", "detail": "only GET and HEAD"}
        else:
            headers = dict(asgi_scope.get("headers") or [])
            raw = headers.get(b"authorization")
            authorization = raw.decode("latin-1") if raw else None
            path = str(asgi_scope.get("path", ""))
            if path.rstrip("/").endswith("livez"):
                status, content = endpoints.respond(path)
            else:  # the checks may block (database, network): in a thread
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
