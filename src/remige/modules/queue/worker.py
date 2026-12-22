"""The :class:`Worker`: the process that runs the queued jobs (``remige queue:work``)."""

from __future__ import annotations

import asyncio
import logging
import time
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ... import _trace
from ...container import get_active_scope
from .job import Job
from .payload import PayloadError, loads
from .queues import DatabaseQueue, Reserved

if TYPE_CHECKING:
    from ...application import Application
    from ..database import Connection

logger = logging.getLogger("remige.queue")


@dataclass(frozen=True)
class WorkerOptions:
    """The options of ``queue:work``."""

    queues: Sequence[str] = ("default",)
    #: seconds to wait when the queue is empty, before looking again.
    sleep: float = 3.0
    #: exit when the queue is empty, instead of waiting.
    stop_when_empty: bool = False
    #: exit after this number of jobs (0: never).
    max_jobs: int = 0
    #: exit after these seconds (0: never), once the current job is done.
    max_time: float = 0.0


class Worker:
    """Takes the jobs from the queue one at a time and runs them, each in **its own scope**.

    - succeeded: the job leaves the queue;
    - failed with attempts left: it goes back on the queue, after the job's ``backoff``;
    - failed on the last attempt, with an error that ``job.should_retry()`` says not to
      try again, or unreadable: it moves to ``failed_jobs`` and the worker calls ``job.failed(error)``.

    An error in a job doesn't stop the worker: it's written to the log and the worker moves on.
    Neither does a job that ends the process (``sys.exit()``) or is cancelled: only
    ``KeyboardInterrupt`` gets through. An attempt that never finished (the worker was killed,
    ran out of memory) isn't repeated for ever: past the job's ``tries`` it fails.

    Every event is a line of the ``remige.queue`` logger: ``DEBUG`` for a running job, ``INFO``
    for a done one, ``WARNING`` for a failed job that will be retried, ``ERROR`` for one that failed
    on the last attempt or is unreadable.
    """

    def __init__(
        self,
        app: Application,
        queue: DatabaseQueue,
        clock: Callable[[], float] = time.time,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.app = app
        self.queue = queue
        self.clock = clock
        self.sleeper = sleeper
        self._stop = False
        #: the last time the loop looked at the queue (Unix seconds).
        self.heartbeat = clock()

    def stop(self) -> None:
        """Asks to stop after the current job (the SIGTERM signal uses it)."""
        self._stop = True

    def alive(self) -> bool:
        """``True`` if the loop went round recently: within ``retry_after`` + 60 seconds.

        A job longer than ``retry_after`` becomes available to another worker anyway, so
        past that limit this worker is to be considered stuck (``/livez`` uses it).
        """
        return self.clock() - self.heartbeat <= self.queue.retry_after + 60

    def run(self, options: WorkerOptions) -> int:
        """Runs the jobs until it's time to stop; returns how many it ran."""
        started = self.clock()
        processed = 0
        db = self.queue.database.connect()
        try:
            while not self._stop:
                self.heartbeat = self.clock()
                if options.max_time and self.clock() - started >= options.max_time:
                    break
                reserved = self.queue.reserve(db, options.queues, int(self.clock()))
                if reserved is None:
                    if options.stop_when_empty:
                        break
                    self.sleeper(options.sleep)
                    continue
                self.process(db, reserved)
                processed += 1
                if options.max_jobs and processed >= options.max_jobs:
                    break
        finally:
            db.close()
        return processed

    def process(self, db: Connection, reserved: Reserved) -> bool:
        """Runs a job taken from the queue; ``True`` if it succeeded.

        Every attempt is a new piece (``span_id``) of the story of whoever queued the
        job (``trace_id``): in the log its lines are tied to those of the request.
        """
        try:
            text: str | PayloadError = self.queue.open(reserved.payload)
        except PayloadError as exc:  # nothing of it is read: not even the trace id
            text = exc
        with _trace.traced(None if isinstance(text, PayloadError) else _trace.from_payload(text)):
            return self._process(db, reserved, text)

    def _process(self, db: Connection, reserved: Reserved, text: str | PayloadError) -> bool:
        """``text``: the job's verified text, or why its signature isn't valid."""
        try:
            if isinstance(text, PayloadError):
                raise text
            job: Job = loads(text, Job)
            name, tries = job._description(), job._max_tries()
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 - unreadable (even exit() on import): no use trying it again
            logger.error(
                "Job #%s: unreadable: %s",
                reserved.id,
                _reason(exc),
                extra={
                    "event.name": "remige.job.unreadable",
                    "remige.job.id": reserved.id,
                    "remige.job.queue": reserved.queue,
                },
            )
            self._fail(db, reserved, exc, f"#{reserved.id}", {"remige.job.id": reserved.id})
            return False

        # the fields of the line, for whoever reads the JSON log (the text doesn't show them)
        fields = {
            "remige.job.name": name,
            "remige.job.id": reserved.id,
            "remige.job.queue": reserved.queue,
            "remige.job.attempt": reserved.attempts,
        }
        if reserved.attempts > tries:  # the last attempt started and never ended
            return self._lost(db, reserved, job, name, tries, fields)
        logger.debug("Job %s: running", name, extra={"event.name": "remige.job.started", **fields})
        start = self.clock()  # after the "running" line: the duration is the job's, not the log's too
        try:
            self._execute(job)
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 - a failed job (even exit()) doesn't stop the worker
            elapsed = self._ms(start)  # a single measure: the text and the field say the same time
            attempt = f"attempt {reserved.attempts} of {tries}, {elapsed} ms"
            fields |= {"remige.job.max_tries": tries, "remige.job.duration_ms": elapsed}
            if reserved.attempts < tries and self._should_retry(job, exc):
                delay = job._retry_delay(reserved.attempts)
                logger.warning(
                    "Job %s: failed (%s), retrying in %s s: %s",
                    name,
                    attempt,
                    delay,
                    _reason(exc),
                    extra={"event.name": "remige.job.retry", **fields, "remige.job.retry_in_s": delay},
                )
                if not self.queue.release(db, reserved, delay, int(self.clock())):
                    self._taken_over(name, fields)
            else:
                logger.error(
                    "Job %s: failed for good (%s): %s",
                    name,
                    attempt,
                    _reason(exc),
                    exc_info=exc,
                    extra={"event.name": "remige.job.failed", **fields},
                )
                if self._fail(db, reserved, exc, name, fields):
                    self._failed(job, exc)
            return False
        elapsed = self._ms(start)  # as soon as the job is done: its time, not the database's too
        deleted = self.queue.delete(db, reserved)
        logger.info(
            "Job %s: done in %s ms",
            name,
            elapsed,
            extra={"event.name": "remige.job.done", **fields, "remige.job.duration_ms": elapsed},
        )
        if not deleted:
            self._taken_over(name, fields)
        return True

    def _fail(
        self, db: Connection, reserved: Reserved, error: BaseException, name: str, fields: dict[str, object]
    ) -> bool:
        """Moves the job to the failed jobs; ``False`` if another worker took it in the meantime.

        Then that worker decides: its attempt may still succeed, so ``failed()`` isn't called.
        """
        if self.queue.fail(db, reserved, _describe(error), int(self.clock())):
            return True
        self._taken_over(name, fields)
        return False

    def _taken_over(self, name: str, fields: dict[str, object]) -> None:
        """The job ran longer than ``retry_after``: another worker took it, and its row is that worker's."""
        logger.warning(
            "Job %s: it took longer than QUEUE_RETRY_AFTER (%s s) and another worker took it again: "
            "this worker leaves the job to that one, so it may run twice. Set QUEUE_RETRY_AFTER "
            "longer than the slowest job.",
            name,
            self.queue.retry_after,
            extra={"event.name": "remige.job.taken_over", **fields},
        )

    def _lost(
        self, db: Connection, reserved: Reserved, job: Job, name: str, tries: int, fields: dict[str, object]
    ) -> bool:
        """The job's last attempt never ended: it fails without running again."""
        error = RuntimeError(
            f"attempt {reserved.attempts - 1} of {tries} never finished: the worker stopped in the "
            "middle (it was killed or ran out of memory) or the job took longer than "
            "QUEUE_RETRY_AFTER. It isn't tried again."
        )
        logger.error(
            "Job %s: failed for good: %s",
            name,
            error,
            extra={"event.name": "remige.job.failed", **fields, "remige.job.max_tries": tries},
        )
        if self._fail(db, reserved, error, name, fields):
            self._failed(job, error)
        return False

    def _should_retry(self, job: Job, error: BaseException) -> bool:
        """``job.should_retry(error)``; an error in it is logged and means "don't retry"."""
        try:
            return job.should_retry(error)
        except KeyboardInterrupt:
            raise
        except BaseException:  # noqa: BLE001
            logger.exception(
                "Job %s: error in should_retry(): no more attempts",
                job._description(),
                extra={"event.name": "remige.job.should_retry_error", "remige.job.name": job._description()},
            )
            return False

    def _execute(self, job: Job) -> None:
        if job._is_async():
            asyncio.run(self.app.run_in_context_async(_call_async, job))
        else:
            self.app.run_in_context(_call, job)

    def _failed(self, job: Job, error: BaseException) -> None:
        """``job.failed(error)``, in its own scope: an error here is logged, it doesn't stop the worker."""
        try:
            if job._failed_is_async():
                asyncio.run(self.app.run_in_context_async(_failed_async, job, error))
            else:
                self.app.run_in_context(job.failed, error)
        except KeyboardInterrupt:
            raise
        except BaseException:  # noqa: BLE001
            logger.exception(
                "Job %s: error in failed()",
                job._description(),
                extra={"event.name": "remige.job.failed_hook_error", "remige.job.name": job._description()},
            )

    def _ms(self, start: float) -> int:
        return round((self.clock() - start) * 1000)


def _call(job: Job) -> None:
    job._call(get_active_scope())


async def _call_async(job: Job) -> None:
    await job._call(get_active_scope())  # is_async(): handle is async def


async def _failed_async(job: Job, error: BaseException) -> None:
    await job.failed(error)


def _reason(error: BaseException) -> str:
    """The error for a log line: its text, with its name when it isn't an ordinary error
    (``SystemExit: 3``) or has no text (``CancelledError``)."""
    text, name = str(error), type(error).__name__
    if not text:
        return name
    return text if isinstance(error, Exception) else f"{name}: {text}"


def _describe(error: BaseException) -> str:
    """The error with its traceback, for ``failed_jobs``."""
    return "".join(traceback.format_exception(error)).strip()
