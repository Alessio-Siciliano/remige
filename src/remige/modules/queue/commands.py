"""The queue commands: ``queue:work``, ``queue:table``, ``queue:failed``, ``make:job``, ..."""

from __future__ import annotations

import argparse
import logging
import re
import signal
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from typing import Any

from ...application import Application
from ...config import Config
from ...console import Command
from .._generate import make_class_file
from ..database.migrations import MigrationCreator
from .queues import DatabaseQueue, Queue
from .worker import Worker, WorkerOptions, logger

STUBS = Path(__file__).parent / "stubs"


class _DatabaseQueueCommand(Command):
    """A command that needs the queue in the database (``QUEUE_DRIVER=database``)."""

    def __init__(self, queue: Queue) -> None:
        self.queue = queue

    def handle(self, args: argparse.Namespace) -> int:
        if not isinstance(self.queue, DatabaseQueue):
            print(
                f"Error: `{self.name}` needs the queue in the database: set QUEUE_DRIVER=database "
                f"(the queue is now {type(self.queue).__name__})."
            )
            return 1
        return self.run(self.queue, args)

    def run(self, queue: DatabaseQueue, args: argparse.Namespace) -> int:
        raise NotImplementedError(f"{type(self).__name__} must implement run().")


class QueueWorkCommand(_DatabaseQueueCommand):
    name = "queue:work"
    help = "Run the queued jobs one at a time, until you stop it"

    def __init__(self, queue: Queue, app: Application) -> None:
        super().__init__(queue)
        self.app = app

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--queue",
            metavar="QUEUES",
            help="the queues to serve, by priority, separated by commas (default: QUEUE_NAME)",
        )
        parser.add_argument(
            "--sleep",
            type=float,
            default=3.0,
            metavar="SECONDS",
            help="seconds to wait when the queue is empty (default 3)",
        )
        parser.add_argument("--once", action="store_true", help="run a single job and exit")
        parser.add_argument("--stop-when-empty", action="store_true", help="exit when the queue is empty")
        parser.add_argument("--max-jobs", type=int, default=0, metavar="N", help="exit after N jobs")
        parser.add_argument(
            "--max-time", type=float, default=0, metavar="SECONDS", help="exit after these seconds"
        )
        add_health_port(parser)

    def run(self, queue: DatabaseQueue, args: argparse.Namespace) -> int:
        names = [name.strip() for name in (args.queue or queue.default_queue).split(",") if name.strip()]
        options = WorkerOptions(
            queues=names,
            sleep=args.sleep,
            stop_when_empty=args.stop_when_empty,
            max_jobs=1 if args.once else args.max_jobs,
            max_time=args.max_time,
        )
        worker = Worker(self.app, queue)
        with health_server(self.app, args.health_port, worker.alive, worker.stop) as stop:
            _on_stop_signals(stop, say=_said(logger, "remige.worker.stopping"))
            logger.info(
                "Worker started on the queues: %s. Ctrl+C to stop it.",
                ", ".join(names),
                extra={"event.name": "remige.worker.started", "remige.worker.queues": names},
            )
            processed = worker.run(options)
        logger.info(
            "Worker stopped: %s %s run.",
            processed,
            "job" if processed == 1 else "jobs",
            extra={"event.name": "remige.worker.stopped", "remige.worker.processed": processed},
        )
        return 0


def add_health_port(parser: argparse.ArgumentParser) -> None:
    """The ``--health-port`` option, shared by ``queue:work`` and ``schedule:work``."""
    parser.add_argument(
        "--health-port",
        type=int,
        metavar="PORT",
        help="answer /livez, /readyz and /healthz on this port (for Kubernetes probes)",
    )


@contextmanager
def health_server(
    app: Application, port: int | None, alive: Callable[[], bool], stop: Callable[[], None]
) -> Iterator[Callable[[], None]]:
    """With ``port``, turns on the health check server for the duration of the block.

    Returns the function to call on shutdown: it calls ``stop`` and, from then on, ``/readyz``
    answers 503.
    """
    if port is None:
        yield stop
        return
    from ..health import _start_health_server

    server = _start_health_server(app, port, alive)
    logging.getLogger("remige.health").info(
        "Health checks on :%s (/livez, /readyz, /healthz).",
        server.port,
        extra={"event.name": "remige.health.listening", "remige.health.port": server.port},
    )

    def stopping() -> None:
        server.endpoints.health.drain()
        stop()

    try:
        yield stopping
    finally:
        server.stop()


def _said(log: logging.Logger, event: str) -> Callable[[str], None]:
    """A function that writes a message at ``INFO`` with its ``event.name``: for ``say``."""
    return lambda message: log.info(message, extra={"event.name": event})


