""":class:`FakeEvents`: for tests, records the dispatched events without running the listeners."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .events import Events


class FakeEvents(Events):
    """Records the events in :attr:`dispatched` instead of running the listeners.

    ::

        with app.override(Events, FakeEvents()) as events, app.scope():
            app.resolve(SignupService).register("Ada", "ada@example.com")

        events.assert_dispatched(UserRegistered, lambda e: e.email == "ada@example.com")

    No real emails, no jobs on the queue: you only check *that* the event was dispatched.
    The listeners are tested on their own, by creating them and calling ``handle()``.
    """

    def __init__(self) -> None:
        self._listeners = {}
        self._read_providers = set()
        #: the dispatched events, in order.
        self.dispatched: list[object] = []

    def listeners_for(self, event: type[Any]) -> list[Any]:
        return []

    def listeners(self) -> dict[type[Any], list[Any]]:
        return {}

    def dispatch(self, event: object) -> None:
        self.dispatched.append(event)

    async def dispatch_async(self, event: object) -> None:
        self.dispatched.append(event)

    def events[E](self, event_class: type[E]) -> list[E]:
        """The dispatched events of that class (or of its subclasses)."""
        return [event for event in self.dispatched if isinstance(event, event_class)]

    def assert_dispatched[E](self, event_class: type[E], where: Callable[[E], bool] | None = None) -> None:
        """At least one event of that class (matching ``where``) was dispatched."""
        if not any(where is None or where(event) for event in self.events(event_class)):
            condition = " matching the given condition" if where is not None else ""
            raise AssertionError(f"No {event_class.__qualname__} event dispatched{condition}.")

    def assert_dispatched_times(self, event_class: type[Any], times: int) -> None:
        count = len(self.events(event_class))
        if count != times:
            raise AssertionError(f"Expected {times} {event_class.__qualname__} events, dispatched {count}.")

    def assert_not_dispatched(self, event_class: type[Any]) -> None:
        if self.events(event_class):
            raise AssertionError(f"{event_class.__qualname__} was dispatched.")

    def assert_nothing_dispatched(self) -> None:
        if self.dispatched:
            names = ", ".join(type(event).__qualname__ for event in self.dispatched)
            raise AssertionError(f"No event was expected; dispatched instead: {names}.")
