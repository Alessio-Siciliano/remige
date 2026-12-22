"""The queues: :class:`Queue` and its implementations, picked by ``QUEUE_DRIVER``.

    ============  ===========================================================================
    ``sync``      :class:`SyncQueue`: runs the job right away, no worker (default, development)
    ``database``  :class:`DatabaseQueue`: saves the job in a table; ``queue:work`` runs it
    ============  ===========================================================================

In tests: :class:`FakeQueue`, which records the jobs without running them.
"""

from __future__ import annotations

import dataclasses
import inspect
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from ... import _trace
from ...container import get_active_scope
from ...exceptions import AsyncResourceError, NoActiveScopeError
from .._signed import InvalidSignature, NotSigned, SignedText, unverified
from ..database.connection import quote
from ..security.keys import QUEUE_PURPOSE, Keys
from .job import Job
from .payload import PayloadError, dumps, loads

if TYPE_CHECKING:
    from ...application import Application
    from ..database import Connection, Database
    from ..database.query import Query


class Queue(ABC):
    """Puts the jobs on the queue: ``queue.push(SendReport(user_id=7))``.

    Inside a ``@transactional`` method the job goes on the queue only **after the commit**: with a
    rollback it never starts, so it doesn't work on data that doesn't exist.
    """

    #: ``True`` if the job is run by the same process that queues it (sync, fake).
    same_process = False

    def __init__(self, default_queue: str = "default") -> None:
        #: the queue of the jobs that don't name one.
        self.default_queue = default_queue

    def push(self, job: Job, *, delay: float | timedelta = 0, queue: str | None = None) -> None:
        """Puts ``job`` on the queue.

        Args:
            job: the work, an instance of a dataclass subclass of :class:`Job`.
            delay: after how many seconds (or a ``timedelta``) it can start.
            queue: the name of the queue; without it, the job's own or ``QUEUE_NAME``.

        Raises:
            TypeError: if ``job`` isn't a valid job or has data that can't be saved.
        """
        name, payload, seconds = self._prepare(job, delay, queue)
        _after_commit(lambda: self._store(job, payload, name, seconds))

    async def push_async(self, job: Job, *, delay: float | timedelta = 0, queue: str | None = None) -> None:
        """Like :meth:`push`, from ``async`` code: needed with ``QUEUE_DRIVER=sync`` and an ``async`` job."""
        name, payload, seconds = self._prepare(job, delay, queue)
        outcome = _after_commit(lambda: self._store_async(job, payload, name, seconds))
        if inspect.isawaitable(outcome):
            await outcome

    def _prepare(self, job: Job, delay: float | timedelta, queue: str | None) -> tuple[str, str, float]:
        if not isinstance(job, Job) or not dataclasses.is_dataclass(job):
            raise TypeError(f"{type(job).__qualname__} isn't a job: it must be a @dataclass subclass of Job.")
        job._handler()  # a job without handle() is an error right away, not in the worker
        seconds = delay.total_seconds() if isinstance(delay, timedelta) else float(delay)
        if seconds < 0:
            raise ValueError(f"delay can't be negative: {delay!r}.")
        # the job continues the story of whoever queues it: in the log they have the same trace_id
        trace = _trace.current()
        payload = dumps(job, self.same_process, trace.trace_id if trace else None)
        return queue or job._queue_name() or self.default_queue, payload, seconds

    @abstractmethod
    def _store(self, job: Job, payload: str, queue: str, delay: float) -> None:
        """Saves (or runs) the job: each queue's implementation."""

    async def _store_async(self, job: Job, payload: str, queue: str, delay: float) -> None:
        self._store(job, payload, queue, delay)


def _after_commit(action: Callable[[], Any]) -> Any:
    """Runs ``action`` after the commit, if a transaction is open; otherwise right away."""
    try:
        scope = get_active_scope()
    except NoActiveScopeError:
        return action()
    if scope.in_transaction:
        scope.after_commit(action)
        return None
    return action()


