"""Events and listeners: "something happened" kept apart from "what follows from it".

An **event** is a class with the data of what happened; a **listener** is a class with
``handle(event)`` that reacts. Whoever dispatches the event doesn't know the listeners::

    @dataclass(frozen=True)
    class UserRegistered:
        user_id: int
        email: str

    class SendWelcomeEmail:
        def __init__(self, mailer: Mailer) -> None:
            self.mailer = mailer

        def handle(self, event: UserRegistered) -> None:
            ...

    class AppProvider(ServiceProvider):
        listen = {UserRegistered: [SendWelcomeEmail]}

    events.dispatch(UserRegistered(user_id=7, email="ada@example.com"))

The package:

- ``events.py``: :class:`Events` (the service) and :class:`CallQueuedListener` (the job of
  the listeners with ``queued = True``);
- ``fake.py``: :class:`FakeEvents`, for tests;
- ``commands.py``: ``event:list``, ``make:event``, ``make:listener``.

Settings: ``EVENTS_PATH`` and ``LISTENERS_PATH``, the folders of ``make:event`` and
``make:listener`` (default ``app/events`` and ``app/listeners``).
"""

from __future__ import annotations

from ...provider import ServiceProvider
from .commands import EVENT_COMMANDS, EventListCommand, MakeEventCommand, MakeListenerCommand
from .events import CallQueuedListener, Events, Listener
from .fake import FakeEvents


class EventsProvider(ServiceProvider):
    """Registers :class:`Events` (singleton) and the event commands (:data:`EVENT_COMMANDS`).

    The bindings live in the ``listen`` dictionary of the application's providers::

        class AppProvider(ServiceProvider):
            listen = {UserRegistered: [SendWelcomeEmail, UpdateStats]}
    """

    def register(self) -> None:
        self.app.singleton(Events)

    def boot(self) -> None:
        self.app.console.add(*EVENT_COMMANDS)
        # check the `listen` dictionaries right away: a mistake stops the startup, not the first event
        self.app.resolve(Events).listeners()


__all__ = [
    "EVENT_COMMANDS",
    "CallQueuedListener",
    "EventListCommand",
    "Events",
    "EventsProvider",
    "FakeEvents",
    "Listener",
    "MakeEventCommand",
    "MakeListenerCommand",
]
