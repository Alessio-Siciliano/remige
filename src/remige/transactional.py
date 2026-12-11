"""``@transactional``: il decoratore che resta, perché aggiunge un *comportamento*.

Le dipendenze si dichiarano nel costruttore. Commit e rollback invece sono un
aspetto trasversale: avvolgono il metodo dall'esterno, ed è il caso in cui un
decoratore serve davvero::

    class UserService:
        def __init__(self, db: Connection, users: UserRepository) -> None:
            self.db = db
            self.users = users

        @transactional(Connection)
        def registra(self, nome: str) -> User:
            return self.users.crea(nome)    # commit a fine metodo, rollback su eccezione

La connessione deve essere registrata come ``scoped``: così il decoratore e il
servizio ricevono la **stessa** istanza, quella della richiesta corrente.

Le transazioni annidate si uniscono a quella esterna: se un metodo
``@transactional`` ne chiama un altro, il commit avviene una volta sola, alla
fine del più esterno.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from typing import Any, TypeVar

from ._lifecycle import call_async, call_sync, has_async_method
from .container import Scope, get_active_scope
from .exceptions import AsyncResourceError, ScopeMismatchError

F = TypeVar("F", bound=Callable[..., Any])


def transactional(connection: Callable[..., Any]) -> Callable[[F], F]:
    """Esegue la funzione in una transazione sulla connessione ``scoped`` indicata.

    - ``commit()`` al termine, ``rollback()`` e rilancio dell'eccezione in caso di errore;
    - ``commit``/``rollback`` sono chiamati solo se la connessione li espone;
    - con driver async decora un ``async def``: i due metodi vengono attesi. Su un ``def``
      con connessione async solleva :class:`~remige.exceptions.AsyncResourceError` prima
      di eseguirlo, invece di perdere il commit in silenzio.

    Args:
        connection: la classe con cui la connessione è registrata nel Container.
    """

    def decorator(func: F) -> F:
        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                scope, conn = _connection(connection)
                if _enter(scope, connection):
                    try:
                        result = await func(*args, **kwargs)
                        await call_async(conn, "commit")
                    except Exception:
                        await call_async(conn, "rollback")
                        scope.discard_after_commit()
                        raise
                    finally:
                        _exit(scope, connection)
                    if not scope.in_transaction:
                        for callback in scope.take_after_commit():
                            outcome = callback()
                            if inspect.isawaitable(outcome):
                                await outcome
                    return result
                try:
                    return await func(*args, **kwargs)
                finally:
                    _exit(scope, connection)

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            scope, conn = _connection(connection)
            if has_async_method(conn, "commit") or has_async_method(conn, "rollback"):
                raise AsyncResourceError(
                    f"La connessione '{connection.__qualname__}' è asincrona: `{func.__qualname__}` "
                    "deve essere una funzione `async def` per poter attendere commit/rollback."
                )
            if _enter(scope, connection):
                try:
                    result = func(*args, **kwargs)
                    call_sync(conn, "commit")
                except Exception:
                    call_sync(conn, "rollback")
                    scope.discard_after_commit()
                    raise
                finally:
                    _exit(scope, connection)
                if not scope.in_transaction:
                    _run_after_commit(scope, func)
                return result
            try:
                return func(*args, **kwargs)
            finally:
                _exit(scope, connection)

        return wrapper  # type: ignore[return-value]

    return decorator


def _run_after_commit(scope: Scope, func: Callable[..., Any]) -> None:
    """Le azioni rimandate a dopo il commit, in un metodo sincrono: non possono essere async."""
    for callback in scope.take_after_commit():
        outcome = callback()
        if inspect.isawaitable(outcome):
            getattr(outcome, "close", lambda: None)()  # non partirà: niente avviso "never awaited"
            raise AsyncResourceError(
                f"Dopo il commit di `{func.__qualname__}` c'è un'azione async (un listener "
                "`async def handle`): il metodo @transactional deve essere `async def`."
            )


def _connection(key: Callable[..., Any]) -> tuple[Scope, Any]:
    """Lo scope attivo e la sua connessione ``scoped`` registrata come ``key``."""
    scope = get_active_scope()
    container = scope.app.container
    if not container.is_registered(key) or container.scope_of(key) != "scoped":
        raise ScopeMismatchError(
            f"@transactional({key.__qualname__}) richiede che '{key.__qualname__}' sia registrato "
            "come scoped: solo così il servizio e la transazione usano la stessa connessione."
        )
    return scope, scope.resolve(key)


def _enter(scope: Scope, key: Callable[..., Any]) -> bool:
    """Apre un livello di transazione; ``True`` se è il più esterno (quello che fa commit)."""
    depth = scope.transaction_depth.get(key, 0)
    scope.transaction_depth[key] = depth + 1
    return depth == 0


def _exit(scope: Scope, key: Callable[..., Any]) -> None:
    depth = scope.transaction_depth[key] - 1
    if depth:
        scope.transaction_depth[key] = depth
    else:
        del scope.transaction_depth[key]
