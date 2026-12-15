"""I comandi dello scheduler: ``schedule:run``, ``schedule:work``, ``schedule:list``,
``schedule:table`` e ``schedule:prune``."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from ...config import Config
from ...console import Command, production_confirmed
from ...exceptions import ConfigError
from ..database.migrations import MigrationCreator
from ..queue.commands import _on_stop_signals, _said, add_health_port, health_server
from .runner import Scheduler, ScheduleWorker, logger
from .schedule import Schedule
from .state import ScheduleTableError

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
            logger.debug(
                "Nessuna attività da eseguire alle %s.",
                f"{self.scheduler.clock():%H:%M}",
                extra={"event.name": "remige.scheduler.idle"},
            )
        # 1 se qualcosa è fallito: un CronJob Kubernetes lo segna come fallito
        return 1 if any(result.status == "fallito" for result in results) else 0


class ScheduleWorkCommand(Command):
    name = "schedule:work"
    help = "Resta acceso e lancia le attività all'inizio di ogni minuto (al posto di cron)"

    def __init__(self, scheduler: Scheduler) -> None:
        self.scheduler = scheduler

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        add_health_port(parser)

    def handle(self, args: argparse.Namespace) -> int:
        try:
            self.scheduler.check()
        except ConfigError as exc:
            print(exc)
            return 1
        worker = ScheduleWorker(self.scheduler)
        with health_server(self.scheduler.app, args.health_port, worker.alive, worker.stop) as stop:
            _on_stop_signals(
                stop,
                "Arresto richiesto: aspetto le attività in corso.",
                say=_said(logger, "remige.scheduler.stopping"),
            )
            logger.info(
                "Scheduler avviato: controllo le attività all'inizio di ogni minuto. Ctrl+C per fermarlo.",
                extra={"event.name": "remige.scheduler.started"},
            )
            worker.run()
        logger.info("Scheduler fermato.", extra={"event.name": "remige.scheduler.stopped"})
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
        self._notices(int(now.timestamp()))
        return 0

    def _notices(self, now: int) -> None:
        """Avvisa se la tabella delle attività manca o ha righe di attività tolte dal codice."""
        store = self.scheduler.store
        if store is None:
            return
        try:
            stale = store.stale((task.key for task in self.schedule.tasks), now)
        except ScheduleTableError as exc:
            print(f"\nAttenzione: {exc}")
            return
        if stale:
            print(
                f"\n{len(stale)} {'riga' if len(stale) == 1 else 'righe'} di attività che non esistono "
                "più: remige schedule:prune"
            )


class ScheduleTableCommand(Command):
    name = "schedule:table"
    help = "Crea la migrazione della tabella con lo stato delle attività (e i lucchetti)"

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
        values = {"table": self.config.get_str("SCHEDULE_TABLE", "scheduled_tasks")}
        content = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: values[m[1]], template)
        file = MigrationCreator(path).write("create_scheduled_tasks_table", content)
        print(f"Creato: {file}")
        print("Ora: remige migrate")
        return 0


class SchedulePruneCommand(Command):
    name = "schedule:prune"
    help = "Cancella dalla tabella le righe delle attività che non sono più nel codice"

    def __init__(self, schedule: Schedule, scheduler: Scheduler, config: Config) -> None:
        self.schedule = schedule
        self.scheduler = scheduler
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--force", action="store_true", help="in produzione, non chiede conferma")

    def handle(self, args: argparse.Namespace) -> int:
        store = self.scheduler.store
        if store is None:
            print("Niente da pulire: senza database lo scheduler non ha una tabella.")
            return 0
        now = int(self.scheduler.clock().timestamp())
        keys = [task.key for task in self.schedule.tasks]
        try:
            stale = store.stale(keys, now)
        except ScheduleTableError as exc:
            print(exc)
            return 1
        if not stale:
            print("Niente da pulire: ogni riga è di un'attività che esiste.")
            return 0
        print("Righe di attività che non esistono più:")
        for state in stale:
            print(f"  {state.expression:<14} {state.title}")
        if not args.force and not production_confirmed(self.config):
            print("Non ho cancellato niente.")
            return 1
        removed = store.prune(keys, now)
        print(f"Cancellate: {len(removed)}.")
        return 0


SCHEDULE_COMMANDS: tuple[type[Command], ...] = (
    ScheduleRunCommand,
    ScheduleWorkCommand,
    ScheduleListCommand,
    ScheduleTableCommand,
    SchedulePruneCommand,
)
