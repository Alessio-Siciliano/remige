"""Chiamate ai metodi del ciclo di vita delle risorse: ``commit``, ``rollback``, ``close``.

Remige non conosce i driver: chiama questi metodi solo se esistono. Qui si gestisce
la differenza tra driver sincroni (sqlite3, psycopg) e asincroni (asyncpg,
``AsyncSession`` di SQLAlchemy, Motor, ``redis.asyncio``), i cui metodi sono
coroutine e vanno attesi con ``await``.

Regola generale:

- in un contesto ``async`` la coroutine viene attesa;
- in un contesto sincrono non si può attendere: ``commit``/``rollback`` sollevano
  :class:`~remige.exceptions.AsyncResourceError` (meglio un errore che un commit
  perso in silenzio); ``close`` registra un warning, perché il teardown non deve
  mai propagare eccezioni.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable
from typing import Any

from .exceptions import AsyncResourceError

logger = logging.getLogger("remige")


def has_async_method(obj: Any, name: str) -> bool:
    """``True`` se ``obj.name`` è una funzione ``async def``."""
    return inspect.iscoroutinefunction(getattr(obj, name, None))


def call_sync(obj: Any, name: str) -> None:
    """Chiama ``obj.name()`` se esiste. Se restituisce una coroutine, solleva un errore chiaro.

    Raises:
        AsyncResourceError: se il metodo è asincrono e quindi non può essere atteso qui.
    """
    method = getattr(obj, name, None)
    if not callable(method):
        return
    result = method()
    if inspect.isawaitable(result):
        _discard(result)
        raise AsyncResourceError(
            f"`{type(obj).__name__}.{name}()` è asincrono e non può essere atteso in una funzione "
            "sincrona: usa una funzione `async def`."
        )


async def call_async(obj: Any, name: str) -> None:
    """Chiama ``obj.name()`` se esiste, attendendo il risultato se è una coroutine."""
    method = getattr(obj, name, None)
    if not callable(method):
        return
    result = method()
    if inspect.isawaitable(result):
        await result


def close_sync(label: str, instance: Any) -> None:
    """Chiude ``instance`` con ``close()``. Non propaga mai eccezioni.

    Se la chiusura è asincrona non può essere attesa qui: viene registrato un
    warning che indica la versione ``async`` da usare.
    """
    closer = getattr(instance, "close", None)
    if not callable(closer):
        if callable(getattr(instance, "aclose", None)):
            _warn_async_close(label)
        return
    try:
        result = closer()
    except Exception:  # noqa: BLE001 - il teardown non deve mai propagare
        logger.warning(
            "Remige: errore chiudendo il servizio '%s'",
            label,
            exc_info=True,
            extra={"event.name": "remige.service.close_failed", "remige.service.name": label},
        )
        return
    if inspect.isawaitable(result):
        _discard(result)
        _warn_async_close(label)


async def close_async(label: str, instance: Any) -> None:
    """Chiude ``instance`` preferendo ``aclose()`` a ``close()``, attendendo se serve.

    Non propaga mai eccezioni: gli errori vengono registrati come warning.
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
    except Exception:  # noqa: BLE001 - il teardown non deve mai propagare
        logger.warning(
            "Remige: errore chiudendo il servizio '%s'",
            label,
            exc_info=True,
            extra={"event.name": "remige.service.close_failed", "remige.service.name": label},
        )


def _warn_async_close(label: str) -> None:
    logger.warning(
        "Remige: il servizio '%s' ha una chiusura asincrona e non è stato chiuso. "
        "Usa `app.scope_async()` / `app.run_in_context_async()` per i servizi scoped "
        "e `await app.shutdown_async()` per gli app_singleton.",
        label,
        extra={"event.name": "remige.service.not_closed", "remige.service.name": label},
    )


def _discard(awaitable: Awaitable[Any]) -> None:
    """Scarta una coroutine mai attesa, evitando il ``RuntimeWarning: never awaited``."""
    if inspect.iscoroutine(awaitable):
        awaitable.close()
