"""I comandi dello scheduler: ``schedule:run``, ``schedule:work``, ``schedule:list``, ``schedule:table``."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from ...config import Config
from ...console import Command
from ...exceptions import ConfigError
from ..database.migrations import MigrationCreator
from ..queue.commands import _on_stop_signals
from .runner import Scheduler, ScheduleWorker
from .schedule import Schedule

STUBS = Path(__file__).parent / "stubs"


class ScheduleRunCommand(Command):
    name = "schedule:run"
    help = "Esegue le attività di questo minuto ed esce (da lanciare ogni minuto, es. con cron)"

    def __init__(self, scheduler: Scheduler) -> None:
        self.scheduler = scheduler

    def handle(self, args: argparse.Namespace) -> int:
        try:
            results = self.scheduler.run()
        except ConfigError as exc:
            print(exc)
            return 1
        if not results:
            print(f"Nessuna attività da eseguire alle {self.scheduler.clock():%H:%M}.")
        # 1 se qualcosa è fallito: un CronJob Kubernetes lo segna come fallito
        return 1 if any(result.status == "fallito" for result in results) else 0


class ScheduleWorkCommand(Command):
    name = "schedule:work"
    help = "Resta acceso e lancia le attività all'inizio di ogni minuto (al posto di cron)"

    def __init__(self, scheduler: Scheduler) -> None:
        self.scheduler = scheduler

    def handle(self, args: argparse.Namespace) -> int:
        try:
            self.scheduler.check()
        except ConfigError as exc:
            print(exc)
            return 1
        worker = ScheduleWorker(self.scheduler)
        _on_stop_signals(worker.stop, "Arresto richiesto: aspetto le attività in corso.")
        print("Scheduler avviato: controllo le attività all'inizio di ogni minuto. Ctrl+C per fermarlo.")
        worker.run()
        print("Scheduler fermato.")
        return 0


class ScheduleListCommand(Command):
    name = "schedule:list"
    help = "Elenca le attività, con il loro orario e la prossima esecuzione"

    def __init__(self, schedule: Schedule, scheduler: Scheduler) -> None:
        self.schedule = schedule
        self.scheduler = scheduler

    def handle(self, args: argparse.Namespace) -> int:
        if not self.schedule.tasks:
            print("Nessuna attività: aggiungi il metodo `schedule(self, schedule)` a un provider.")
            return 0
        now = self.scheduler.clock()
        rows = []
        for task in self.schedule.tasks:
            try:
                upcoming = f"{task.next_run(now, self.schedule.timezone):%Y-%m-%d %H:%M}"
            except ValueError:
                upcoming = "mai"
            options = task.options()
            suffix = f"   ({', '.join(options)})" if options else ""
            rows.append((task.expression, upcoming, task.title + suffix))
        width = max(len(row[0]) for row in rows)
        print(f"{'Quando':<{width}}  {'Prossima':<16}  Attività")
        for expression, upcoming, title in rows:
            print(f"{expression:<{width}}  {upcoming:<16}  {title}")
        return 0


class ScheduleTableCommand(Command):
    name = "schedule:table"
    help = "Crea la migrazione della tabella dei lucchetti di without_overlapping()"

    def __init__(self, config: Config) -> None:
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--path", metavar="CARTELLA", help="cartella delle migrazioni (default: MIGRATIONS_PATH)"
        )

    def handle(self, args: argparse.Namespace) -> int:
        path = (
            Path(args.path) if args.path else self.config.get_path("MIGRATIONS_PATH", "database/migrations")
        )
        stub = self.config.get_path("STUBS_PATH", "stubs") / "schedule.table.stub"
        template = (stub if stub.is_file() else STUBS / "schedule.table.stub").read_text(encoding="utf-8")
        values = {"table": self.config.get_str("SCHEDULE_TABLE", "schedule_locks")}
        content = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: values[m[1]], template)
        file = MigrationCreator(path).write("create_schedule_locks_table", content)
        print(f"Creato: {file}")
        print("Ora: remige migrate")
        return 0


SCHEDULE_COMMANDS: tuple[type[Command], ...] = (
    ScheduleRunCommand,
    ScheduleWorkCommand,
    ScheduleListCommand,
    ScheduleTableCommand,
)
