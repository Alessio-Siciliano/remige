"""Queues and jobs: the slow work (emails, reports, calls to other services) outside the request.

A **job** is a dataclass with the data of the work and a ``handle()`` method::

    @dataclass
    class SendReport(Job):
        user_id: int

        def handle(self, db: Connection, mailer: Mailer) -> None:
            ...

You put it on the **queue** by asking for :class:`Queue` in the constructor::

    queue.push(SendReport(user_id=7))
    queue.push(SendReport(user_id=7), delay=60)   # in a minute

and a **worker**, a separate process, runs it: ``remige queue:work``.

Settings (environment variables or ``.env``):

    ``QUEUE_DRIVER``        ``sync`` (default: runs it right away, no worker) or ``database``
    ``QUEUE_NAME``          the queue of the jobs that don't name one (default ``default``)
    ``QUEUE_TABLE``         the jobs table (default ``jobs``)
    ``QUEUE_FAILED_TABLE``  the failed jobs table (default ``failed_jobs``)
    ``QUEUE_RETRY_AFTER``   seconds after which a job taken by a worker that didn't finish
                            becomes available again (default 90)
    ``JOBS_PATH``           the folder of ``make:job`` (default ``app/jobs``)

The package:

- ``job.py``: :class:`Job`, the base class of the jobs;
- ``queues.py``: :class:`Queue` and its implementations :class:`SyncQueue`, :class:`DatabaseQueue`,
  :class:`FakeQueue` (for tests);
- ``payload.py``: the queued jobs as JSON (no ``pickle``);
- ``worker.py``: the :class:`Worker` of ``queue:work``;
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
