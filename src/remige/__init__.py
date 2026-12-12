"""Remige — framework Python modulare e leggero.

Dependency injection a classi: le dipendenze si dichiarano nel costruttore e il
Container le risolve dai tipi, con scope isolati per contesto (``contextvars``).

Moduli inclusi in ``remige.modules`` (database, mail, storage, archive, cache, log),
da attivare con i loro provider o tutti insieme con ``DEFAULT_PROVIDERS``.

Esempio minimo::

    from remige import Application

    class Saluto:
        def testo(self) -> str:
            return "Ciao da Remige!"

    class Benvenuto:
        def __init__(self, saluto: Saluto) -> None:
            self.saluto = saluto

    app = Application()
    print(app.resolve(Benvenuto).saluto.testo())
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .application import Application
from .config import Config
from .console import Command, ConsoleApp
from .container import (
    VALID_SCOPES,
    Container,
    Scope,
    ScopeType,
    get_active_app,
    get_active_scope,
    resolve,
)
from .exceptions import (
    AsyncResourceError,
    CircularDependencyError,
    ConfigError,
    DataTransferError,
    InvalidScopeError,
    MigrationError,
    NoActiveScopeError,
    RemigeError,
    ScopeMismatchError,
    SeederError,
    ServiceNotRegisteredError,
    UnresolvableDependencyError,
    UnsafePathError,
)
from .provider import ServiceProvider
from .transactional import transactional

if TYPE_CHECKING:
    from .modules import (
        DEFAULT_PROVIDERS,
        CacheProvider,
        DatabaseProvider,
        EventsProvider,
        HealthProvider,
        LogProvider,
        MailProvider,
        QueueProvider,
        ScheduleProvider,
        SecurityProvider,
        StorageProvider,
    )

#: nomi dei moduli inclusi, caricati solo al primo uso (vedi ``remige.modules``).
_FROM_MODULES = frozenset(
    {
        "DEFAULT_PROVIDERS",
        "DatabaseProvider",
        "MailProvider",
        "StorageProvider",
        "CacheProvider",
        "LogProvider",
        "EventsProvider",
        "QueueProvider",
        "ScheduleProvider",
        "SecurityProvider",
        "HealthProvider",
    }
)


def __getattr__(name: str) -> Any:
    if name in _FROM_MODULES:
        from . import modules

        value = getattr(modules, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted([*globals(), *_FROM_MODULES])


__version__ = "0.1.0a4"

__all__ = [
    "Application",
    "Config",
    "DEFAULT_PROVIDERS",
    "DatabaseProvider",
    "MailProvider",
    "StorageProvider",
    "CacheProvider",
    "LogProvider",
    "EventsProvider",
    "QueueProvider",
    "ScheduleProvider",
    "SecurityProvider",
    "HealthProvider",
    "Command",
    "ConsoleApp",
    "Container",
    "Scope",
    "ScopeType",
    "ServiceProvider",
    "VALID_SCOPES",
    "transactional",
    "resolve",
    "get_active_scope",
    "get_active_app",
    "RemigeError",
    "ServiceNotRegisteredError",
    "UnresolvableDependencyError",
    "CircularDependencyError",
    "ScopeMismatchError",
    "NoActiveScopeError",
    "InvalidScopeError",
    "AsyncResourceError",
    "ConfigError",
    "DataTransferError",
    "UnsafePathError",
    "MigrationError",
    "SeederError",
    "__version__",
]
