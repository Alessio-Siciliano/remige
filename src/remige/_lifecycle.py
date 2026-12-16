"""Calls to the resource life-cycle methods: ``commit``, ``rollback``, ``close``.

Remige does not know the drivers: it calls these methods only if they exist. This is
where the difference between synchronous drivers (sqlite3, psycopg) and asynchronous
ones (asyncpg, SQLAlchemy's ``AsyncSession``, Motor, ``redis.asyncio``) is handled:
the latter's methods are coroutines and must be awaited.

General rule:

- in an ``async`` context the coroutine is awaited;
- in a synchronous context it cannot be awaited: ``commit``/``rollback`` raise
  :class:`~remige.exceptions.AsyncResourceError` (better an error than a commit
  silently lost); ``close`` logs a warning, because teardown must never
  propagate exceptions.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable
from typing import Any

from .exceptions import AsyncResourceError

logger = logging.getLogger("remige")


def has_async_method(obj: Any, name: str) -> bool:
    """``True`` if ``obj.name`` is an ``async def`` function."""
    return inspect.iscoroutinefunction(getattr(obj, name, None))


def call_sync(obj: Any, name: str) -> None:
    """Calls ``obj.name()`` if it exists. If it returns a coroutine, raises a clear error.

    Raises:
        AsyncResourceError: if the method is asynchronous and so cannot be awaited here.
    """
    method = getattr(obj, name, None)
    if not callable(method):
        return
    result = method()
    if inspect.isawaitable(result):
        _discard(result)
        raise AsyncResourceError(
            f"`{type(obj).__name__}.{name}()` is asynchronous and cannot be awaited in a synchronous "
            "function: use an `async def` function."
        )


async def call_async(obj: Any, name: str) -> None:
    """Calls ``obj.name()`` if it exists, awaiting the result if it is a coroutine."""
    method = getattr(obj, name, None)
    if not callable(method):
        return
    result = method()
    if inspect.isawaitable(result):
        await result


def close_sync(label: str, instance: Any) -> None:
    """Closes ``instance`` with ``close()``. Never propagates exceptions.

    If the close is asynchronous it cannot be awaited here: a warning is logged
    that points to the ``async`` version to use.
    """
    closer = getattr(instance, "close", None)
    if not callable(closer):
        if callable(getattr(instance, "aclose", None)):
            _warn_async_close(label)
        return
    try:
        result = closer()
    except Exception:  # noqa: BLE001 - teardown must never propagate
        logger.warning(
            "Remige: error closing the service '%s'",
            label,
            exc_info=True,
            extra={"event.name": "remige.service.close_failed", "remige.service.name": label},
        )
        return
    if inspect.isawaitable(result):
        _discard(result)
        _warn_async_close(label)


async def close_async(label: str, instance: Any) -> None:
    """Closes ``instance``, preferring ``aclose()`` to ``close()``, awaiting if needed.

    Never propagates exceptions: errors are logged as warnings.
    """
    closer = getattr(instance, "aclose", None)
    if not callable(closer):
        closer = getattr(instance, "close", None)
    if not callable(closer):
        return
    try:
        result = closer()
        if inspect.isawaitable(result):
            await result
    except Exception:  # noqa: BLE001 - teardown must never propagate
        logger.warning(
            "Remige: error closing the service '%s'",
            label,
            exc_info=True,
            extra={"event.name": "remige.service.close_failed", "remige.service.name": label},
        )


def _warn_async_close(label: str) -> None:
    logger.warning(
        "Remige: the service '%s' has an asynchronous close and was not closed. "
        "Use `app.scope_async()` / `app.run_in_context_async()` for scoped services "
        "and `await app.shutdown_async()` for app_singleton ones.",
        label,
        extra={"event.name": "remige.service.not_closed", "remige.service.name": label},
    )


def _discard(awaitable: Awaitable[Any]) -> None:
    """Discards a coroutine that was never awaited, avoiding ``RuntimeWarning: never awaited``."""
    if inspect.iscoroutine(awaitable):
        awaitable.close()
