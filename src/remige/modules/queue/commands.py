"""I comandi della coda: ``queue:work``, ``queue:table``, ``queue:failed``, ``make:job``, ..."""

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
    """Un comando che vuole la coda nel database (``QUEUE_DRIVER=database``)."""

    def __init__(self, queue: Queue) -> None:
        self.queue = queue

    def handle(self, args: argparse.Namespace) -> int:
        if not isinstance(self.queue, DatabaseQueue):
            print(
                f"`{self.name}` serve con la coda nel database: imposta QUEUE_DRIVER=database "
                f"(ora la coda è {type(self.queue).__name__})."
            )
            return 1
        return self.run(self.queue, args)

    def run(self, queue: DatabaseQueue, args: argparse.Namespace) -> int:
        raise NotImplementedError(f"{type(self).__name__} deve implementare run().")


class QueueWorkCommand(_DatabaseQueueCommand):
    name = "queue:work"
    help = "Esegue i job in coda, uno dopo l'altro, finché non lo fermi"

    def __init__(self, queue: Queue, app: Application) -> None:
        super().__init__(queue)
        self.app = app

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--queue",
            metavar="CODE",
            help="le code da servire, in ordine di priorità, separate da virgole (default: QUEUE_NAME)",
        )
        parser.add_argument(
            "--sleep", type=float, default=3.0, metavar="SECONDI", help="attesa a coda vuota (default 3)"
        )
        parser.add_argument("--once", action="store_true", help="esegue un solo job ed esce")
        parser.add_argument("--stop-when-empty", action="store_true", help="esce quando la coda è vuota")
        parser.add_argument("--max-jobs", type=int, default=0, metavar="N", help="esce dopo N job")
        parser.add_argument(
            "--max-time", type=float, default=0, metavar="SECONDI", help="esce dopo questi secondi"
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
                "Worker avviato sulle code: %s. Ctrl+C per fermarlo.",
                ", ".join(names),
                extra={"event.name": "remige.worker.started", "remige.worker.queues": names},
            )
            processed = worker.run(options)
        logger.info(
            "Worker fermato: %s job %s.",
            processed,
            "eseguito" if processed == 1 else "eseguiti",
            extra={"event.name": "remige.worker.stopped", "remige.worker.processed": processed},
        )
        return 0


def add_health_port(parser: argparse.ArgumentParser) -> None:
    """L'opzione ``--health-port``, comune a ``queue:work`` e ``schedule:work``."""
    parser.add_argument(
        "--health-port",
        type=int,
        metavar="PORTA",
        help="risponde a /livez, /readyz e /healthz su questa porta (per le sonde di Kubernetes)",
    )


@contextmanager
def health_server(
    app: Application, port: int | None, alive: Callable[[], bool], stop: Callable[[], None]
) -> Iterator[Callable[[], None]]:
    """Con ``port``, accende il server dei controlli di salute per la durata del blocco.

    Restituisce la funzione da chiamare all'arresto: chiama ``stop`` e, da lì, ``/readyz``
    risponde 503.
    """
    if port is None:
        yield stop
        return
    from ..health import start_health_server

    server = start_health_server(app, port, alive)
    logging.getLogger("remige.health").info(
        "Controlli di salute su :%s (/livez, /readyz, /healthz).",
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
    """Una funzione che scrive un messaggio a ``INFO`` con il suo ``event.name``: per ``say``."""
    return lambda message: log.info(message, extra={"event.name": event})


def _on_stop_signals(
    stop: Any,
    message: str = "Arresto richiesto: finisco il job in corso.",
    say: Callable[[str], None] = print,
) -> None:
    """SIGTERM (Docker, Kubernetes, systemd) e SIGINT (Ctrl+C): finisce il lavoro in corso ed esce.

    ``say`` scrive ``message``: il worker lo passa al suo logger.
    """

    def handler(signum: int, frame: FrameType | None) -> None:
        say(message)
        stop()

    for name in ("SIGTERM", "SIGINT"):
        try:
            signal.signal(getattr(signal, name), handler)
        except ValueError:  # non nel thread principale (es. nei test): nessun gestore
            return


class QueueTableCommand(Command):
    name = "queue:table"
    help = "Crea la migrazione delle tabelle della coda (jobs e failed_jobs)"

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
        stubs = self.config.get_path("STUBS_PATH", "stubs")
        stub = stubs / "queue.tables.stub"
        template = (stub if stub.is_file() else STUBS / "queue.tables.stub").read_text(encoding="utf-8")
        values = {
            "table": self.config.get_str("QUEUE_TABLE", "jobs"),
            "failed_table": self.config.get_str("QUEUE_FAILED_TABLE", "failed_jobs"),
        }
        content = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: values[m[1]], template)
        file = MigrationCreator(path).write("create_jobs_table", content)
        print(f"Creato: {file}")
        print("Ora: remige migrate")
        return 0


