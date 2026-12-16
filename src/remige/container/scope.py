"""The :class:`Scope` and the execution context that makes it active.

A scope stands for a single HTTP request, an async task or a CLI command: it holds the
``scoped`` instances that live only as long as that context, and closes them in order
on exit.

The heart of Remige: the active scope does not live on the Container (which is shared), but in a
:class:`~contextvars.ContextVar`. Every async task and every thread gets **its own copy** of
these ContextVars, so two concurrent requests never share the same ``scoped`` instances.

- asyncio copies the context when it creates each Task, so each task has its own scope.
- ContextVars are per-thread, so isolation holds with threads too.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any, TypeVar

from .._lifecycle import close_async, close_sync
from ..exceptions import NoActiveScopeError

if TYPE_CHECKING:
    from ..application import Application

T = TypeVar("T")


class Scope:
    """Holds the ``scoped`` instances of a single execution context."""

    def __init__(self, app: Application) -> None:
        self.app = app
        self._instances: dict[type[Any], Any] = {}
        #: depth of the transactions opened by ``@transactional``, per connection.
        self.transaction_depth: dict[object, int] = {}
        # actions deferred until after the commit (``after_commit`` listeners, queued jobs)
        self._after_commit: list[Callable[[], Any]] = []

    @property
    def in_transaction(self) -> bool:
        """``True`` inside a ``@transactional`` method (of any connection)."""
        return bool(self.transaction_depth)

    def after_commit(self, callback: Callable[[], Any]) -> None:
        """Run ``callback`` after the current transaction commits; drop it on rollback.

        Outside a transaction it runs right away. Used by ``after_commit`` listeners and by the
        queue: no mail or job goes out for data that a rollback has undone.
        """
        if self.in_transaction:
            self._after_commit.append(callback)
        else:
            callback()

    def take_after_commit(self) -> list[Callable[[], Any]]:
        """The actions waiting for the commit, removed from the scope (``@transactional`` runs them)."""
        callbacks, self._after_commit = self._after_commit, []
        return callbacks

    def discard_after_commit(self) -> None:
        """Drop the waiting actions: the transaction ended with a rollback."""
        self._after_commit.clear()

    def get_or_create(self, key: type[Any], factory: Callable[[], Any]) -> Any:
        """Return the ``scoped`` instance of the service, creating it on first request."""
        if key not in self._instances:
            self._instances[key] = factory()
        return self._instances[key]

    def resolve(self, key: Callable[..., T]) -> T:
        """Resolve a service using this scope as the ``scoped`` context."""
        return self.app.container.resolve(key, scope=self)

    def close(self) -> None:
        """Close the resources created in the scope, in reverse order of creation.

        Every instance that has a ``close()`` is closed; errors are logged but not
        raised, so one resource failing to close does not stop the others. Resources
        that close asynchronously cannot be closed here: use :meth:`aclose`
        (``app.scope_async()`` does).
        """
        for key, instance in self._pop_instances():
            close_sync(key.__qualname__, instance)

    async def aclose(self) -> None:
        """``async`` version of :meth:`close`: awaits ``aclose()``/``close()`` when they are coroutines."""
        for key, instance in self._pop_instances():
            await close_async(key.__qualname__, instance)

    def _pop_instances(self) -> list[tuple[type[Any], Any]]:
        """Empty the scope and return the instances in reverse order of creation."""
        instances = list(reversed(self._instances.items()))
        self._instances.clear()
        return instances


# No shared default value: the default is `None`, and every scope is set
# explicitly by `Application.scope()`.
_active_app: ContextVar[Application | None] = ContextVar("remige_active_app", default=None)
_active_scope: ContextVar[Scope | None] = ContextVar("remige_active_scope", default=None)


@contextmanager
def activate_scope(app: Application, scope: Scope) -> Generator[Scope, None, None]:
    """Activate ``app`` and ``scope`` in the ``ContextVar`` objects for the duration of the ``with`` block."""
    token_app = _active_app.set(app)
    token_scope = _active_scope.set(scope)
    try:
        yield scope
    finally:
        _active_scope.reset(token_scope)
        _active_app.reset(token_app)


def get_active_scope() -> Scope:
    """Return the scope active in the current context.

    Raises:
        NoActiveScopeError: if not inside ``app.scope()`` /
            ``app.run_in_context(...)``.
    """
    scope = _active_scope.get()
    if scope is None:
        raise NoActiveScopeError(
            "No active scope in the current context. "
            "Run the function inside `app.scope()` or `app.run_in_context(...)`."
        )
    return scope


def resolve[T](key: Callable[..., T]) -> T:
    """Resolve a service in the scope active in the current context.

    Useful where there is no constructor to ask for dependencies in: a function
    endpoint, a script. In classes, prefer declaring them in the constructor.

    Raises:
        NoActiveScopeError: if not inside a scope.
    """
    return get_active_scope().resolve(key)


def get_active_app() -> Application:
    """Return the ``Application`` active in the current context."""
    app = _active_app.get()
    if app is None:
        raise NoActiveScopeError("No active Application in the current context.")
    return app
