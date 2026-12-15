"""Moduli inclusi in Remige: servizi pronti all'uso, solo libreria standard.

Ogni modulo offre un'interfaccia da chiedere nel costruttore, una o più
implementazioni e un provider che le registra in base alle impostazioni:

- ``remige.modules.database``: ``Connection`` (``DatabaseProvider``)
- ``remige.modules.mail``: ``Mailer`` (``MailProvider``)
- ``remige.modules.storage``: ``Storage`` (``StorageProvider``)
- ``remige.modules.archive``: ``ZipArchiver`` (si costruisce da solo; vuole ``StorageProvider``)
- ``remige.modules.cache``: ``Cache`` (``CacheProvider``)
- ``remige.modules.log``: ``logging.Logger`` (sempre acceso, senza provider)
- ``remige.modules.events``: ``Events`` (``EventsProvider``)
- ``remige.modules.queue``: ``Queue`` (``QueueProvider``)
- ``remige.modules.schedule``: ``Schedule`` (``ScheduleProvider``)
- ``remige.modules.security``: ``Hasher``, ``Signer``, ``Encrypter`` (``SecurityProvider``)
- ``remige.modules.health``: ``Health``, ``remige health`` (``HealthProvider``)

**Nessun modulo è attivo da solo**: si attiva mettendo il suo provider nella lista dei provider
dell'applicazione (in un progetto di ``remige new``: ``ENABLED_PROVIDERS`` in
``bootstrap/app.py``)::

    app = Application(providers=[DatabaseProvider, MailProvider, AppProvider])

Se il codice usa un modulo spento, l'errore dice quale provider aggiungere e dove
(``_activation.py``).

Per un nuovo modulo: un file qui dentro con interfaccia, implementazioni e provider, poi il
provider in ``_PROVIDERS`` e il modulo in ``_activation.MODULES``.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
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
    if name in _PROVIDERS:
        value: Any = getattr(importlib.import_module(f".{_PROVIDERS[name]}", __name__), name)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value  # le volte successive lo trova senza passare di qui
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *__all__])


__all__ = [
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