class QueueFailedCommand(_DatabaseQueueCommand):
    name = "queue:failed"
    help = "Elenca i job falliti"

    def run(self, queue: DatabaseQueue, args: argparse.Namespace) -> int:
        db = queue.database.connect()
        try:
            failed = queue.failed(db)
        finally:
            db.close()
        if not failed:
            print("Nessun job fallito.")
            return 0
        for job in failed:
            when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(job.failed_at))
            reason = job.exception.strip().splitlines()[-1] if job.exception.strip() else ""
            print(f"#{job.id:<5} {when}  {job.queue:<10} {job.name}")
            print(f"       {reason}")
        count = f"{len(failed)} job " + ("fallito" if len(failed) == 1 else "falliti")
        print(f"\n{count}. Per riprovarli: remige queue:retry <id> (o: all)")
        return 0


class QueueRetryCommand(_DatabaseQueueCommand):
    name = "queue:retry"
    help = "Rimette in coda i job falliti indicati (o tutti)"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("ids", nargs="+", metavar="ID", help="gli id di queue:failed, o 'all' per tutti")

    def run(self, queue: DatabaseQueue, args: argparse.Namespace) -> int:
        if "all" in args.ids:
            ids = None
        else:
            try:
                ids = [int(value) for value in args.ids]
            except ValueError:
                print("Gli id sono numeri (quelli di `remige queue:failed`), oppure 'all'.")
                return 2
        db = queue.database.connect()
        try:
            count = queue.retry(db, ids)
        finally:
            db.close()
        print(f"Rimessi in coda: {count}.")
        return 0


class QueueForgetCommand(_DatabaseQueueCommand):
    name = "queue:forget"
    help = "Elimina un job fallito"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("id", type=int, help="l'id di queue:failed")

    def run(self, queue: DatabaseQueue, args: argparse.Namespace) -> int:
        db = queue.database.connect()
        try:
            deleted = queue.forget(db, args.id)
        finally:
            db.close()
        print(f"Eliminato il job fallito #{args.id}." if deleted else f"Nessun job fallito #{args.id}.")
        return 0 if deleted else 1


class QueueFlushCommand(_DatabaseQueueCommand):
    name = "queue:flush"
    help = "Elimina tutti i job falliti"

    def run(self, queue: DatabaseQueue, args: argparse.Namespace) -> int:
        db = queue.database.connect()
        try:
            count = queue.flush(db)
        finally:
            db.close()
        print(f"Eliminati {count} job falliti.")
        return 0


class MakeJobCommand(Command):
    name = "make:job"
    help = "Crea il file di un nuovo job"

    def __init__(self, config: Config) -> None:
        self.config = config

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("nome", help="il nome della classe, es. InviaReport")
        parser.add_argument("--path", metavar="CARTELLA", help="cartella dei job (default: JOBS_PATH)")

    def handle(self, args: argparse.Namespace) -> int:
        folder = Path(args.path) if args.path else self.config.get_path("JOBS_PATH", "app/jobs")
        try:
            file = make_class_file(
                folder, args.nome, STUBS / "job.stub", {}, "job", self.config.get_path("STUBS_PATH", "stubs")
            )
        except ValueError as exc:
            print(exc)
            return 1
        print(f"Creato: {file}")
        return 0


#: i comandi della coda, registrati da :class:`QueueProvider`.
QUEUE_COMMANDS: tuple[type[Command], ...] = (
    QueueWorkCommand,
    QueueTableCommand,
    QueueFailedCommand,
    QueueRetryCommand,
    QueueForgetCommand,
    QueueFlushCommand,
    MakeJobCommand,
)
