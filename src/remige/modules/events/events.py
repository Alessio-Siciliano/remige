""":class:`Events`: chi lancia un evento e chi lo ascolta, senza conoscersi."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ...application import Application  # a runtime: il container lo legge dal costruttore
from ...container import get_active_scope
from ...exceptions import AsyncResourceError, NoActiveScopeError
from .._classpath import class_path, load_class
from ..queue.job import Job, backoff_delay

if TYPE_CHECKING:
    from ...container import Scope

#: un listener: una classe con ``handle(evento)`` (creata dal container) o una funzione.
Listener = type[Any] | Callable[[Any], Any]


class Events:
    """Il servizio degli eventi: ``listen`` collega, ``dispatch`` lancia.

    ::

        events.listen(UtenteRegistrato, InviaMailDiBenvenuto)
        events.dispatch(UtenteRegistrato(utente_id=7, email="ada@example.com"))

    Un **listener** è una classe con un metodo ``handle(evento)``, creata dal container al
    momento dell'evento nello scope corrente (riceve le stesse istanze ``scoped`` di chi ha
    lanciato l'evento), oppure una semplice funzione. Attributi di classe facoltativi:

    - ``after_commit = True``: dentro un metodo ``@transactional`` parte solo dopo il commit,
      e con il rollback non parte;
    - ``queued = True``: non gira subito ma in coda, con ``remige queue:work`` (``tries``,
      ``backoff`` e ``queue`` come per i job).

    I collegamenti si scrivono di solito nel dizionario ``listen`` di un provider: li
    raccoglie :class:`EventsProvider`.
    """

    def __init__(self, app: Application) -> None:
        self.app = app
        self._listeners: dict[type[Any], list[Listener]] = {}
        self._read_providers: set[int] = set()

    # -- collegare ------------------------------------------------------------------------

    def listen(self, event: type[Any], listener: Listener) -> None:
        """Collega ``listener`` a ``event`` (e alle sue sottoclassi)."""
        if not isinstance(event, type):
            raise TypeError(f"listen(): il primo argomento è la classe dell'evento, non {event!r}.")
        if isinstance(listener, type):
            if not callable(getattr(listener, "handle", None)):
                raise TypeError(f"Il listener {listener.__qualname__} deve avere un metodo handle(evento).")
        elif not callable(listener):
            raise TypeError(f"Un listener è una classe con handle() o una funzione, non {listener!r}.")
        bucket = self._listeners.setdefault(event, [])
        if listener not in bucket:
            bucket.append(listener)

    def listeners(self) -> dict[type[Any], list[Listener]]:
        """Tutti i collegamenti, evento per evento (li mostra ``remige event:list``)."""
        self._read_new_providers()
        return {event: list(listeners) for event, listeners in self._listeners.items()}

    def listeners_for(self, event: type[Any]) -> list[Listener]:
        """I listener di un evento: i suoi e quelli delle classi da cui deriva, nell'ordine."""
        self._read_new_providers()
        found: list[Listener] = []
        for cls in event.__mro__:
            for listener in self._listeners.get(cls, ()):
                if listener not in found:
                    found.append(listener)
        return found

    # -- lanciare ---------------------------------------------------------------------------

    def dispatch(self, event: object) -> None:
        """Lancia ``event``: esegue subito i suoi listener, uno dopo l'altro.

        Un'eccezione in un listener arriva a chi ha lanciato l'evento (dentro
        ``@transactional``: rollback). Un listener ``async def handle`` vuole
        :meth:`dispatch_async`.
        """
        for listener in self.listeners_for(type(event)):
            if _is_async(listener) and not _flag(listener, "queued"):
                raise AsyncResourceError(
                    f"Il listener {_name(listener)} è async: lancia l'evento con "
                    "`await events.dispatch_async(...)`."
                )
            self._deliver(listener, event)

    async def dispatch_async(self, event: object) -> None:
        """Come :meth:`dispatch`, da codice ``async``: i listener ``async`` vengono attesi."""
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
            raise TypeError("Solo un listener a classe può andare in coda (queued = True), non una funzione.")
        if not self.app.container.is_registered(Queue):
            raise TypeError(
                f"Il listener {_name(listener)} ha queued = True, ma la coda non è attiva: "
                "aggiungi QueueProvider."
            )
        queue = self.app.resolve(Queue)
        queue.push(CallQueuedListener(class_path(listener, queue.same_process), event))

    # -- i dizionari `listen` dei provider ----------------------------------------------------

    def _read_new_providers(self) -> None:
        """Raccoglie il dizionario ``listen`` dei provider registrati (anche dopo l'avvio)."""
        for provider in self.app.providers:
            if id(provider) in self._read_providers:
                continue
            self._read_providers.add(id(provider))
            mapping = getattr(provider, "listen", None)
            if mapping is None:
                continue
            if not isinstance(mapping, dict):
                raise TypeError(
                    f"{type(provider).__qualname__}.listen dev'essere un dizionario "
                    "{Evento: [Listener, ...]}."
                )
            for event, listeners in mapping.items():
                for listener in listeners if isinstance(listeners, list | tuple) else [listeners]:
                    self.listen(event, listener)


@dataclass
class CallQueuedListener(Job):
    """Il job di un listener con ``queued = True``: in coda vanno il listener e l'evento."""

    listener: str
    event: Any

    def listener_class(self) -> type[Any]:
        return load_class(self.listener)

    def max_tries(self) -> int:
        return max(1, int(getattr(self.listener_class(), "tries", 1)))

    def retry_delay(self, attempt: int) -> int:
        return backoff_delay(getattr(self.listener_class(), "backoff", 0), attempt)

    def queue_name(self) -> str | None:
        return getattr(self.listener_class(), "queue", None)

    def handler(self) -> Callable[..., Any]:
        return self.listener_class().handle  # type: ignore[no-any-return]

    def call(self, scope: Scope) -> Any:
        return scope.resolve(self.listener_class()).handle(self.event)

    def failed_is_async(self) -> bool:
        return inspect.iscoroutinefunction(getattr(self.listener_class(), "failed", None))

    def failed(self, error: BaseException) -> Any:
        """``failed(evento, errore)`` del listener, se ce l'ha (il worker lo chiama in uno scope)."""
        cls = self.listener_class()
        if not callable(getattr(cls, "failed", None)):
            return None
        return get_active_scope().resolve(cls).failed(self.event, error)

    def description(self) -> str:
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
    """I nomi dei listener per ``event:list``, con i loro attributi."""
    for listener in listeners:
        flags = [flag for flag in ("after_commit", "queued") if _flag(listener, flag)]
        suffix = f"   ({', '.join(flags)})" if flags else ""
        yield f"{_name(listener)}{suffix}"
