"""Risorse con metodi asincroni (asyncpg, AsyncSession di SQLAlchemy, Motor, redis.asyncio).

``commit``/``rollback``/``close`` sono coroutine: Remige deve attenderle nei
contesti async e, in quelli sincroni, segnalarlo invece di perderle in silenzio.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from remige import Application, AsyncResourceError, get_active_scope, transactional
from remige.asgi import ASGIScope, Message, Receive, RemigeMiddleware, Send

from .helpers import ChiusuraRotta, SenzaChiusura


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


class ServizioAsync:
    """Servizio con connessione async: i metodi ``@transactional`` sono ``async def``."""

    def __init__(self, db: FakeAsyncConnection) -> None:
        self.db = db

    @transactional(FakeAsyncConnection)
    async def salva(self) -> FakeAsyncConnection:
        await asyncio.sleep(0)
        return self.db

    @transactional(FakeAsyncConnection)
    async def esplode(self) -> None:
        raise ValueError("errore")

    @transactional(FakeAsyncConnection)
    def sincrono(self) -> None:
        raise AssertionError("non deve essere eseguito")


def _warning_di_remige(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """I record di livello WARNING o superiore emessi dal logger ``remige`` (o da un suo figlio)."""
    return [
        r
        for r in caplog.records
        if (r.name == "remige" or r.name.startswith("remige.")) and r.levelno >= logging.WARNING
    ]


# --- @transactional con connessioni asincrone ---------------------------------------------------


@pytest.fixture
def app_async(app: Application) -> Application:
    """L'``Application`` con ``FakeAsyncConnection`` registrata come ``scoped``."""
    app.scoped(FakeAsyncConnection)
    return app


async def test_commit_asincrono_viene_atteso(app_async: Application) -> None:
    async def scenario() -> FakeAsyncConnection:
        return await app_async.resolve(ServizioAsync).salva()

    conn = await app_async.run_in_context_async(scenario)

    assert (conn.commits, conn.rollbacks) == (1, 0)


async def test_rollback_asincrono_viene_atteso(app_async: Application) -> None:
    async def scenario() -> FakeAsyncConnection:
        servizio = app_async.resolve(ServizioAsync)
        with pytest.raises(ValueError, match="errore"):
            await servizio.esplode()
        return servizio.db

    conn = await app_async.run_in_context_async(scenario)

    assert (conn.commits, conn.rollbacks) == (0, 1)


@pytest.mark.filterwarnings("error")  # nessun "coroutine was never awaited"
def test_connessione_async_in_metodo_sync_solleva_errore_chiaro(
    app_async: Application, caplog: pytest.LogCaptureFixture
) -> None:
    # Resta sincrono: verifica proprio il caso di una connessione async in un contesto sync.
    with caplog.at_level(logging.WARNING, logger="remige"), pytest.raises(AsyncResourceError):
        with app_async.scope():
            app_async.resolve(ServizioAsync).sincrono()  # non parte: niente lavoro senza commit
    assert _warning_di_remige(caplog)


# --- chiusura delle risorse asincrone -----------------------------------------------------------


async def test_scope_async_attende_close_asincrono(app: Application) -> None:
    app.register(FakeAsyncConnection, scope="scoped")

    async with app.scope_async():
        conn: FakeAsyncConnection = get_active_scope().resolve(FakeAsyncConnection)

    assert conn.is_closed


async def test_scope_async_preferisce_aclose(app: Application) -> None:
    app.register(FakeAcloseClient, scope="scoped")

    async with app.scope_async():
        client: FakeAcloseClient = get_active_scope().resolve(FakeAcloseClient)

    assert client.closed_with == "aclose"


@pytest.mark.filterwarnings("error")  # nessun "coroutine was never awaited"
def test_scope_sync_con_close_asincrono_registra_warning_senza_runtimewarning(
    app: Application, caplog: pytest.LogCaptureFixture
) -> None:
    # Resta sincrono: uno scope sync non può attendere il close() asincrono.
    app.register(FakeAsyncConnection, scope="scoped")

    with caplog.at_level(logging.WARNING, logger="remige"), app.scope():
        conn: FakeAsyncConnection = app.resolve(FakeAsyncConnection)

    assert not conn.is_closed
    warning = _warning_di_remige(caplog)
    assert warning
    assert "scope_async" in warning[0].getMessage()


async def test_shutdown_async_chiude_gli_app_singleton_asincroni(app: Application) -> None:
    app.register(FakeAsyncConnection, scope="app_singleton")
    pool: FakeAsyncConnection = app.resolve(FakeAsyncConnection)

    await app.shutdown_async()

    assert pool.is_closed


async def test_lifespan_del_middleware_chiude_gli_app_singleton_asincroni(app: Application) -> None:
    app.register(FakeAsyncConnection, scope="app_singleton")
    pool: FakeAsyncConnection = app.resolve(FakeAsyncConnection)

    async def app_interna(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
        await receive()
        await send({"type": "lifespan.shutdown.complete"})

    async def receive() -> Message:
        return {"type": "lifespan.shutdown"}

    async def send(message: Message) -> None:
        pass

    middleware = RemigeMiddleware(app_interna, application=app)
    await middleware({"type": "lifespan"}, receive, send)

    assert pool.is_closed


async def test_scope_async_con_servizio_senza_close(app: Application) -> None:
    app.scoped(SenzaChiusura)

    async with app.scope_async():
        app.resolve(SenzaChiusura)


async def test_scope_async_con_close_che_fallisce(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    app.scoped(ChiusuraRotta)

    with caplog.at_level(logging.WARNING, logger="remige"):
        async with app.scope_async():
            app.resolve(ChiusuraRotta)

    warning = _warning_di_remige(caplog)
    assert warning
    assert "errore chiudendo" in warning[0].getMessage()
    assert warning[0].__dict__["event.name"] == "remige.service.close_failed"