class SyncQueue(Queue):
    """Runs the job **right away**, in its own scope, like the worker would. Nothing to start.

    Handy in development: the job still goes to JSON and back, so data that can't be put on
    the queue gives an error here too. ``delay`` is ignored and there are no more
    attempts: an error reaches whoever called :meth:`push`.
    """

    same_process = True

    def __init__(self, app: Application, default_queue: str = "default") -> None:
        super().__init__(default_queue)
        self.app = app

    def _store(self, job: Job, payload: str, queue: str, delay: float) -> None:
        copy: Job = loads(payload)
        if copy._is_async():
            raise AsyncResourceError(
                f"The job {copy._description()} is async: with QUEUE_DRIVER=sync put it on the queue with "
                "`await queue.push_async(...)`."
            )
        with _trace.traced(_trace.from_payload(payload)):  # like in the worker: a piece of its own
            self.app.run_in_context(_run_sync, copy)

    async def _store_async(self, job: Job, payload: str, queue: str, delay: float) -> None:
        copy: Job = loads(payload)
        with _trace.traced(_trace.from_payload(payload)):
            await self.app.run_in_context_async(_run_async, copy)


def _run_sync(job: Job) -> None:
    job._call(get_active_scope())


async def _run_async(job: Job) -> None:
    outcome = job._call(get_active_scope())
    if inspect.isawaitable(outcome):
        await outcome


@dataclass(frozen=True)
class Reserved:
    """A job taken by the worker: the row of the ``jobs`` table."""

    id: int
    queue: str
    payload: str
    attempts: int


@dataclass(frozen=True)
class FailedJob:
    """A failed job, in the ``failed_jobs`` table."""

    id: int
    queue: str
    payload: str
    exception: str
    failed_at: int

    @property
    def name(self) -> str:
        """The name of the job, read from the JSON without importing its class."""
        import json

        try:
            path = json.loads(unverified(self.payload)).get("class", "")
        except (ValueError, AttributeError):
            return "?"
        return str(path).rpartition(":")[2] or "?"


