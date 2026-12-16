"""Health checks: ``remige health``, and ``/livez``, ``/readyz``, ``/healthz`` for Kubernetes.

Turn it on with :class:`HealthProvider` (in the application's list of providers). Remige checks its
own modules by itself; your checks go in the ``health()`` method of a provider::

    class AppProvider(ServiceProvider):
        def health(self, health: Health) -> None:
            health.check("payments", Payments, critical=True)

Settings (environment variables or ``.env``):

    ``HEALTH_TIMEOUT``             the most seconds a check can take (default 5)
    ``HEALTH_TOKEN``               in production, who sends it sees the details of ``/healthz``
    ``HEALTH_QUEUE_MAX_WAIT``      seconds after which a waiting job is late (300)
    ``HEALTH_SCHEDULE_MAX_DELAY``  seconds of tolerance for a scheduler task (180)
    ``HEALTH_MAIL``                ``true`` to check the SMTP server too (default no)

The package:

- ``health.py``: :class:`Health`, :class:`Result` and the :class:`Report`;
- ``checks.py``: the checks of Remige's modules;
- ``http.py``: :class:`HealthEndpoints` (the three responses) and :class:`HealthServer`;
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
    """Registers :class:`Health` (singleton) and the ``remige health`` command.

    :class:`Health` fills up the first time it's needed: with the checks of the modules that are
    there and with the ``health()`` method of the providers.
    """

    def register(self) -> None:
        self.app.singleton(Health, health_from_app)

    def boot(self) -> None:
        self.app.console.add(*HEALTH_COMMANDS)
        # a wrong HEALTH_ setting stops the startup, like those of the other modules,
        # instead of showing up at the first health check
        _Settings.from_config(self.app.resolve(Config))


@dataclass(frozen=True)
class _Settings:
    """The ``HEALTH_`` settings, read and checked all together."""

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
    """:class:`Health` with the checks of the modules that are there, then those of the providers."""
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
        # without a database the scheduler remembers nothing: there's nothing to look at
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
    """The application's :class:`Health`.

    Raises:
        ConfigError: if :class:`HealthProvider` is missing.
    """
    if not app.container.is_registered(Health):
        from .._activation import inactive

        raise ConfigError(inactive(app, "health", "Health checks are needed (health_app, --health-port)"))
    return app.resolve(Health)


def start_health_server(app: Application, port: int, alive: Callable[[], bool]) -> HealthServer:
    """Starts :class:`HealthServer` on port ``port`` (for the workers' ``--health-port``)."""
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
