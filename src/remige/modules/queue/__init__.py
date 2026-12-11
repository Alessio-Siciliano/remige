"""Code e job: il lavoro lento (mail, report, chiamate ad altri servizi) fuori dalla richiesta.

Un **job** è una dataclass con i dati del lavoro e un metodo ``handle()``::

    @dataclass
    class InviaReport(Job):
        utente_id: int

        def handle(self, db: Connection, mailer: Mailer) -> None:
            ...

Si mette in **coda** chiedendo :class:`Queue` nel costruttore::

    queue.push(InviaReport(utente_id=7))
    queue.push(InviaReport(utente_id=7), delay=60)   # tra un minuto

e lo esegue un **worker**, un processo a parte: ``remige queue:work``.

Impostazioni (variabili d'ambiente o ``.env``):

    ``QUEUE_DRIVER``        ``sync`` (default: esegue subito, senza worker) o ``database``
    ``QUEUE_NAME``          la coda dei job che non ne indicano una (default ``default``)
    ``QUEUE_TABLE``         la tabella dei job (default ``jobs``)
    ``QUEUE_FAILED_TABLE``  la tabella dei job falliti (default ``failed_jobs``)
    ``QUEUE_RETRY_AFTER``   secondi dopo i quali un job preso da un worker che non ha finito
                            torna disponibile (default 90)
    ``JOBS_PATH``           la cartella di ``make:job`` (default ``app/jobs``)

Il pacchetto:

- ``job.py``: :class:`Job`, la classe base dei job;
- ``queues.py``: :class:`Queue` e le implementazioni :class:`SyncQueue`, :class:`DatabaseQueue`,
  :class:`FakeQueue` (per i test);
- ``payload.py``: i job in coda come JSON (niente ``pickle``);
- ``worker.py``: il :class:`Worker` di ``queue:work``;
- ``commands.py``: ``queue:work``, ``queue:table``, ``queue:failed``, ``queue:retry``,
  ``queue:forget``, ``queue:flush``, ``make:job``.
"""

from __future__ import annotations

from .commands import (
    QUEUE_COMMANDS,
    MakeJobCommand,
    QueueFailedCommand,
    QueueFlushCommand,
    QueueForgetCommand,
    QueueRetryCommand,
    QueueTableCommand,
    QueueWorkCommand,
)
from .job import Job
from .payload import PayloadError
from .provider import QueueProvider, queue_from_config
from .queues import DatabaseQueue, FailedJob, FakeQueue, Pushed, Queue, Reserved, SyncQueue
from .worker import Worker, WorkerOptions

__all__ = [
    "QUEUE_COMMANDS",
    "DatabaseQueue",
    "FailedJob",
    "FakeQueue",
    "Job",
    "MakeJobCommand",
    "PayloadError",
    "Pushed",
    "Queue",
    "QueueFailedCommand",
    "QueueFlushCommand",
    "QueueForgetCommand",
    "QueueProvider",
    "QueueRetryCommand",
    "QueueTableCommand",
    "QueueWorkCommand",
    "Reserved",
    "SyncQueue",
    "Worker",
    "WorkerOptions",
    "queue_from_config",
]
