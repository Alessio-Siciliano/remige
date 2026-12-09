"""Lo :class:`Scope`: un contesto di esecuzione isolato.

Rappresenta una singola richiesta HTTP, un task asincrono o un comando CLI.
Contiene le istanze ``scoped`` vive solo per la durata di quel contesto, e le
chiude ordinatamente all'uscita. Essendo legato a un ``contextvar`` (vedi
:mod:`remige.context`), due scope concorrenti non si vedono tra loro.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .application import Application

logger = logging.getLogger("remige")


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
        quella delle altre.
        """
        for name, instance in reversed(list(self._instances.items())):
            closer = getattr(instance, "close", None)
            if callable(closer):
                try:
                    closer()
                except Exception:  # noqa: BLE001 - il teardown non deve mai propagare
                    logger.warning("Remige: errore chiudendo il servizio scoped '%s'", name, exc_info=True)
        self._instances.clear()
