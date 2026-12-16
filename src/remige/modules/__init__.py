"""Modules included in Remige: ready-to-use services, standard library only.

Every module offers an interface to ask for in the constructor, one or more
implementations and a provider that registers them based on the settings:

- ``remige.modules.database``: ``Connection`` (``DatabaseProvider``)
- ``remige.modules.mail``: ``Mailer`` (``MailProvider``)
- ``remige.modules.storage``: ``Storage`` (``StorageProvider``)
- ``remige.modules.archive``: ``ZipArchiver`` (builds itself; needs ``StorageProvider``)
- ``remige.modules.cache``: ``Cache`` (``CacheProvider``)
- ``remige.modules.log``: ``logging.Logger`` (always on, no provider)
- ``remige.modules.events``: ``Events`` (``EventsProvider``)
- ``remige.modules.queue``: ``Queue`` (``QueueProvider``)
- ``remige.modules.schedule``: ``Schedule`` (``ScheduleProvider``)
- ``remige.modules.security``: ``Hasher``, ``Signer``, ``Encrypter`` (``SecurityProvider``)
- ``remige.modules.health``: ``Health``, ``remige health`` (``HealthProvider``)

**No module is active by itself**: you turn one on by putting its provider in the application's
provider list (in a ``remige new`` project: ``ENABLED_PROVIDERS`` in
``bootstrap/app.py``)::

    app = Application(providers=[DatabaseProvider, MailProvider, AppProvider])

If the code uses a module that is off, the error says which provider to add and where
(``_activation.py``).

For a new module: a file in here with interface, implementations and provider, then the
provider in ``_PROVIDERS`` and the module in ``_activation.MODULES``.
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

# Every module is imported only when one of its names is used: without mail, smtplib isn't
# loaded; without the database, sqlite3 isn't loaded (PEP 562).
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
    globals()[name] = value  # next time it's found without coming through here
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
