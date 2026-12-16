"""Which modules are active, and the message to show when one that is off is needed.

No module is active by itself: its provider turns it on, in the application's provider list
(``ENABLED_PROVIDERS`` in ``bootstrap/app.py``, in projects created with ``remige new``).
When the code uses a module that is off, the error says which provider to add, in which
file, and where the guide is.

This file imports no module: the services are written as text (``module.Class``), so
checking loads nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..application import Application

#: the documentation site (the English edition: messages are in English).
DOCS_URL = "https://alessio-siciliano.github.io/remige/"


@dataclass(frozen=True)
class Module:
    """An included module: its name, the provider that turns it on, and its guide."""

    name: str
    provider: str
    guide: str
    #: the classes you ask for in the constructor, as ``module.Class``.
    services: tuple[str, ...] = ()
    #: the provider attribute the module reads (``schedule``, ``listen``, ``health``).
    hook: str | None = None

    @property
    def url(self) -> str:
        return DOCS_URL + self.guide


MODULES: dict[str, Module] = {
    module.name: module
    for module in (
        Module(
            "database",
            "DatabaseProvider",
            "database/getting-started/",
            (
                "remige.modules.database.connection.Connection",
                "remige.modules.database.connection.AsyncConnection",
                "remige.modules.database.database.Database",
                "remige.modules.database.schema.schema.Schema",
            ),
        ),
        Module("mail", "MailProvider", "digging-deeper/mail/", ("remige.modules.mail.mailer.Mailer",)),
        Module("storage", "StorageProvider", "digging-deeper/storage/", ("remige.modules.storage.Storage",)),
        Module("cache", "CacheProvider", "digging-deeper/cache/", ("remige.modules.cache.base.Cache",)),
        Module(
            "events",
            "EventsProvider",
            "digging-deeper/events/",
            ("remige.modules.events.events.Events",),
            "listen",
        ),
        Module("queue", "QueueProvider", "digging-deeper/queues/", ("remige.modules.queue.queues.Queue",)),
        Module(
            "scheduler",
            "ScheduleProvider",
            "digging-deeper/scheduling/",
            ("remige.modules.schedule.schedule.Schedule", "remige.modules.schedule.runner.Scheduler"),
            "schedule",
        ),
        Module(
            "security",
            "SecurityProvider",
            "digging-deeper/security/",
            (
                "remige.modules.security.hashing.Hasher",
                "remige.modules.security.signing.Signer",
                "remige.modules.security.encryption.Encrypter",
            ),
        ),
        Module(
            "health",
            "HealthProvider",
            "digging-deeper/health/",
            ("remige.modules.health.health.Health",),
            "health",
        ),
    )
}

_BY_SERVICE = {service: module for module in MODULES.values() for service in module.services}


def module_of(key: Any) -> Module | None:
    """The module the service ``key`` (e.g. ``Cache``) belongs to, or ``None``."""
    return _BY_SERVICE.get(f"{getattr(key, '__module__', '')}.{getattr(key, '__qualname__', '')}")


def is_active(app: Application, module: Module) -> bool:
    """``True`` if the application's providers include the module's one (or a subclass of it)."""
    return any(
        cls.__name__ == module.provider and cls.__module__.startswith("remige.modules.")
        for provider in app.providers
        for cls in type(provider).__mro__
    )


def inactive(app: Application | None, name: str, reason: str | None = None) -> str:
    """The message for the module ``name`` that is off: what to add, where, and the guide.

    Args:
        app: the application, to say which file created it.
        name: the module (a key of :data:`MODULES`).
        reason: why it's needed, e.g. "'Cache' is required by 'Rates'".
    """
    module = MODULES[name]
    where = app.defined_in if app is not None else None
    reason = reason or f"The {module.name} module is needed"
    file = f", in {where}" if where else ""
    return (
        f"{reason}, but the {module.name} module is not active.\n"
        f"To turn it on, add {module.provider} to the application's providers{file}:\n\n"
        f"    from remige import {module.provider}\n\n"
        f"    ENABLED_PROVIDERS = [\n"
        f"        ...,\n"
        f"        {module.provider},\n"
        f"    ]\n\n"
        f"Guide: {module.url}"
    )


def missing_service(app: Application, key: Any, requested_by: str | None = None) -> str | None:
    """The message for a service of a module that is off, asked of the container, or ``None``."""
    module = module_of(key)
    if module is None:
        return None
    name = getattr(key, "__qualname__", repr(key))
    reason = f"'{name}' is required by '{requested_by}'" if requested_by else f"'{name}' was requested"
    return inactive(app, module.name, reason)


def check_hooks(app: Application) -> str | None:
    """Does a provider use a module that is off (``schedule()``, ``listen``, ``health()``)? The message."""
    for provider in app.providers:
        for module in MODULES.values():
            if module.hook is None or is_active(app, module):
                continue
            value = getattr(provider, module.hook, None)
            used = callable(value) if module.hook != "listen" else bool(value)
            if used:
                what = f"{module.hook}()" if module.hook != "listen" else "a listen dictionary"
                return inactive(app, module.name, f"{type(provider).__qualname__} has {what}")
    return None
