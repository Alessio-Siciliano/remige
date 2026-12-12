"""Moduli inclusi in Remige: servizi pronti all'uso, solo libreria standard.

Ogni modulo offre un'interfaccia da chiedere nel costruttore, una o più
implementazioni e un provider che le registra in base alle impostazioni:

- ``remige.modules.database``: ``Connection`` (``DatabaseProvider``)
- ``remige.modules.mail``: ``Mailer`` (``MailProvider``)
- ``remige.modules.storage``: ``Storage`` (``StorageProvider``)
- ``remige.modules.archive``: ``ZipArchiver`` (si costruisce da solo con l'autowiring)
- ``remige.modules.cache``: ``Cache`` (``CacheProvider``)
- ``remige.modules.log``: ``logging.Logger`` (``LogProvider``)
- ``remige.modules.events``: ``Events`` (``EventsProvider``)
- ``remige.modules.queue``: ``Queue`` (``QueueProvider``)
- ``remige.modules.schedule``: ``Schedule`` (``ScheduleProvider``)
- ``remige.modules.security``: ``Hasher``, ``Signer``, ``Encrypter`` (``SecurityProvider``)
- ``remige.modules.health``: ``Health``, ``remige health`` (``HealthProvider``)

Per un nuovo modulo: un file qui dentro con interfaccia, implementazioni e
provider, poi il provider in :data:`DEFAULT_PROVIDERS`.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..provider import ServiceProvider
    from .cache import CacheProvider
    from .database import DatabaseProvider
    from .events import EventsProvider
    from .health import HealthProvider
    from .log import LogProvider
    from .mail import MailProvider
    from .queue import QueueProvider
    from .schedule import ScheduleProvider
    from .security import SecurityProvider
    from .storage import StorageProvider

    #: i provider di tutti i moduli inclusi: ``Application(providers=[*DEFAULT_PROVIDERS, ...])``.
    DEFAULT_PROVIDERS: tuple[type[ServiceProvider], ...]

# Ogni modulo viene importato solo quando si usa uno dei suoi nomi: chi non usa la mail non
# carica smtplib, chi non usa il database non carica sqlite3 (PEP 562).
_PROVIDERS = {
    "DatabaseProvider": "database",
    "MailProvider": "mail",
    "StorageProvider": "storage",
    "CacheProvider": "cache",
    "LogProvider": "log",
    "EventsProvider": "events",
    "QueueProvider": "queue",
    "ScheduleProvider": "schedule",
    "SecurityProvider": "security",
    "HealthProvider": "health",
}


def __getattr__(name: str) -> Any:
    if name == "DEFAULT_PROVIDERS":
        value: Any = tuple(__getattr__(provider) for provider in _PROVIDERS)
    elif name in _PROVIDERS:
        value = getattr(importlib.import_module(f".{_PROVIDERS[name]}", __name__), name)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value  # le volte successive lo trova senza passare di qui
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *__all__])


__all__ = [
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
]
