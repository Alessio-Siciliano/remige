""":class:`Events`: who dispatches an event and who listens to it, without knowing each other."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ...application import Application  # at runtime: the container reads it from the constructor
from ...container import get_active_scope
from ...exceptions import AsyncResourceError, NoActiveScopeError
from .._classpath import class_path, load_class
from ..queue.job import Job, backoff_delay

if TYPE_CHECKING:
    from ...container import Scope

#: a listener: a class with ``handle(event)`` (created by the container) or a function.
Listener = type[Any] | Callable[[Any], Any]


class Events:
    """The events service: ``listen`` binds, ``dispatch`` fires.

    ::

        events.listen(UserRegistered, SendWelcomeEmail)
        events.dispatch(UserRegistered(user_id=7, email="ada@example.com"))

    A **listener** is a class with a ``handle(event)`` method, created by the container when
    the event happens, in the current scope (it gets the same ``scoped`` instances as the code
    that dispatched the event), or a plain function. Optional class attributes:

    - ``after_commit = True``: inside a ``@transactional`` method it runs only after the commit,
      and with a rollback it doesn't run;
    - ``queued = True``: it doesn't run right away but on the queue, with ``remige queue:work``
      (``tries``, ``backoff`` and ``queue`` as for jobs).

    The bindings are usually written in the ``listen`` dictionary of a provider:
    :class:`EventsProvider` collects them.
    """

    def __init__(self, app: Application) -> None:
        self.app = app
        self._listeners: dict[type[Any], list[Listener]] = {}
        self._read_providers: set[int] = set()

    # -- binding --------------------------------------------------------------------------

    def listen(self, event: type[Any], listener: Listener) -> None:
        """Bind ``listener`` to ``event`` (and to its subclasses)."""
        if not isinstance(event, type):
            raise TypeError(f"listen(): the first argument is the event class, not {event!r}.")
        if isinstance(listener, type):
            if not callable(getattr(listener, "handle", None)):
                raise TypeError(f"The listener {listener.__qualname__} must have a handle(event) method.")
        elif not callable(listener):
            raise TypeError(f"A listener is a class with handle() or a function, not {listener!r}.")
        bucket = self._listeners.setdefault(event, [])
        if listener not in bucket:
            bucket.append(listener)

    def listeners(self) -> dict[type[Any], list[Listener]]:
        """All the bindings, event by event (``remige event:list`` shows them)."""
        self._read_new_providers()
        return {event: list(listeners) for event, listeners in self._listeners.items()}

    def listeners_for(self, event: type[Any]) -> list[Listener]:
        """The listeners of an event: its own and those of the classes it derives from, in order."""
        self._read_new_providers()
        found: list[Listener] = []
        for cls in event.__mro__:
            for listener in self._listeners.get(cls, ()):
                if listener not in found:
                    found.append(listener)
        return found

    # -- dispatching ----------------------------------------------------------------------

    def dispatch(self, event: object) -> None:
        """Dispatch ``event``: run its listeners right away, one after the other.

        An exception in a listener reaches the code that dispatched the event (inside
        ``@transactional``: rollback). A listener with ``async def handle`` needs
        :meth:`dispatch_async`.
        """
        for listener in self.listeners_for(type(event)):
            if _is_async(listener) and not _flag(listener, "queued"):
                raise AsyncResourceError(
                    f"The listener {_name(listener)} is async: dispatch the event with "
                    "`await events.dispatch_async(...)`."
                )
            self._deliver(listener, event)

    async def dispatch_async(self, event: object) -> None:
        """Like :meth:`dispatch`, from ``async`` code: the ``async`` listeners are awaited."""
        for listener in self.listeners_for(type(event)):
            outcome = self._deliver(listener, event)
            if inspect.isawaitable(outcome):
                await outcome

    def _deliver(self, listener: Listener, event: object) -> Any:
        if _flag(listener, "queued"):
            return self._queue(listener, event)
        scope = _active_scope()
        if _flag(listener, "after_commit") and scope is not None and scope.in_transaction:
            scope.after_commit(lambda: _call(listener, event, scope))
            return None
        return _call(listener, event, scope, self.app)

    def _queue(self, listener: Listener, event: object) -> None:
        from ..queue import Queue

        if not isinstance(listener, type):
            raise TypeError("Only a class listener can go on the queue (queued = True), not a function.")
        if not self.app.container.is_registered(Queue):
            from .._activation import inactive

            raise TypeError(inactive(self.app, "queue", f"The listener {_name(listener)} has queued = True"))
        queue = self.app.resolve(Queue)
        queue.push(CallQueuedListener(class_path(listener, queue.same_process), event))

    # -- the `listen` dictionaries of the providers ---------------------------------------

    def _read_new_providers(self) -> None:
        """Collect the ``listen`` dictionary of the registered providers (also after startup)."""
        for provider in self.app.providers:
            if id(provider) in self._read_providers:
                continue
            self._read_providers.add(id(provider))
            mapping = getattr(provider, "listen", None)
            if mapping is None:
                continue
            if not isinstance(mapping, dict):
                raise TypeError(
                    f"{type(provider).__qualname__}.listen must be a dictionary {{Event: [Listener, ...]}}."
                )
            for event, listeners in mapping.items():
                for listener in listeners if isinstance(listeners, list | tuple) else [listeners]:
                    self.listen(event, listener)


@dataclass
class CallQueuedListener(Job):
    """The job of a listener with ``queued = True``: the listener and the event go on the queue."""

    listener: str
    event: Any

    def listener_class(self) -> type[Any]:
        return load_class(self.listener)

    def _max_tries(self) -> int:
        return max(1, int(getattr(self.listener_class(), "tries", 1)))

    def _retry_delay(self, attempt: int) -> int:
        return backoff_delay(getattr(self.listener_class(), "backoff", 0), attempt)

    def _queue_name(self) -> str | None:
        return getattr(self.listener_class(), "queue", None)

    def _handler(self) -> Callable[..., Any]:
        return self.listener_class().handle  # type: ignore[no-any-return]

    def _call(self, scope: Scope) -> Any:
        cls = self.listener_class()
        # only a listener of this event: a queued text can't call the handle() of any class
        if cls not in scope.resolve(Events).listeners_for(type(self.event)):
            raise TypeError(
                f"{cls.__qualname__} isn't a listener of {type(self.event).__qualname__}: the queued "
                "job doesn't match the listeners of the application (was it removed from `listen`?)."
            )
        return scope.resolve(cls).handle(self.event)

    def _failed_is_async(self) -> bool:
        return inspect.iscoroutinefunction(getattr(self.listener_class(), "failed", None))

    def failed(self, error: BaseException) -> Any:
        """The listener's ``failed(event, error)``, if it has one (the worker calls it in a scope)."""
        cls = self.listener_class()
        if not callable(getattr(cls, "failed", None)):
            return None
        return get_active_scope().resolve(cls).failed(self.event, error)

    def _description(self) -> str:
        return f"{self.listener.rpartition(':')[2]} ({type(self.event).__qualname__})"


def _call(listener: Listener, event: object, scope: Scope | None, app: Application | None = None) -> Any:
    if isinstance(listener, type):
        instance = scope.resolve(listener) if scope is not None else app.resolve(listener)  # type: ignore[union-attr]
        return instance.handle(event)
    return listener(event)


def _active_scope() -> Scope | None:
    try:
        return get_active_scope()
    except NoActiveScopeError:
        return None


def _is_async(listener: Listener) -> bool:
    target = getattr(listener, "handle", None) if isinstance(listener, type) else listener
    return inspect.iscoroutinefunction(target)


def _flag(listener: Listener, name: str) -> bool:
    return isinstance(listener, type) and bool(getattr(listener, name, False))


def _name(listener: Listener) -> str:
    return getattr(listener, "__qualname__", repr(listener))


def iter_listener_names(listeners: list[Listener]) -> Iterator[str]:
    """The names of the listeners for ``event:list``, with their attributes."""
    for listener in listeners:
        flags = [flag for flag in ("after_commit", "queued") if _flag(listener, flag)]
        suffix = f"   ({', '.join(flags)})" if flags else ""
        yield f"{_name(listener)}{suffix}"