def _on_stop_signals(
    stop: Any,
    message: str = "Stop requested: finishing the current job.",
    say: Callable[[str], None] = print,
) -> None:
    """SIGTERM (Docker, Kubernetes, systemd) and SIGINT (Ctrl+C): finish the current work and exit.

    ``say`` writes ``message``: the worker passes it to its logger.
    """

    def handler(signum: int, frame: FrameType | None) -> None:
        say(message)
        stop()

    for name in ("SIGTERM", "SIGINT"):
        try:
            signal.signal(getattr(signal, name), handler)
        except ValueError:  # not in the main thread (e.g. in tests): no handler
            return


class QueueTableCommand(Command):
    name = "queue:table"
    help = "Create the migration of the jobs and failed_jobs tables"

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
        stubs = self.config.get_path("STUBS_PATH", "stubs")
        stub = stubs / "queue.tables.stub"
        template = (stub if stub.is_file() else STUBS / "queue.tables.stub").read_text(encoding="utf-8")
        values = {
            "table": self.config.get_str("QUEUE_TABLE", "jobs"),
            "failed_table": self.config.get_str("QUEUE_FAILED_TABLE", "failed_jobs"),
        }
        content = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: values[m[1]], template)
        file = MigrationCreator(path).write("create_jobs_table", content)
        print(f"Created: {file}")
        print("Next: remige migrate")
        return 0


class QueueFailedCommand(_DatabaseQueueCommand):
    name = "queue:failed"
    help = "List the failed jobs"

    def run(self, queue: DatabaseQueue, args: argparse.Namespace) -> int:
        db = queue.database.connect()
        try:
            failed = queue.failed(db)
        finally:
            db.close()
        if not failed:
            print("No failed jobs.")
            return 0
        for job in failed:
            when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(job.failed_at))
            reason = job.exception.strip().splitlines()[-1] if job.exception.strip() else ""
            print(f"#{job.id:<5} {when}  {job.queue:<10} {job.name}")
            print(f"       {reason}")
        count = f"{len(failed)} failed " + ("job" if len(failed) == 1 else "jobs")
        print(f"\n{count}. To retry them: remige queue:retry <id> (or: all)")
        return 0


class QueueRetryCommand(_DatabaseQueueCommand):
    name = "queue:retry"
    help = "Put the given failed jobs (or all) back on the queue"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "ids", nargs="+", metavar="ID", help="the ids from queue:failed, or 'all' for all of them"
        )

    def run(self, queue: DatabaseQueue, args: argparse.Namespace) -> int:
        if "all" in args.ids:
            ids = None
        else:
            try:
                ids = [int(value) for value in args.ids]
            except ValueError:
                print("Error: the ids are numbers (the ones from `remige queue:failed`), or 'all'.")
                return 2
        db = queue.database.connect()
        try:
            count = queue.retry(db, ids)
        finally:
            db.close()
        print(f"Put back on the queue: {count}.")
        return 0


class QueueForgetCommand(_DatabaseQueueCommand):
    name = "queue:forget"
    help = "Delete a failed job"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("id", type=int, help="the id from queue:failed")

    def run(self, queue: DatabaseQueue, args: argparse.Namespace) -> int:
        db = queue.database.connect()
        try:
            deleted = queue.forget(db, args.id)
        finally:
            db.close()
        print(f"Deleted the failed job #{args.id}." if deleted else f"No failed job #{args.id}.")
        return 0 if deleted else 1


class QueueFlushCommand(_DatabaseQueueCommand):
    name = "queue:flush"
    help = "Delete all the failed jobs"

    def run(self, queue: DatabaseQueue, args: argparse.Namespace) -> int:
        db = queue.database.connect()
        try:
            count = queue.flush(db)
        finally:
            db.close()
        print(f"Deleted {count} failed " + ("job." if count == 1 else "jobs."))
        return 0


class MakeJobCommand(Command):
    name = "make:job"
    help = "Create the file of a new job"

    def __init__(self, config: Config) -> None:
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("name", help="the name of the class, e.g. SendReport")
        parser.add_argument("--path", metavar="FOLDER", help="folder of the jobs (default: JOBS_PATH)")

    def handle(self, args: argparse.Namespace) -> int:
        folder = Path(args.path) if args.path else self.config.get_path("JOBS_PATH", "app/jobs")
        try:
            file = make_class_file(
                folder, args.name, STUBS / "job.stub", {}, "job", self.config.get_path("STUBS_PATH", "stubs")
            )
        except ValueError as exc:
            print(f"Error: {exc}")
            return 1
        print(f"Created: {file}")
        return 0


#: the queue commands, registered by :class:`QueueProvider`.
QUEUE_COMMANDS: tuple[type[Command], ...] = (
    QueueWorkCommand,
    QueueTableCommand,
    QueueFailedCommand,
    QueueRetryCommand,
    QueueForgetCommand,
    QueueFlushCommand,
    MakeJobCommand,
)
