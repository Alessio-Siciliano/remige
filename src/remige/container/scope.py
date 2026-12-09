"""Lo :class:`Scope`: un contesto di esecuzione isolato.

Rappresenta una singola richiesta HTTP, un task asincrono o un comando CLI.
Contiene le istanze ``scoped`` vive solo per la durata di quel contesto, e le
chiude ordinatamente all'uscita. Essendo legato a un ``contextvar`` (vedi
:mod:`remige.container.context`), due scope concorrenti non si vedono tra loro.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .._lifecycle import close_async, close_sync

if TYPE_CHECKING:
    from ..application import Application


class Scope:
    """Contenitore delle istanze ``scoped`` di un singolo contesto di esecuzione."""

    def __init__(self, app: Application) -> None:
        self.app = app
        self._instances: dict[str, Any] = {}

    def get_or_create(self, name: str, factory: Callable[[], Any]) -> Any:
        """Restituisce l'istanza ``scoped`` del servizio, creandola alla prima richiesta."""
        if name not in self._instances:
            self._instances[name] = factory()
        return self._instances[name]

    def resolve(self, name: str) -> Any:
        """Risolve un servizio usando questo scope come contesto ``scoped``."""
        return self.app.container.resolve(name, scope=self)

    def close(self) -> None:
        """Chiude le risorse create nello scope, in ordine inverso di creazione.

        Ogni istanza che espone ``close()`` viene chiusa; gli errori vengono
        loggati ma non propagati, così la chiusura di una risorsa non impedisce
        quella delle altre. Le risorse con chiusura asincrona non possono essere
        chiuse qui: usa :meth:`aclose` (lo fa ``app.scope_async()``).
        """
        for name, instance in self._pop_instances():
            close_sync(name, instance)

    async def aclose(self) -> None:
        """Versione ``async`` di :meth:`close`: attende ``aclose()``/``close()`` se sono coroutine."""
        for name, instance in self._pop_instances():
            await close_async(name, instance)

    def _pop_instances(self) -> list[tuple[str, Any]]:
        """Svuota lo scope e restituisce le istanze in ordine inverso di creazione."""
        instances = list(reversed(self._instances.items()))
        self._instances.clear()
        return instances
