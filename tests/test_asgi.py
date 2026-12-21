"""Tests for :class:`remige.asgi.RemigeMiddleware`, without a web framework.

The "ASGI applications" below are plain coroutines: they are enough to check
that every request has its own scope, that ``scoped`` resources are closed at
the end of the request, and that the lifespan closes the ``app_singleton`` services.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from remige import Application, NoActiveScopeError
from remige.asgi import RemigeMiddleware, _ASGIScope, _Message, _Receive, _Send
from remige.container import get_active_scope

from .helpers import FakeResource


async def _empty_receive() -> _Message:
    return {"type": "http.request", "body": b"", "more_body": False}


class _Collector:
    """A fake ``send`` that stores the messages sent."""

    def __init__(self) -> None:
        self.messages: list[_Message] = []

    async def __call__(self, message: _Message) -> None:
        self.messages.append(message)


def _http(path: str = "/") -> _ASGIScope:
    return {"type": "http", "method": "GET", "path": path}


# --- HTTP and WebSocket requests ---------------------------------------------------------------


@pytest.fixture
def app_scoped(app: Application) -> Application:
    """The ``Application`` with ``FakeResource`` registered as ``scoped``."""
    app.register(FakeResource, scope="scoped")
    return app


async def test_every_request_has_a_scope_and_resources_closed_at_the_end(
    app_scoped: Application,
) -> None:
    seen: list[tuple[int, int]] = []

    async def endpoint(asgi_scope: _ASGIScope, receive: _Receive, send: _Send) -> None:
        first = get_active_scope().resolve(FakeResource)
        second = get_active_scope().resolve(FakeResource)
        seen.append((first.uid, second.uid))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = RemigeMiddleware(endpoint, application=app_scoped)

    await middleware(_http(), _empty_receive, _Collector())
    await middleware(_http(), _empty_receive, _Collector())

    assert seen == [(1, 1), (2, 2)]  # same instance within a request, a new one between requests
    assert FakeResource.closed == [1, 2]


async def test_concurrent_requests_have_isolated_scopes(app_scoped: Application) -> None:
    barrier = asyncio.Barrier(2)
    results: dict[str, int] = {}

    async def endpoint(asgi_scope: _ASGIScope, receive: _Receive, send: _Send) -> None:
        mine = get_active_scope().resolve(FakeResource)
        await barrier.wait()  # both requests are "inside" at the same moment
        results[asgi_scope["path"]] = get_active_scope().resolve(FakeResource).uid
        assert mine.uid == results[asgi_scope["path"]]

    middleware = RemigeMiddleware(endpoint, application=app_scoped)

    await asyncio.gather(
        middleware(_http("/a"), _empty_receive, _Collector()),
        middleware(_http("/b"), _empty_receive, _Collector()),
    )

    assert len(set(results.values())) == 2
    assert sorted(FakeResource.closed) == [1, 2]


async def test_an_exception_in_the_endpoint_still_closes_the_scope(app_scoped: Application) -> None:
    async def endpoint(asgi_scope: _ASGIScope, receive: _Receive, send: _Send) -> None:
        get_active_scope().resolve(FakeResource)
        raise RuntimeError("error in the endpoint")

    middleware = RemigeMiddleware(endpoint, application=app_scoped)

    with pytest.raises(RuntimeError, match="error in the endpoint"):
        await middleware(_http(), _empty_receive, _Collector())
    assert FakeResource.closed == [1]


async def test_a_websocket_has_one_scope_for_the_whole_connection(app_scoped: Application) -> None:
    uid: list[int] = []

    async def endpoint(asgi_scope: _ASGIScope, receive: _Receive, send: _Send) -> None:
        uid.append(get_active_scope().resolve(FakeResource).uid)
        await asyncio.sleep(0)
        uid.append(get_active_scope().resolve(FakeResource).uid)

    middleware = RemigeMiddleware(endpoint, application=app_scoped)
    await middleware({"type": "websocket", "path": "/ws"}, _empty_receive, _Collector())

    assert uid == [1, 1]
    assert FakeResource.closed == [1]


# --- lifespan ----------------------------------------------------------------------------------


@pytest.fixture
def app_singleton(app: Application) -> Application:
    """The ``Application`` with ``FakeResource`` registered as ``app_singleton``."""
    app.register(FakeResource, scope="app_singleton")
    return app


async def _run_server(
    app: Application, shutdown_reply: str, middleware_kwargs: dict[str, Any] | None = None
) -> _Collector:
    """Simulates server startup and shutdown; the inner app replies with ``shutdown_reply``."""
    scope_active: list[bool] = []

    async def inner_app(asgi_scope: _ASGIScope, receive: _Receive, send: _Send) -> None:
        try:
            get_active_scope()
            scope_active.append(True)
        except NoActiveScopeError:
            scope_active.append(False)
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await send({"type": shutdown_reply})
                return

    server_messages: list[_Message] = [{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}]

    async def receive() -> _Message:
        return server_messages.pop(0)

    sent = _Collector()
    middleware = RemigeMiddleware(inner_app, application=app, **(middleware_kwargs or {}))

    # Create the app_singleton as a request would during the server's life.
    with app.scope():
        app.resolve(FakeResource)
    await middleware({"type": "lifespan"}, receive, sent)

    assert scope_active == [False]  # the lifespan does not open a scope
    return sent


async def test_complete_shutdown_closes_the_app_singletons(app_singleton: Application) -> None:
    sent = await _run_server(app_singleton, "lifespan.shutdown.complete")

    assert FakeResource.closed == [1]
    assert [m["type"] for m in sent.messages] == [
        "lifespan.startup.complete",
        "lifespan.shutdown.complete",
    ]


async def test_failed_shutdown_still_closes_the_app_singletons(app_singleton: Application) -> None:
    await _run_server(app_singleton, "lifespan.shutdown.failed")

    assert FakeResource.closed == [1]


async def test_disabled_shutdown_does_not_close_the_app_singletons(app_singleton: Application) -> None:
    await _run_server(app_singleton, "lifespan.shutdown.complete", {"shutdown_on_lifespan": False})

    assert FakeResource.closed == []