class DatabaseQueue(Queue):
    """The queue in a database table: ``push`` inserts, ``remige queue:work`` runs.

    The tables (``jobs`` and ``failed_jobs``) are created with a migration:
    ``remige queue:table`` and then ``remige migrate``.

    Times are Unix seconds (integers): they work the same on every database.
    """

    def __init__(
        self,
        database: Database,
        keys: Keys,
        table: str = "jobs",
        failed_table: str = "failed_jobs",
        retry_after: int = 90,
        default_queue: str = "default",
    ) -> None:
        super().__init__(default_queue)
        self.database = database
        # the jobs are signed: the worker runs only those written by an application with APP_KEY
        self._signed = SignedText(keys, QUEUE_PURPOSE)
        self.table = table
        self.failed_table = failed_table
        #: after how many seconds a job taken by a worker that didn't finish is available again.
        self.retry_after = retry_after

    def _store(self, job: Job, payload: str, queue: str, delay: float) -> None:
        now = int(time.time())
        db = self.database.connect()
        try:
            db.table(self.table).insert(
                {
                    "queue": queue,
                    "payload": self._signed.sign(payload),
                    "attempts": 0,
                    "reserved_at": None,
                    "available_at": now + int(delay),
                    "created_at": now,
                }
            )
            db.commit()
        finally:
            db.close()

    # -- the worker ---------------------------------------------------------------------------

    def reserve(self, db: Connection, queues: Iterable[str], now: int | None = None) -> Reserved | None:
        """Takes the next available job of the queues ``queues`` (in order), or ``None``.

        It marks it as taken (``reserved_at``) and counts the attempt, in a single statement:
        two workers never take the same job. On PostgreSQL with ``FOR UPDATE SKIP
        LOCKED``, so the workers don't wait for each other.
        """
        now = int(time.time()) if now is None else now
        lock = " FOR UPDATE SKIP LOCKED" if self.database.scheme.startswith("postgres") else ""
        table = quote(self.table)
        for name in queues:
            sql = (
                f"UPDATE {table} SET reserved_at = ?, attempts = attempts + 1 WHERE id = ("
                f"SELECT id FROM {table} WHERE queue = ? AND available_at <= ? "
                f"AND (reserved_at IS NULL OR reserved_at <= ?) ORDER BY id LIMIT 1{lock}"
                ") RETURNING id, queue, payload, attempts"
            )
            row = db.fetch_one(self._sql(sql), (now, name, now, now - self.retry_after))
            db.commit()
            if row is not None:
                return Reserved(int(row["id"]), str(row["queue"]), str(row["payload"]), int(row["attempts"]))
        return None

    def open(self, payload: str) -> str:
        """The JSON of a job read from the table, if its signature is valid.

        Raises:
            PayloadError: if it isn't signed, or the signature doesn't match: the job is not
                read at all, nothing is imported or built.
        """
        try:
            return self._signed.open(payload)
        except NotSigned:
            raise PayloadError(
                "the job isn't signed: it wasn't queued by this application. (Remige signs the jobs "
                "since 0.1.0b1: one queued by an older version isn't signed, empty the queue before "
                "upgrading.)"
            ) from None
        except InvalidSignature:
            raise PayloadError(
                "the job's signature doesn't match: it was changed after it was queued, or signed with "
                "a key that is no longer in APP_KEY or APP_PREVIOUS_KEYS."
            ) from None

    def delete(self, db: Connection, job: Reserved) -> bool:
        """Removes the job from the queue: it's done.

        ``False`` if the job's reservation expired (``retry_after``) and another worker took it:
        the row is that worker's now, and it's left alone.
        """
        deleted = self._reservation(db, job).delete()
        db.commit()
        return deleted > 0

    def release(self, db: Connection, job: Reserved, delay: int, now: int | None = None) -> bool:
        """Puts the job back on the queue, available in ``delay`` seconds: another attempt.

        ``False`` if another worker took it in the meantime, as for :meth:`delete`.
        """
        now = int(time.time()) if now is None else now
        released = self._reservation(db, job).update({"reserved_at": None, "available_at": now + delay})
        db.commit()
        return released > 0

    def fail(self, db: Connection, job: Reserved, exception: str, now: int | None = None) -> bool:
        """Moves the job to ``failed_jobs``: no attempts left (or an unreadable job).

        ``False`` if another worker took it in the meantime, as for :meth:`delete`: it isn't
        moved, that worker decides.
        """
        now = int(time.time()) if now is None else now
        if not self._reservation(db, job).delete():
            db.commit()
            return False
        db.table(self.failed_table).insert(
            {"queue": job.queue, "payload": job.payload, "exception": exception, "failed_at": now}
        )
        db.commit()
        return True

    def _reservation(self, db: Connection, job: Reserved) -> Query[dict[str, Any]]:
        """The job's row, only if it's still this reservation.

        Every reservation counts an attempt in the same statement, so ``attempts`` tells it apart
        from a later one by another worker: a token that needs no extra column.
        """
        return db.table(self.table).where("id", job.id).where("attempts", job.attempts)

    def size(self, db: Connection, queue: str | None = None) -> int:
        """How many jobs are queued (on one queue, or on all of them)."""
        query = db.table(self.table)
        if queue is not None:
            query.where("queue", queue)
        return query.count()

    # -- the failed jobs ----------------------------------------------------------------------

    def failed(self, db: Connection) -> list[FailedJob]:
        """The failed jobs, oldest first."""
        rows = db.table(self.failed_table).order_by("id").get()
        return [
            FailedJob(
                int(row["id"]),
                str(row["queue"]),
                str(row["payload"]),
                str(row["exception"]),
                int(row["failed_at"]),
            )
            for row in rows
        ]

    def retry(self, db: Connection, ids: Iterable[int] | None = None, now: int | None = None) -> int:
        """Puts the failed jobs (``ids``, or all) back on the queue with fresh attempts; returns how many."""
        now = int(time.time()) if now is None else now
        query = db.table(self.failed_table).order_by("id")
        if ids is not None:
            query.where_in("id", list(ids))
        rows = query.get()
        for row in rows:
            db.table(self.table).insert(
                {
                    "queue": row["queue"],
                    "payload": row["payload"],
                    "attempts": 0,
                    "reserved_at": None,
                    "available_at": now,
                    "created_at": now,
                }
            )
            db.table(self.failed_table).where("id", row["id"]).delete()
        db.commit()
        return len(rows)

    def forget(self, db: Connection, job_id: int) -> bool:
        """Deletes a failed job; ``False`` if it wasn't there."""
        deleted = db.table(self.failed_table).where("id", job_id).delete()
        db.commit()
        return deleted > 0

    def flush(self, db: Connection) -> int:
        """Deletes all the failed jobs; returns how many."""
        count = db.table(self.failed_table).count()
        db.table(self.failed_table).truncate()
        db.commit()
        return count

    def _sql(self, sql: str) -> str:
        return sql.replace("?", self.database.placeholder)


