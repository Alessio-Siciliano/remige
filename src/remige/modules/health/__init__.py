"""I controlli di salute: ``remige health``, e ``/livez``, ``/readyz``, ``/healthz`` per Kubernetes.

Attivalo con :class:`HealthProvider` (nella lista dei provider dell'applicazione). Remige controlla da
solo i suoi moduli; i tuoi controlli si aggiungono nel metodo ``health()`` di un provider::

    class AppProvider(ServiceProvider):
        def health(self, health: Health) -> None:
            health.check("pagamenti", Pagamenti, critical=True)

Impostazioni (variabili d'ambiente o ``.env``):

    ``HEALTH_TIMEOUT``             secondi al massimo per un controllo (default 5)
    ``HEALTH_TOKEN``               in produzione, chi lo manda vede i dettagli di ``/healthz``
    ``HEALTH_QUEUE_MAX_WAIT``      secondi oltre i quali un job in attesa è in ritardo (300)
    ``HEALTH_SCHEDULE_MAX_DELAY``  secondi di tolleranza per un'attività dello scheduler (180)
    ``HEALTH_MAIL``                ``true`` per controllare anche il server SMTP (default no)

Il pacchetto:

- ``health.py``: :class:`Health`, :class:`Result` e il :class:`Report`;
- ``checks.py``: i controlli dei moduli di Remige;
- ``http.py``: :class:`HealthEndpoints` (le tre risposte) e :class:`HealthServer`;
- ``commands.py``: ``remige health``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ...application import Application
from ...config import Config
from ...exceptions import ConfigError
from ...provider import ServiceProvider
from .checks import CacheCheck, DatabaseCheck, MailCheck, QueueCheck, SchedulerCheck, StorageCheck
from .commands import HEALTH_COMMANDS, HealthCommand
from .health import FAIL, OK, WARN, CheckResult, Health, Report, Result
from .http import HealthEndpoints, HealthServer


class HealthProvider(ServiceProvider):
    """Registra :class:`Health` (singleton) e il comando ``remige health``.

    :class:`Health` si riempie la prima volta che serve: con i controlli dei moduli presenti e
    con il metodo ``health()`` dei provider.
    """

    def register(self) -> None:
        self.app.singleton(Health, health_from_app)

    def boot(self) -> None:
        self.app.console.add(*HEALTH_COMMANDS)
        # un'impostazione HEALTH_ sbagliata ferma l'avvio, come quelle degli altri moduli,
        # invece di saltare fuori al primo controllo di salute
        _Settings.from_config(self.app.resolve(Config))


@dataclass(frozen=True)
class _Settings:
    """Le impostazioni ``HEALTH_``, lette e controllate tutte insieme."""

    timeout: float
    queue_max_wait: int
    schedule_max_delay: int
    mail: bool

    @classmethod
    def from_config(cls, config: Config) -> _Settings:
        timeout = config.get_float("HEALTH_TIMEOUT", 5.0)
        return cls(
            timeout=5.0 if timeout is None else timeout,
            queue_max_wait=config.get_int("HEALTH_QUEUE_MAX_WAIT", 300),
            schedule_max_delay=config.get_int("HEALTH_SCHEDULE_MAX_DELAY", 180),
            mail=config.get_bool("HEALTH_MAIL", False),
        )


def health_from_app(app: Application, config: Config) -> Health:
    """:class:`Health` con i controlli dei moduli che ci sono, poi quelli dei provider."""
    settings = _Settings.from_config(config)
    health = Health(app, timeout=settings.timeout)
    _builtin_checks(app, config, settings, health)
    for provider in app.providers:
        method = getattr(provider, "health", None)
        if callable(method):
            method(health)
    return health


def _builtin_checks(app: Application, config: Config, settings: _Settings, health: Health) -> None:
    from ..cache import Cache
    from ..database import Database
    from ..mail import Mailer, smtp_transports
    from ..queue import Queue
    from ..queue.queues import DatabaseQueue
    from ..schedule import Scheduler
    from ..storage import Storage

    registered = app.container.is_registered
    if registered(Database):
        health.check("database", DatabaseCheck(app.resolve(Database), config).check, critical=True)
    if registered(Storage):
        health.check("storage", StorageCheck(app.resolve(Storage)).check, critical=True)
    if registered(Cache):
        health.check("cache", CacheCheck(app.resolve(Cache)).check)
    if registered(Queue):
        queue = app.resolve(Queue)
        if isinstance(queue, DatabaseQueue):
            health.check("queue", QueueCheck(queue, settings.queue_max_wait).check)
    if registered(Scheduler):
        scheduler = app.resolve(Scheduler)
        # senza database lo scheduler non ricorda niente: non c'è nulla da guardare
        if scheduler.store is not None and scheduler.schedule.tasks:
            check = SchedulerCheck(
                scheduler.schedule, scheduler.store, settings.schedule_max_delay, scheduler.clock
            )
            health.check("scheduler", check.check)
    if settings.mail and registered(Mailer):
        servers = smtp_transports(app.resolve(Mailer).transport)
        if servers:
            health.check("mail", MailCheck(servers).check)


def health_of(app: Application) -> Health:
    """Lo :class:`Health` dell'applicazione.

    Raises:
        ConfigError: se manca :class:`HealthProvider`.
    """
    if not app.container.is_registered(Health):
        from .._activation import inactive

        raise ConfigError(
            inactive(app, "salute", "Servono i controlli di salute (health_app, --health-port)")
        )
    return app.resolve(Health)


def start_health_server(app: Application, port: int, alive: Callable[[], bool]) -> HealthServer:
    """Accende :class:`HealthServer` sulla porta ``port`` (per ``--health-port`` dei worker)."""
    endpoints = HealthEndpoints(health_of(app), app.config, alive)
    return HealthServer(endpoints, port).start()


__all__ = [
    "FAIL",
    "HEALTH_COMMANDS",
    "OK",
    "WARN",
    "CacheCheck",
    "CheckResult",
    "DatabaseCheck",
    "Health",
    "HealthCommand",
    "HealthEndpoints",
    "HealthProvider",
    "HealthServer",
    "MailCheck",
    "QueueCheck",
    "Report",
    "Result",
    "SchedulerCheck",
    "StorageCheck",
    "health_from_app",
    "health_of",
    "start_health_server",
]
