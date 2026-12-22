"""The scheduler commands: ``schedule:run``, ``schedule:work``, ``schedule:list``,
``schedule:table`` and ``schedule:prune``."""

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
    help = "Run the tasks due this minute and exit (to launch every minute, e.g. with cron)"

    def __init__(self, scheduler: Scheduler) -> None:
        self.scheduler = scheduler

    def handle(self, args: argparse.Namespace) -> int:
        try:
            results = self.scheduler.run()
        except ConfigError as exc:
            print(f"Error: {exc}")
            return 1
        if not results:
            logger.debug(
                "No tasks to run at %s.",
                f"{self.scheduler.clock():%H:%M}",
                extra={"event.name": "remige.scheduler.idle"},
            )
        # 1 if something failed: a Kubernetes CronJob marks it as failed
        return 1 if any(result.status == "failed" for result in results) else 0


class ScheduleWorkCommand(Command):
    name = "schedule:work"
    help = "Stay on and run the tasks at the start of every minute (instead of cron)"

    def __init__(self, scheduler: Scheduler) -> None:
        self.scheduler = scheduler

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        add_health_port(parser)

    def handle(self, args: argparse.Namespace) -> int:
        try:
            self.scheduler.check()
        except ConfigError as exc:
            print(f"Error: {exc}")
            return 1
        worker = ScheduleWorker(self.scheduler)
        with health_server(self.scheduler.app, args.health_port, worker.alive, worker.stop) as stop:
            _on_stop_signals(
                stop,
                "Stop requested: waiting for the running tasks.",
                say=_said(logger, "remige.scheduler.stopping"),
            )
            logger.info(
                "Scheduler started: checking the tasks at the start of every minute. Ctrl+C to stop it.",
                extra={"event.name": "remige.scheduler.started"},
            )
            worker.run()
        logger.info("Scheduler stopped.", extra={"event.name": "remige.scheduler.stopped"})
        return 0


class ScheduleListCommand(Command):
    name = "schedule:list"
    help = "List the tasks, with their schedule and next run"

    def __init__(self, schedule: Schedule, scheduler: Scheduler) -> None:
        self.schedule = schedule
        self.scheduler = scheduler

    def handle(self, args: argparse.Namespace) -> int:
        if not self.schedule._tasks:
            print("No tasks: add the method `schedule(self, schedule)` to a provider.")
            return 0
        now = self.scheduler.clock()
        rows = []
        for task in self.schedule._tasks:
            try:
                upcoming = f"{task._next_run(now, self.schedule._timezone):%Y-%m-%d %H:%M}"
            except ValueError:
                upcoming = "never"
            options = task._options()
            suffix = f"   ({', '.join(options)})" if options else ""
            rows.append((task._expression, upcoming, task.title + suffix))
        width = max(len(row[0]) for row in rows)
        print(f"{'Schedule':<{width}}  {'Next':<16}  Task")
        for expression, upcoming, title in rows:
            print(f"{expression:<{width}}  {upcoming:<16}  {title}")
        self._notices(int(now.timestamp()))
        return 0

    def _notices(self, now: int) -> None:
        """Warns if the tasks table is missing or has rows of tasks removed from the code."""
        store = self.scheduler.store
        if store is None:
            return
        try:
            stale = store.stale((task._key for task in self.schedule._tasks), now)
        except ScheduleTableError as exc:
            print(f"\nWarning: {exc}")
            return
        if stale:
            print(
                f"\n{len(stale)} {'row' if len(stale) == 1 else 'rows'} of tasks that no longer exist: "
                "remige schedule:prune"
            )


class ScheduleTableCommand(Command):
    name = "schedule:table"
    help = "Create the migration of the tasks table (their state and the locks)"

    def __init__(self, config: Config) -> None:
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--path", metavar="FOLDER", help="folder of the migrations (default: MIGRATIONS_PATH)"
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
        print(f"Created: {file}")
        print("Next: remige migrate")
        return 0


class SchedulePruneCommand(Command):
    name = "schedule:prune"
    help = "Delete the rows of tasks that are no longer in the code"

    def __init__(self, schedule: Schedule, scheduler: Scheduler, config: Config) -> None:
        self.schedule = schedule
        self.scheduler = scheduler
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--force", action="store_true", help="don't ask for confirmation in production")

    def handle(self, args: argparse.Namespace) -> int:
        store = self.scheduler.store
        if store is None:
            print("Nothing to prune: without the database the scheduler has no table.")
            return 0
        now = int(self.scheduler.clock().timestamp())
        keys = [task._key for task in self.schedule._tasks]
        try:
            stale = store.stale(keys, now)
        except ScheduleTableError as exc:
            print(f"Error: {exc}")
            return 1
        if not stale:
            print("Nothing to prune: every row belongs to a task that exists.")
            return 0
        print("Rows of tasks that no longer exist:")
        for state in stale:
            print(f"  {state.expression:<14} {state.title}")
        if not args.force and not production_confirmed(self.config):
            print("Nothing deleted.")
            return 1
        removed = store.prune(keys, now)
        print(f"Deleted: {len(removed)}.")
        return 0


SCHEDULE_COMMANDS: tuple[type[Command], ...] = (
    ScheduleRunCommand,
    ScheduleWorkCommand,
    ScheduleListCommand,
    ScheduleTableCommand,
    SchedulePruneCommand,
)
