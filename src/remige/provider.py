"""The :class:`ServiceProvider`: where the application's services are registered.

Each area of the application (database, mail, cache, ...) has its own provider::

    class DatabaseProvider(ServiceProvider):
        def register(self) -> None:
            self.app.scoped(Connection, lambda: sqlite3.connect("app.db"))
            self.app.scoped(UserRepository)

    app = Application(providers=[DatabaseProvider])

The life cycle has two phases:

1. ``register()`` of **all** providers: only registrations in the Container;
2. ``boot()`` of **all** providers: here you can already use the services
   registered by the others (e.g. add CLI commands, read the configuration).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .application import Application


class ServiceProvider:
    """Base class of providers. Override :meth:`register` and, if needed, :meth:`boot`."""

    def __init__(self, app: Application) -> None:
        self.app = app

    def register(self) -> None:
        """Registers services in the Container. Don't resolve services here: other providers
        may not have registered them yet."""

    def boot(self) -> None:
        """Called after ``register()`` of all providers: every service is available."""
