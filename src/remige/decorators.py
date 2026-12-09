"""Decoratori per l'iniezione delle dipendenze e la gestione transazionale.

Tutti i decoratori sono *async-aware*: se applicati a una ``async def``
restituiscono un wrapper asincrono che fa ``await`` della funzione, così la
logica (iniezione, commit/rollback) avvolge davvero l'esecuzione reale e non la
semplice creazione della coroutine.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from typing import Any, TypeVar

from .context import get_active_scope

F = TypeVar("F", bound=Callable[..., Any])


def inject(service_name: str, kwarg_name: str | None = None) -> Callable[[F], F]:
    """Inietta un servizio risolto dal contesto come argomento keyword.

    Args:
        service_name: nome del servizio registrato nel Container.
        kwarg_name: nome dell'argomento da valorizzare (default: ``service_name``).

    Se l'argomento è già stato passato esplicitamente dal chiamante, viene
    rispettato e non sovrascritto (comodo nei test).

    Esempio::

        @inject("mailer")
        def invia_benvenuto(utente, mailer=None):
            mailer.send(utente.email, "Benvenuto!")
    """
    param_name = kwarg_name or service_name

    def decorator(func: F) -> F:
        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                if param_name not in kwargs:
                    kwargs[param_name] = get_active_scope().resolve(service_name)
                return await func(*args, **kwargs)

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if param_name not in kwargs:
                kwargs[param_name] = get_active_scope().resolve(service_name)
            return func(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorator


def with_db(db_key: str = "db", kwarg_name: str = "db") -> Callable[[F], F]:
    """Inietta una connessione (scope ``scoped``) e gestisce la transazione.

    Al termine della funzione fa ``commit()``; se viene sollevata un'eccezione
    fa ``rollback()`` e la ri-propaga. ``commit``/``rollback`` sono chiamati solo
    se la connessione li espone, così il decoratore funziona con sqlite3 come con
    altri driver.

    Args:
        db_key: nome del servizio connessione registrato nel Container.
        kwarg_name: nome dell'argomento in cui iniettare la connessione.
    """

    def decorator(func: F) -> F:
        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                if kwarg_name in kwargs:
                    return await func(*args, **kwargs)
                conn = get_active_scope().resolve(db_key)
                kwargs[kwarg_name] = conn
                try:
                    result = await func(*args, **kwargs)
                    _commit(conn)
                    return result
                except Exception:
                    _rollback(conn)
                    raise

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if kwarg_name in kwargs:
                return func(*args, **kwargs)
            conn = get_active_scope().resolve(db_key)
            kwargs[kwarg_name] = conn
            try:
                result = func(*args, **kwargs)
                _commit(conn)
                return result
            except Exception:
                _rollback(conn)
                raise

        return wrapper  # type: ignore[return-value]

    return decorator


def _commit(conn: Any) -> None:
    commit = getattr(conn, "commit", None)
    if callable(commit):
        commit()


def _rollback(conn: Any) -> None:
    rollback = getattr(conn, "rollback", None)
    if callable(rollback):
        rollback()
