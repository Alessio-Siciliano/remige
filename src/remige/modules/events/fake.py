""":class:`FakeEvents`: per i test, registra gli eventi lanciati senza eseguire i listener."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .events import Events


class FakeEvents(Events):
    """Registra gli eventi in :attr:`dispatched` invece di eseguire i listener.

    ::

        with app.override(Events, FakeEvents()) as events, app.scope():
            app.resolve(RegistrazioneService).registra("Ada", "ada@example.com")

        events.assert_dispatched(UtenteRegistrato, lambda e: e.email == "ada@example.com")

    Niente mail vere, niente job in coda: si verifica solo *che* l'evento sia partito. I
    listener si provano a parte, creandoli e chiamando ``handle()``.
    """

    def __init__(self) -> None:
        self._listeners = {}
        self._read_providers = set()
        #: gli eventi lanciati, in ordine.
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
        """Gli eventi di quella classe (o delle sue sottoclassi) lanciati."""
        return [event for event in self.dispatched if isinstance(event, event_class)]

    def assert_dispatched[E](self, event_class: type[E], where: Callable[[E], bool] | None = None) -> None:
        """Almeno un evento di quella classe (che rispetta ``where``) è stato lanciato."""
        if not any(where is None or where(event) for event in self.events(event_class)):
            condition = " con la condizione data" if where is not None else ""
            raise AssertionError(f"Nessun evento {event_class.__qualname__} lanciato{condition}.")

    def assert_dispatched_times(self, event_class: type[Any], times: int) -> None:
        count = len(self.events(event_class))
        if count != times:
            raise AssertionError(f"{event_class.__qualname__} lanciato {count} volte invece di {times}.")

    def assert_not_dispatched(self, event_class: type[Any]) -> None:
        if self.events(event_class):
            raise AssertionError(f"{event_class.__qualname__} è stato lanciato.")

    def assert_nothing_dispatched(self) -> None:
        if self.dispatched:
            names = ", ".join(type(event).__qualname__ for event in self.dispatched)
            raise AssertionError(f"Nessun evento doveva partire; invece: {names}.")
