"""Lo scheduler: attività a orari fissi, scritte nel codice invece che nel crontab.

Le attività si scrivono nel metodo ``schedule()`` di un provider::

    class AppProvider(ServiceProvider):
        def schedule(self, schedule: Schedule) -> None:
            schedule.command("db:export backup.sql").daily_at("02:00")
            schedule.call(PulisciSessioni).every_fifteen_minutes()
            schedule.job(MandaReport(mese="corrente")).weekly_on("monday", "08:00")

e le lancia ``remige schedule:run``, chiamato ogni minuto da cron (o da un CronJob
Kubernetes), oppure ``remige schedule:work``, che resta acceso e fa da cron.

Impostazioni (variabili d'ambiente o ``.env``):

    ``SCHEDULE_TIMEZONE``  il fuso degli orari, es. ``Europe/Rome`` (default: quello del server)
    ``SCHEDULE_TABLE``     la tabella dei lucchetti di ``without_overlapping``
                           (default ``schedule_locks``; vuole il database)

Il pacchetto:

- ``cron.py``: :class:`Cron`, le espressioni cron;
- ``schedule.py``: :class:`Schedule` e le attività (:class:`Task`);
- ``runner.py``: :class:`Scheduler` (``schedule:run``) e :class:`ScheduleWorker` (``schedule:work``);
- ``locks.py``: :class:`ScheduleLocks`, i lucchetti nel database;
- ``commands.py``: ``schedule:run``, ``schedule:work``, ``schedule:list``, ``schedule:table``.
"""

from __future__ import annotations

from ...application import Application
from ...config import Config
from ...provider import ServiceProvider
from .commands import (
    SCHEDULE_COMMANDS,
    ScheduleListCommand,
    ScheduleRunCommand,
    ScheduleTableCommand,
    ScheduleWorkCommand,
)
from .cron import Cron
from .locks import LockTableError, ScheduleLocks
from .runner import Scheduler, ScheduleWorker, TaskResult
from .schedule import CallTask, CommandTask, JobTask, Schedule, Task


class ScheduleProvider(ServiceProvider):
    """Registra :class:`Schedule` e :class:`Scheduler`, e i comandi ``schedule:*``.

    Lo :class:`Schedule` si riempie con il metodo ``schedule()`` dei provider.
    """

    def register(self) -> None:
        self.app.singleton(Schedule, schedule_from_providers)
        self.app.singleton(Scheduler, scheduler_from_app)

    def boot(self) -> None:
        self.app.console.add(*SCHEDULE_COMMANDS)
        # legge subito le attività: un orario sbagliato o un'opzione senza database ferma l'avvio
        self.app.resolve(Scheduler).check()


def schedule_from_providers(app: Application, config: Config) -> Schedule:
    """Lo :class:`Schedule`, riempito dal metodo ``schedule()`` di ogni provider che ce l'ha."""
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
    """Lo :class:`Scheduler`, con i lucchetti nel database se c'è il modulo database."""
    from ..database import Database

    locks = None
    if app.container.is_registered(Database):
        locks = ScheduleLocks(app.resolve(Database), config.get_str("SCHEDULE_TABLE", "schedule_locks"))
    return Scheduler(app, app.resolve(Schedule), locks)


__all__ = [
    "SCHEDULE_COMMANDS",
    "CallTask",
    "CommandTask",
    "Cron",
    "JobTask",
    "LockTableError",
    "Schedule",
    "ScheduleListCommand",
    "ScheduleLocks",
    "ScheduleProvider",
    "ScheduleRunCommand",
    "ScheduleTableCommand",
    "ScheduleWorkCommand",
    "ScheduleWorker",
    "Scheduler",
    "Task",
    "TaskResult",
]
