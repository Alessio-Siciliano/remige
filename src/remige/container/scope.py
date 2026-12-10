"""Lo :class:`Scope`: un contesto di esecuzione isolato.

Rappresenta una singola richiesta HTTP, un task asincrono o un comando CLI.
Contiene le istanze ``scoped`` vive solo per la durata di quel contesto, e le
chiude ordinatamente all'uscita. Essendo legato a un ``contextvar`` (vedi
:mod:`remige.container.context`), due scope concorrenti non si vedono tra loro.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeVar

from .._lifecycle import close_async, close_sync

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