@dataclass(frozen=True)
class Pushed:
    """A job queued in a test, with :class:`FakeQueue`."""

    job: Job
    queue: str
    delay: float


class FakeQueue(Queue):
    """For tests: records the jobs in :attr:`pushed` instead of running them.

    ::

        with app.override(Queue, FakeQueue()) as queue:
            ...
        queue.assert_pushed(SendReport, lambda job: job.user_id == 7)

    Like the real queues, inside a transaction it records the job only after the commit.
    """

    same_process = True

    def __init__(self, default_queue: str = "default") -> None:
        super().__init__(default_queue)
        self.pushed: list[Pushed] = []

    def _store(self, job: Job, payload: str, queue: str, delay: float) -> None:
        self.pushed.append(Pushed(job, queue, delay))

    def jobs[J: Job](self, job_class: type[J]) -> list[J]:
        """The queued jobs of that class."""
        return [item.job for item in self.pushed if isinstance(item.job, job_class)]

    def assert_pushed[J: Job](
        self, job_class: type[J], where: Callable[[J], bool] | None = None, *, queue: str | None = None
    ) -> None:
        """At least one job of that class (matching ``where``, on the queue ``queue``) was queued."""
        matching = [
            item
            for item in self.pushed
            if isinstance(item.job, job_class)
            and (where is None or where(item.job))
            and (queue is None or item.queue == queue)
        ]
        if not matching:
            raise AssertionError(f"No {job_class.__qualname__} job was queued{_described(where, queue)}.")

    def assert_pushed_times(self, job_class: type[Job], times: int) -> None:
        count = len(self.jobs(job_class))
        if count != times:
            raise AssertionError(f"{job_class.__qualname__} queued {count} times instead of {times}.")

    def assert_not_pushed(self, job_class: type[Job]) -> None:
        if self.jobs(job_class):
            raise AssertionError(f"{job_class.__qualname__} was queued.")

    def assert_nothing_pushed(self) -> None:
        if self.pushed:
            names = ", ".join(type(item.job).__qualname__ for item in self.pushed)
            raise AssertionError(f"No job should have been queued; instead: {names}.")


def _described(where: object, queue: str | None) -> str:
    parts = []
    if where is not None:
        parts.append("with the given condition")
    if queue is not None:
        parts.append(f"on the queue '{queue}'")
    return (" " + " and ".join(parts)) if parts else ""


__all__ = [
    "DatabaseQueue",
    "FailedJob",
    "FakeQueue",
    "Pushed",
    "Queue",
    "Reserved",
    "SyncQueue",
]
