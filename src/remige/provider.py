"""I :class:`ServiceProvider`: il punto in cui si registrano i servizi dell'applicazione.

Ogni area dell'applicazione (database, mail, cache, ...) ha il proprio provider::

    class DatabaseProvider(ServiceProvider):
        def register(self) -> None:
            self.app.scoped(Connection, lambda: sqlite3.connect("app.db"))
            self.app.scoped(UserRepository)

    app = Application(providers=[DatabaseProvider])

Il ciclo di vita ha due fasi:

1. ``register()`` di **tutti** i provider: solo registrazioni nel Container;
2. ``boot()`` di **tutti** i provider: qui si possono già usare i servizi
   registrati dagli altri (es. aggiungere comandi CLI, leggere la configurazione).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .application import Application


class ServiceProvider:
    """Classe base dei provider. Ridefinisci :meth:`register` e, se serve, :meth:`boot`."""

    def __init__(self, app: Application) -> None:
        self.app = app

    def register(self) -> None:
        """Registra i servizi nel Container. Non risolvere servizi qui: altri provider
        potrebbero non averli ancora registrati."""

    def boot(self) -> None:
        """Chiamato dopo ``register()`` di tutti i provider: i servizi sono tutti disponibili."""
