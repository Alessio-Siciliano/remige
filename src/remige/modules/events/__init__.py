"""Eventi e listener: "è successa una cosa" separato da "cosa ne consegue".

Un **evento** è una classe con i dati di quello che è successo; un **listener** è una
classe con ``handle(evento)`` che reagisce. Chi lancia l'evento non conosce i listener::

    @dataclass(frozen=True)
    class UtenteRegistrato:
        utente_id: int
        email: str

    class InviaMailDiBenvenuto:
        def __init__(self, mailer: Mailer) -> None:
            self.mailer = mailer

        def handle(self, evento: UtenteRegistrato) -> None:
            ...

    class EventiProvider(ServiceProvider):
        listen = {UtenteRegistrato: [InviaMailDiBenvenuto]}

    events.dispatch(UtenteRegistrato(utente_id=7, email="ada@example.com"))

Il pacchetto:

- ``events.py``: :class:`Events` (il servizio) e :class:`CallQueuedListener` (il job dei
  listener con ``queued = True``);
- ``fake.py``: :class:`FakeEvents`, per i test;
- ``commands.py``: ``event:list``, ``make:event``, ``make:listener``.

Impostazioni: ``EVENTS_PATH`` e ``LISTENERS_PATH``, le cartelle di ``make:event`` e
``make:listener`` (default ``app/events`` e ``app/listeners``).
"""

from __future__ import annotations

from ...provider import ServiceProvider
from .commands import EVENT_COMMANDS, EventListCommand, MakeEventCommand, MakeListenerCommand
from .events import CallQueuedListener, Events, Listener
from .fake import FakeEvents


class EventsProvider(ServiceProvider):
    """Registra :class:`Events` (singleton) e i comandi ``event:list``, ``make:event``, ``make:listener``.

    I collegamenti stanno nel dizionario ``listen`` dei provider dell'applicazione::

        class EventiProvider(ServiceProvider):
            listen = {UtenteRegistrato: [InviaMailDiBenvenuto, AggiornaStatistiche]}
    """

    def register(self) -> None:
        self.app.singleton(Events)

    def boot(self) -> None:
        self.app.console.add(*EVENT_COMMANDS)
        # controlla subito i dizionari `listen`: un errore ferma l'avvio, non il primo evento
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
