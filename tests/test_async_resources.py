"""Resources with asynchronous methods (asyncpg, SQLAlchemy's AsyncSession, Motor, redis.asyncio).

``commit``/``rollback``/``close`` are coroutines: Remige must await them in async
contexts and, in synchronous ones, report it instead of silently losing them.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from remige import Application, AsyncResourceError, transactional
from remige.asgi import RemigeMiddleware, _ASGIScope, _Message, _Receive, _Send
from remige.container import get_active_scope

from .helpers import BrokenClose, NoClose


class FakeAsyncConnection:
    """A fake asynchronous connection: every life-cycle method is a coroutine."""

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
    """A client with an asynchronous ``aclose()`` and a deprecated ``close()`` (redis.asyncio style)."""

    def __init__(self) -> None:
        self.closed_with: str | None = None

    async def aclose(self) -> None:
        self.closed_with = "aclose"

    def close(self) -> None:
        self.closed_with = "close"


class AsyncService:
    """A service with an async connection: its ``@transactional`` methods are ``async def``."""

    def __init__(self, db: FakeAsyncConnection) -> None:
        self.db = db

    @transactional(FakeAsyncConnection)
    async def save(self) -> FakeAsyncConnection:
        await asyncio.sleep(0)
        return self.db

    @transactional(FakeAsyncConnection)
    async def explode(self) -> None:
        raise ValueError("boom")

    @transactional(FakeAsyncConnection)
    def synchronous(self) -> None:
        raise AssertionError("must not run")


def _remige_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """The WARNING-or-higher records emitted by the ``remige`` logger (or one of its children)."""
    return [
        r
        for r in caplog.records
        if (r.name == "remige" or r.name.startswith("remige.")) and r.levelno >= logging.WARNING
    ]


# --- @transactional with asynchronous connections -----------------------------------------------


@pytest.fixture
def app_async(app: Application) -> Application:
    """The ``Application`` with ``FakeAsyncConnection`` registered as ``scoped``."""
    app.scoped(FakeAsyncConnection)
    return app


async def test_async_commit_is_awaited(app_async: Application) -> None:
    async def scenario() -> FakeAsyncConnection:
        return await app_async.resolve(AsyncService).save()

    conn = await app_async.run_in_context_async(scenario)

    assert (conn.commits, conn.rollbacks) == (1, 0)


async def test_async_rollback_is_awaited(app_async: Application) -> None:
    async def scenario() -> FakeAsyncConnection:
        service = app_async.resolve(AsyncService)
        with pytest.raises(ValueError, match="boom"):
            await service.explode()
        return service.db

    conn = await app_async.run_in_context_async(scenario)

    assert (conn.commits, conn.rollbacks) == (0, 1)


@pytest.mark.filterwarnings("error")  # no "coroutine was never awaited"
def test_async_connection_in_sync_method_raises_a_clear_error(
    app_async: Application, caplog: pytest.LogCaptureFixture
) -> None:
    # Stays synchronous: it checks exactly the case of an async connection in a sync context.
    with (
        caplog.at_level(logging.WARNING, logger="remige"),
        pytest.raises(
            AsyncResourceError,
            match="'FakeAsyncConnection' is asynchronous: `AsyncService.synchronous` must be",
        ),
    ):
        with app_async.scope():
            app_async.resolve(AsyncService).synchronous()  # never runs: no work without a commit
    assert _remige_warnings(caplog)


# --- closing asynchronous resources -------------------------------------------------------------


async def test_scope_async_awaits_async_close(app: Application) -> None:
    app.register(FakeAsyncConnection, scope="scoped")

    async with app.scope_async():
        conn: FakeAsyncConnection = get_active_scope().resolve(FakeAsyncConnection)

    assert conn.is_closed


async def test_scope_async_prefers_aclose(app: Application) -> None:
    app.register(FakeAcloseClient, scope="scoped")

    async with app.scope_async():
        client: FakeAcloseClient = get_active_scope().resolve(FakeAcloseClient)

    assert client.closed_with == "aclose"


@pytest.mark.filterwarnings("error")  # no "coroutine was never awaited"
def test_sync_scope_with_async_close_logs_a_warning_without_runtimewarning(
    app: Application, caplog: pytest.LogCaptureFixture
) -> None:
    # Stays synchronous: a sync scope cannot await the asynchronous close().
    app.register(FakeAsyncConnection, scope="scoped")

    with caplog.at_level(logging.WARNING, logger="remige"), app.scope():
        conn: FakeAsyncConnection = app.resolve(FakeAsyncConnection)

    assert not conn.is_closed
    warning = _remige_warnings(caplog)
    assert warning
    assert "scope_async" in warning[0].getMessage()


async def test_shutdown_async_closes_async_app_singletons(app: Application) -> None:
    app.register(FakeAsyncConnection, scope="app_singleton")
    pool: FakeAsyncConnection = app.resolve(FakeAsyncConnection)

    await app.shutdown_async()

    assert pool.is_closed


async def test_middleware_lifespan_closes_async_app_singletons(app: Application) -> None:
    app.register(FakeAsyncConnection, scope="app_singleton")
    pool: FakeAsyncConnection = app.resolve(FakeAsyncConnection)

    async def inner_app(asgi_scope: _ASGIScope, receive: _Receive, send: _Send) -> None:
        await receive()
        await send({"type": "lifespan.shutdown.complete"})

    async def receive() -> _Message:
        return {"type": "lifespan.shutdown"}

    async def send(message: _Message) -> None:
        pass

    middleware = RemigeMiddleware(inner_app, application=app)
    await middleware({"type": "lifespan"}, receive, send)

    assert pool.is_closed


async def test_scope_async_with_a_service_without_close(app: Application) -> None:
    app.scoped(NoClose)

    async with app.scope_async():
        app.resolve(NoClose)


async def test_scope_async_with_a_failing_close(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    app.scoped(BrokenClose)

    with caplog.at_level(logging.WARNING, logger="remige"):
        async with app.scope_async():
            app.resolve(BrokenClose)

    warning = _remige_warnings(caplog)
    assert warning
    assert "error closing the service" in warning[0].getMessage()
    assert warning[0].__dict__["event.name"] == "remige.service.close_failed"
