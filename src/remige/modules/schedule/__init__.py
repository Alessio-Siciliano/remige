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
- ``provider.py``: :class:`ScheduleProvider`;
- ``commands.py``: ``schedule:run``, ``schedule:work``, ``schedule:list``, ``schedule:table``,
  ``schedule:prune``.
"""

from __future__ import annotations

from .cron import Cron
from .provider import ScheduleProvider
from .schedule import Schedule, Task

__all__ = ["ScheduleProvider", "Schedule", "Task", "Cron"]
