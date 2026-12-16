"""The scheduler: tasks at fixed times, written in code instead of in the crontab.

Tasks are written in the ``schedule()`` method of a provider::

    class AppProvider(ServiceProvider):
        def schedule(self, schedule: Schedule) -> None:
            schedule.command("db:export backup.sql").daily_at("02:00")
            schedule.call(ClearSessions).every_fifteen_minutes()
            schedule.job(SendReport(month="current")).weekly_on("monday", "08:00")

and ``remige schedule:run`` runs them, called every minute by cron (or by a Kubernetes
CronJob), or ``remige schedule:work``, which stays on and acts as cron.

Settings (environment variables or ``.env``):

    ``SCHEDULE_TIMEZONE``  the time zone of the times, e.g. ``Europe/Rome`` (default: the server's)
    ``SCHEDULE_TABLE``     the table with the state of the tasks and the locks of
                           ``without_overlapping`` (default ``scheduled_tasks``; needs the database)

The package:

- ``cron.py``: :class:`Cron`, the cron expressions;
- ``schedule.py``: :class:`Schedule` and the tasks (:class:`Task`);
- ``runner.py``: :class:`Scheduler` (``schedule:run``) and :class:`ScheduleWorker` (``schedule:work``);
- ``state.py``: :class:`ScheduleStore`, the state of the tasks and the locks in the database;
- ``commands.py``: ``schedule:run``, ``schedule:work``, ``schedule:list``, ``schedule:table``,
  ``schedule:prune``.
"""

from __future__ import annotations

from ...application import Application
from ...config import Config
from ...provider import ServiceProvider
from .commands import (
    SCHEDULE_COMMANDS,
    ScheduleListCommand,
    SchedulePruneCommand,
    ScheduleRunCommand,
    ScheduleTableCommand,
    ScheduleWorkCommand,
)
from .cron import Cron
from .runner import Scheduler, ScheduleWorker, TaskResult
from .schedule import CallTask, CommandTask, JobTask, Schedule, Task
from .state import ScheduleStore, ScheduleTableError, TaskState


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


__all__ = [
    "SCHEDULE_COMMANDS",
    "CallTask",
    "CommandTask",
    "Cron",
    "JobTask",
    "Schedule",
    "ScheduleListCommand",
    "ScheduleProvider",
    "SchedulePruneCommand",
    "ScheduleRunCommand",
    "ScheduleStore",
    "ScheduleTableError",
    "ScheduleTableCommand",
    "ScheduleWorkCommand",
    "ScheduleWorker",
    "Scheduler",
    "Task",
    "TaskResult",
    "TaskState",
]
