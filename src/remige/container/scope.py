"""Lo :class:`Scope` e il contesto di esecuzione che lo rende attivo.

Uno scope rappresenta una singola richiesta HTTP, un task asincrono o un comando CLI:
contiene le istanze ``scoped`` vive solo per la durata di quel contesto, e le chiude
ordinatamente all'uscita.

Il cuore di Remige: lo scope attivo non vive sul Container (che è condiviso), ma in un
:class:`~contextvars.ContextVar`. Ogni task asincrono e ogni thread riceve la **propria
copia** di questi ContextVar, quindi due richieste concorrenti non condividono mai le
stesse istanze ``scoped``.

- asyncio copia il contesto alla creazione di ogni Task, quindi ogni task ha il proprio scope.
- i ContextVar sono per-thread, quindi anche con i thread l'isolamento vale.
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
    """Contenitore delle istanze ``scoped`` di un singolo contesto di esecuzione."""

    def __init__(self, app: Application) -> None:
        self.app = app
        self._instances: dict[type[Any], Any] = {}
        #: profondità delle transazioni aperte da ``@transactional``, per connessione.
        self.transaction_depth: dict[object, int] = {}
        # le azioni rimandate a dopo il commit (listener ``after_commit``, job in coda)
        self._after_commit: list[Callable[[], Any]] = []

    @property
    def in_transaction(self) -> bool:
        """``True`` dentro un metodo ``@transactional`` (di qualsiasi connessione)."""
        return bool(self.transaction_depth)

    def after_commit(self, callback: Callable[[], Any]) -> None:
        """Esegue ``callback`` dopo il commit della transazione in corso; con il rollback la scarta.

        Fuori da una transazione la esegue subito. La usano i listener ``after_commit`` e la
        coda: una mail o un job non partono per dati che il rollback ha annullato.
        """
        if self.in_transaction:
            self._after_commit.append(callback)
        else:
            callback()

    def take_after_commit(self) -> list[Callable[[], Any]]:
        """Le azioni in attesa del commit, tolte dallo scope (le esegue ``@transactional``)."""
        callbacks, self._after_commit = self._after_commit, []
        return callbacks

    def discard_after_commit(self) -> None:
        """Scarta le azioni in attesa: la transazione è finita con un rollback."""
        self._after_commit.clear()

    def get_or_create(self, key: type[Any], factory: Callable[[], Any]) -> Any:
        """Restituisce l'istanza ``scoped`` del servizio, creandola alla prima richiesta."""
        if key not in self._instances:
            self._instances[key] = factory()
        return self._instances[key]

    def resolve(self, key: Callable[..., T]) -> T:
        """Risolve un servizio usando questo scope come contesto ``scoped``."""
        return self.app.container.resolve(key, scope=self)

    def close(self) -> None:
        """Chiude le risorse create nello scope, in ordine inverso di creazione.

        Ogni istanza che espone ``close()`` viene chiusa; gli errori vengono
        loggati ma non propagati, così la chiusura di una risorsa non impedisce
        quella delle altre. Le risorse con chiusura asincrona non possono essere
        chiuse qui: usa :meth:`aclose` (lo fa ``app.scope_async()``).
        """
        for key, instance in self._pop_instances():
            close_sync(key.__qualname__, instance)

    async def aclose(self) -> None:
        """Versione ``async`` di :meth:`close`: attende ``aclose()``/``close()`` se sono coroutine."""
        for key, instance in self._pop_instances():
            await close_async(key.__qualname__, instance)

    def _pop_instances(self) -> list[tuple[type[Any], Any]]:
        """Svuota lo scope e restituisce le istanze in ordine inverso di creazione."""
        instances = list(reversed(self._instances.items()))
        self._instances.clear()
        return instances


# Nessun valore di default condiviso: il default è `None`, e ogni scope viene
# impostato esplicitamente da `Application.scope()`.
_active_app: ContextVar[Application | None] = ContextVar("remige_active_app", default=None)
_active_scope: ContextVar[Scope | None] = ContextVar("remige_active_scope", default=None)


@contextmanager
def activate_scope(app: Application, scope: Scope) -> Generator[Scope, None, None]:
    """Attiva ``app`` e ``scope`` nei ``ContextVar`` per la durata del blocco ``with``."""
    token_app = _active_app.set(app)
    token_scope = _active_scope.set(scope)
    try:
        yield scope
    finally:
        _active_scope.reset(token_scope)
        _active_app.reset(token_app)


def get_active_scope() -> Scope:
    """Restituisce lo scope attivo nel contesto corrente.

    Raises:
        NoActiveScopeError: se non si è dentro ``app.scope()`` /
            ``app.run_in_context(...)``.
    """
    scope = _active_scope.get()
    if scope is None:
        raise NoActiveScopeError(
            "Nessuno scope attivo nel contesto corrente. "
            "Esegui la funzione dentro `app.scope()` o `app.run_in_context(...)`."
        )
    return scope


def resolve[T](key: Callable[..., T]) -> T:
    """Risolve un servizio nello scope attivo del contesto corrente.

    Serve dove non c'è un costruttore in cui chiedere le dipendenze: un endpoint a
    funzione, uno script. Nelle classi, preferisci dichiararle nel costruttore.

    Raises:
        NoActiveScopeError: se non si è dentro uno scope.
    """
    return get_active_scope().resolve(key)


def get_active_app() -> Application:
    """Restituisce l'``Application`` attiva nel contesto corrente."""
    app = _active_app.get()
    if app is None:
        raise NoActiveScopeError("Nessuna Application attiva nel contesto corrente.")
    return app
