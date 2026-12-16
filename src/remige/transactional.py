"""``@transactional``: the decorator that stays, because it adds a *behaviour*.

Dependencies are declared in the constructor. Commit and rollback, instead, are a
cross-cutting concern: they wrap the method from the outside, which is the case where
a decorator really helps::

    class UserService:
        def __init__(self, db: Connection, users: UserRepository) -> None:
            self.db = db
            self.users = users

        @transactional(Connection)
        def register(self, name: str) -> User:
            return self.users.create(name)    # commit at the end of the method, rollback on exception

The connection must be registered as ``scoped``: that way the decorator and the
service get the **same** instance, the one of the current request.

Nested transactions join the outer one: if a ``@transactional`` method calls
another one, the commit happens only once, at the end of the outermost.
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
    """Runs the function in a transaction on the given ``scoped`` connection.

    - ``commit()`` at the end; ``rollback()`` and the exception re-raised on error;
    - ``commit``/``rollback`` are called only if the connection has them;
    - with async drivers, decorate an ``async def``: both methods are awaited. On a ``def``
      with an async connection it raises :class:`~remige.exceptions.AsyncResourceError`
      before running it, instead of silently losing the commit.

    Args:
        connection: the class the connection is registered with in the Container.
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
                    f"The connection '{connection.__qualname__}' is asynchronous: `{func.__qualname__}` "
                    "must be an `async def` function to await commit/rollback."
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
    """Runs the actions deferred until after the commit, in a synchronous method: they can't be async."""
    for callback in scope.take_after_commit():
        outcome = callback()
        if inspect.isawaitable(outcome):
            getattr(outcome, "close", lambda: None)()  # it will never run: no "never awaited" warning
            raise AsyncResourceError(
                f"After the commit of `{func.__qualname__}` there is an async action (an "
                "`async def handle` listener): the @transactional method must be `async def`."
            )


def _connection(key: Callable[..., Any]) -> tuple[Scope, Any]:
    """The active scope and its ``scoped`` connection registered as ``key``."""
    scope = get_active_scope()
    container = scope.app.container
    if not container.is_registered(key) or container.scope_of(key) != "scoped":
        raise ScopeMismatchError(
            f"@transactional({key.__qualname__}) needs '{key.__qualname__}' to be registered "
            "as scoped: only then do the service and the transaction use the same connection."
        )
    return scope, scope.resolve(key)


def _enter(scope: Scope, key: Callable[..., Any]) -> bool:
    """Opens a transaction level; ``True`` if it is the outermost (the one that commits)."""
    depth = scope.transaction_depth.get(key, 0)
    scope.transaction_depth[key] = depth + 1
    return depth == 0


def _exit(scope: Scope, key: Callable[..., Any]) -> None:
    depth = scope.transaction_depth[key] - 1
    if depth:
        scope.transaction_depth[key] = depth
    else:
        del scope.transaction_depth[key]
