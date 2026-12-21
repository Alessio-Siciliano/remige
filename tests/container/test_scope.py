"""Tests for the three lifetimes (scopes), teardown and isolation between concurrent contexts.

The test that matters: two async tasks (and two threads) are forced by a barrier to be
*at the same time* inside their own scope. Each must see its own ``scoped`` instance, never
the other's: that is the race condition a global Singleton would bring in, and that Remige
avoids with ``contextvars``.
"""

from __future__ import annotations

import asyncio
import logging
import threading

import pytest

from remige import Application, NoActiveScopeError, resolve
from remige.container import get_active_app, get_active_scope

from ..helpers import BrokenClose, FakeResource, NoClose, OnlyAclose


class Connection(FakeResource):
    """``scoped`` resource."""


class Cache(FakeResource):
    """``app_singleton`` resource."""


class Dto(FakeResource):
    """``transient`` resource."""


@pytest.fixture
def app(app: Application) -> Application:
    """The shared empty ``Application``, with one resource for each lifetime."""
    app.scoped(Connection)
    app.singleton(Cache)
    app.transient(Dto)
    return app


def test_transient_always_creates_a_new_instance(app: Application) -> None:
    with app.scope():
        a = app.resolve(Dto)
        b = app.resolve(Dto)
    assert a is not b
    assert a.uid != b.uid


def test_scoped_is_unique_within_the_same_scope(app: Application) -> None:
    with app.scope():
        a = app.resolve(Connection)
        b = app.resolve(Connection)
        assert a is b


def test_scoped_differs_between_scopes(app: Application) -> None:
    with app.scope():
        a = app.resolve(Connection)
    with app.scope():
        b = app.resolve(Connection)
    assert a is not b


def test_app_singleton_is_shared_between_scopes(app: Application) -> None:
    with app.scope():
        a = app.resolve(Cache)
    with app.scope():
        b = app.resolve(Cache)
    assert a is b


def test_scoped_is_closed_at_the_end_of_the_scope(app: Application) -> None:
    with app.scope():
        conn = app.resolve(Connection)
        assert not conn.is_closed
    assert conn.is_closed
    assert conn.uid in FakeResource.closed


def test_app_singleton_closed_at_shutdown_not_at_end_of_scope(app: Application) -> None:
    with app.scope():
        cache = app.resolve(Cache)
    assert not cache.is_closed  # outlives the scope
    app.shutdown()
    assert cache.is_closed


def test_instance_is_not_closed_at_shutdown(app: Application) -> None:
    external = Cache()
    app.instance(Cache, external)
    assert app.resolve(Cache) is external
    app.shutdown()
    assert not external.is_closed  # whoever created it owns it


def test_scoped_outside_a_scope_raises(app: Application) -> None:
    with pytest.raises(NoActiveScopeError):
        app.resolve(Connection)


def test_resolve_and_get_active_app_inside_a_scope(app: Application) -> None:
    with app.scope():
        assert isinstance(resolve(Connection), Connection)
        assert get_active_app() is app


def test_get_active_app_outside_a_scope() -> None:
    with pytest.raises(NoActiveScopeError):
        get_active_app()


def test_service_without_close(app: Application) -> None:
    app.scoped(NoClose)
    with app.scope():
        app.resolve(NoClose)


def test_only_aclose_logs_a_warning(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    app.scoped(OnlyAclose)
    with caplog.at_level(logging.WARNING, logger="remige"), app.scope():
        service = app.resolve(OnlyAclose)
    assert not service.closed
    warnings = [r for r in caplog.records if r.name.startswith("remige") and r.levelno >= logging.WARNING]
    assert warnings
    assert "asynchronous close" in warnings[0].getMessage()
    assert warnings[0].__dict__["event.name"] == "remige.service.not_closed"
    assert warnings[0].__dict__["remige.service.name"] == warnings[0].args[0]  # type: ignore[index]


def test_failing_close_does_not_stop_the_scope(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    app.scoped(BrokenClose)
    with caplog.at_level(logging.WARNING, logger="remige"), app.scope():
        app.resolve(BrokenClose)
    warnings = [r for r in caplog.records if r.name.startswith("remige") and r.levelno >= logging.WARNING]
    assert warnings
    assert "error closing" in warnings[0].getMessage()
    assert warnings[0].__dict__["event.name"] == "remige.service.close_failed"
    assert warnings[0].__dict__["remige.service.name"] == warnings[0].args[0]  # type: ignore[index]


@pytest.fixture
def concurrent_app(app: Application) -> Application:
    """The shared empty ``Application``, with ``FakeResource`` registered as ``scoped``."""
    app.register(FakeResource, scope="scoped")
    return app


async def test_two_concurrent_tasks_have_isolated_scopes(concurrent_app: Application) -> None:
    barrier = asyncio.Barrier(2)
    results: dict[str, tuple[int, int]] = {}

    async def work(key: str) -> None:
        async def job() -> None:
            first = get_active_scope().resolve(FakeResource)
            # Force both tasks to be inside their own scope at the same time.
            await barrier.wait()
            second = get_active_scope().resolve(FakeResource)
            results[key] = (first.uid, second.uid)

        await concurrent_app.run_in_context_async(job)

    # gather wraps each coroutine in a task, with its own copy of the context
    await asyncio.gather(work("A"), work("B"))

    # Within the same scope: same instance (same uid).
    assert results["A"][0] == results["A"][1]
    assert results["B"][0] == results["B"][1]
    # Across concurrent scopes: different instances -> no leaking.
    assert results["A"][0] != results["B"][0]
    # Both connections were closed at the end of their scope.
    assert len(FakeResource.closed) == 2


def test_two_concurrent_threads_have_isolated_scopes(concurrent_app: Application) -> None:
    barrier = threading.Barrier(2)
    results: dict[str, tuple[FakeResource, FakeResource]] = {}

    def work(key: str) -> None:
        def job() -> None:
            first = get_active_scope().resolve(FakeResource)
            barrier.wait()
            second = get_active_scope().resolve(FakeResource)
            results[key] = (first, second)

        concurrent_app.run_in_context(job)

    t1 = threading.Thread(target=work, args=("A",))
    t2 = threading.Thread(target=work, args=("B",))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # The checks run in the main thread: a failed assert in a thread does not fail the test.
    assert results["A"][0] is results["A"][1]
    assert results["B"][0] is results["B"][1]
    assert results["A"][0].uid != results["B"][0].uid
    assert len(FakeResource.closed) == 2
