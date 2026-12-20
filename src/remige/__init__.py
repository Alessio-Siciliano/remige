"""Remige — a modular, lightweight Python framework.

Class-based dependency injection: dependencies are declared in the constructor and the
Container resolves them from their types, with scopes isolated per context (``contextvars``).

Modules included in ``remige.modules`` (database, mail, storage, cache, log, events, queues,
scheduler, security, health): none is active on its own, you activate them with their
providers (``Application(providers=[DatabaseProvider, ...])``).

Minimal example::

    from remige import Application

    class Greeting:
        def text(self) -> str:
            return "Hello from Remige!"

    class Welcome:
        def __init__(self, greeting: Greeting) -> None:
            self.greeting = greeting

    app = Application()
    print(app.resolve(Welcome).greeting.text())
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ._trace import current_trace_id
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

#: names of the included modules, loaded only on first use (see ``remige.modules``).
_FROM_MODULES = frozenset(
    {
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


__version__ = "0.1.0a14"

__all__ = [
    "Application",
    "Config",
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
    "current_trace_id",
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
