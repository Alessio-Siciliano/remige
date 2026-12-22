"""The scheduler provider: the :class:`Schedule` of the providers and the :class:`Scheduler`."""

from __future__ import annotations

from ...application import Application
from ...config import Config
from ...provider import ServiceProvider
from .commands import SCHEDULE_COMMANDS
from .runner import Scheduler
from .schedule import Schedule
from .state import ScheduleStore


class ScheduleProvider(ServiceProvider):
    """Registers :class:`Schedule` and :class:`Scheduler`, and the ``schedule:*`` commands.

    The :class:`Schedule` is filled by the ``schedule()`` method of the providers.
    """

    def register(self) -> None:
        self.app.singleton(Schedule, schedule_from_providers)
        self.app.singleton(Scheduler, scheduler_from_app)

    def boot(self) -> None:
        self.app.console.add(*SCHEDULE_COMMANDS)
        # reads the tasks right away: a wrong time or an option without the database stops the startup
        self.app.resolve(Scheduler).check()


def schedule_from_providers(app: Application, config: Config) -> Schedule:
    """The :class:`Schedule`, filled by the ``schedule()`` method of every provider that has one."""
    schedule = Schedule(
        environment=config.get_str("APP_ENV", "local"),
        timezone=config.get("SCHEDULE_TIMEZONE") or None,
    )
    for provider in app.providers:
        method = getattr(provider, "schedule", None)
        if callable(method):
            method(schedule)
    return schedule


def scheduler_from_app(app: Application, config: Config) -> Scheduler:
    """The :class:`Scheduler`, with the state and the locks in the database if the database module is on."""
    return Scheduler(app, app.resolve(Schedule), store_from_app(app, config))


def store_from_app(app: Application, config: Config) -> ScheduleStore | None:
    """The :class:`ScheduleStore` on the ``SCHEDULE_TABLE`` table, or ``None`` without the database."""
    from ..database import Database

    if not app.container.is_registered(Database):
        return None
    return ScheduleStore(app.resolve(Database), config.get_str("SCHEDULE_TABLE", "scheduled_tasks"))
