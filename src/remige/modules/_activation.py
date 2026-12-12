"""Quali moduli sono attivi, e il messaggio da mostrare quando ne serve uno spento.

Nessun modulo è attivo da solo: lo attiva il suo provider, nella lista dei provider
dell'applicazione (``ENABLED_PROVIDERS`` in ``bootstrap/app.py``, nei progetti creati con
``remige new``). Quando il codice usa un modulo spento, l'errore dice quale provider aggiungere,
in quale file e dov'è la guida.

Questo file non importa nessun modulo: i servizi sono scritti come testo (``modulo.Classe``),
così controllare non carica niente.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..application import Application

#: il sito della documentazione (in italiano, come i messaggi).
DOCS_URL = "https://alessio-siciliano.github.io/remige/it/"


@dataclass(frozen=True)
class Module:
    """Un modulo incluso: il suo nome, il provider che lo attiva e la sua guida."""

    name: str
    provider: str
    guide: str
    #: le classi che si chiedono nel costruttore, come ``modulo.Classe``.
    services: tuple[str, ...] = ()
    #: l'attributo dei provider che il modulo legge (``schedule``, ``listen``, ``health``).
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
        Module("log", "LogProvider", "digging-deeper/logging/", ("logging.Logger",)),
        Module(
            "eventi",
            "EventsProvider",
            "digging-deeper/events/",
            ("remige.modules.events.events.Events",),
            "listen",
        ),
        Module("coda", "QueueProvider", "digging-deeper/queues/", ("remige.modules.queue.queues.Queue",)),
        Module(
            "scheduler",
            "ScheduleProvider",
            "digging-deeper/scheduling/",
            ("remige.modules.schedule.schedule.Schedule", "remige.modules.schedule.runner.Scheduler"),
            "schedule",
        ),
        Module(
            "sicurezza",
            "SecurityProvider",
            "digging-deeper/security/",
            (
                "remige.modules.security.hashing.Hasher",
                "remige.modules.security.signing.Signer",
                "remige.modules.security.encryption.Encrypter",
            ),
        ),
        Module(
            "salute",
            "HealthProvider",
            "digging-deeper/health/",
            ("remige.modules.health.health.Health",),
            "health",
        ),
    )
}

_BY_SERVICE = {service: module for module in MODULES.values() for service in module.services}


def module_of(key: Any) -> Module | None:
    """Il modulo a cui appartiene il servizio ``key`` (es. ``Cache``), o ``None``."""
    return _BY_SERVICE.get(f"{getattr(key, '__module__', '')}.{getattr(key, '__qualname__', '')}")


def is_active(app: Application, module: Module) -> bool:
    """``True`` se tra i provider dell'applicazione c'è quello del modulo (o una sua sottoclasse)."""
    return any(
        cls.__name__ == module.provider and cls.__module__.startswith("remige.modules.")
        for provider in app.providers
        for cls in type(provider).__mro__
    )


def inactive(app: Application | None, name: str, reason: str | None = None) -> str:
    """Il messaggio per il modulo ``name`` spento: cosa aggiungere, dove, e la guida.

    Args:
        app: l'applicazione, per dire in quale file è stata creata.
        name: il modulo (una chiave di :data:`MODULES`).
        reason: perché serve, es. "'Cache' si chiede nel costruttore di 'Cambi'".
    """
    module = MODULES[name]
    where = app.defined_in if app is not None else None
    reason = reason or f"Serve il modulo {module.name}"
    file = f", in {where}" if where else ""
    return (
        f"{reason}, ma il modulo {module.name} non è attivo.\n"
        f"Per attivarlo aggiungi {module.provider} ai provider dell'applicazione{file}:\n\n"
        f"    from remige import {module.provider}\n\n"
        f"    ENABLED_PROVIDERS = [\n"
        f"        ...,\n"
        f"        {module.provider},\n"
        f"    ]\n\n"
        f"Guida: {module.url}"
    )


def missing_service(app: Application, key: Any, requested_by: str | None = None) -> str | None:
    """Il messaggio per un servizio di un modulo spento chiesto al container, o ``None``."""
    module = module_of(key)
    if module is None:
        return None
    name = getattr(key, "__qualname__", repr(key))
    reason = f"'{name}' è richiesto da '{requested_by}'" if requested_by else f"È stato chiesto '{name}'"
    return inactive(app, module.name, reason)


def check_hooks(app: Application) -> str | None:
    """Un provider usa un modulo spento (``schedule()``, ``listen``, ``health()``)? Il messaggio."""
    for provider in app.providers:
        for module in MODULES.values():
            if module.hook is None or is_active(app, module):
                continue
            value = getattr(provider, module.hook, None)
            used = callable(value) if module.hook != "listen" else bool(value)
            if used:
                what = f"{module.hook}()" if module.hook != "listen" else "il dizionario listen"
                return inactive(app, module.name, f"{type(provider).__qualname__} ha {what}")
    return None
