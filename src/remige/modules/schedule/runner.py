"""What runs the tasks: :class:`Scheduler` (``schedule:run``) and :class:`ScheduleWorker`
(``schedule:work``).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from ... import _trace
from ...exceptions import ConfigError
from .state import DONE, FAILED, ScheduleTableError

if TYPE_CHECKING:
    from ...application import Application
    from .schedule import Schedule, Task
    from .state import ScheduleStore

logger = logging.getLogger("remige.schedule")

#: after these seconds without a loop, ``schedule:work`` is stuck.
ALIVE_SECONDS = 90

#: why a task with without_overlapping() doesn't start.
SKIPPED = "already running, or already done this minute"

#: at most how often, in seconds, a running task renews its lock (more often if it expires sooner).
RENEW_EVERY = 60.0


@dataclass(frozen=True)
class TaskResult:
    """How a task went: ``done``, ``failed`` or ``skipped``."""

    task: Task
    status: str
    detail: str = ""


class Scheduler:
    """Runs the tasks of the :class:`Schedule` that are due in the given minute.

    One after the other, each in its own scope; a failed task doesn't stop the others.
    Each step goes to the ``remige.schedule`` log, a line ``Task <name>: <status>``:
    running and skipped at ``DEBUG``, done at ``INFO``, failed at ``ERROR`` (with the traceback).
    With ``store`` (the database) it remembers the state of each task and handles the locks of
    ``without_overlapping``.
    """

    def __init__(
        self,
        app: Application,
        schedule: Schedule,
        store: ScheduleStore | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self.app = app
        self.schedule = schedule
        self.store = store
        self.clock = clock

    def check(self) -> None:
        """Checks that the tasks with ``without_overlapping`` have the database.

        Raises:
            ConfigError: if it's missing, with what to do.
        """
        if self.store is not None:
            return
        for task in self.schedule._tasks:
            if task._needs_locks:
                from .._activation import inactive

                reason = (
                    f"The task '{task.title}' uses without_overlapping(), which keeps the lock "
                    "in the database"
                )
                raise ConfigError(
                    inactive(self.app, "database", reason)
                    + "\nThen, once: remige schedule:table and remige migrate."
                )

    def run(self, now: datetime | None = None) -> list[TaskResult]:
        """Runs the tasks of the minute of ``now`` (default: now); returns how they went."""
        self.check()
        minute = (now or self.clock()).replace(second=0, microsecond=0)
        scheduled = [
            task
            for task in self.schedule._tasks
            if task._is_scheduled(minute, self.schedule._environment, self.schedule._timezone)
        ]
        # remembers it passed by: remige health uses it to tell whether the scheduler is running
        if self.store is not None:
            store = self.store
            self._remember(lambda: store.mark(self.schedule._tasks, scheduled, _unix(minute)))
        return [
            self.run_task(task, minute)
            for task in scheduled
            if task._conditions_met(minute, self.schedule._timezone)
        ]

    def run_task(self, task: Task, minute: datetime) -> TaskResult:
        """Runs a task, with its lock and its state.

        Each run is a new story in the log (``trace_id``): the jobs it queues continue it.
        """
        with _trace.traced():
            return self._run_task(task, minute)

    def _run_task(self, task: Task, minute: datetime) -> TaskResult:
        try:
            code = self._lock(task, minute)
        except Exception as exc:  # noqa: BLE001 - e.g. the table is missing
            return self._failed(task, exc, time.monotonic())
        skipped = SKIPPED if code is None else ""
        if skipped:
            logger.debug(
                "Task %s: skipped: %s",
                task.title,
                skipped,
                extra={
                    "event.name": "remige.task.skipped",
                    **_fields(task),
                    "remige.task.skip_reason": skipped,
                },
            )
            return TaskResult(task, "skipped", skipped)
        logger.debug(
            "Task %s: running", task.title, extra={"event.name": "remige.task.started", **_fields(task)}
        )
        store = self.store
        if store is not None:
            self._remember(lambda: store.started(task._key, _unix(self.clock())))
        start = time.monotonic()  # after the database: the duration is the task's, not the database's too
        result: TaskResult
        try:
            with self._renewing(task, code):
                task.run(self.app)
        except Exception as exc:  # noqa: BLE001 - a failed task doesn't stop the others
            result = self._failed(task, exc, start)
        else:
            elapsed = _milliseconds(start)  # one measure: the text and the field say the same time
            logger.info(
                "Task %s: done in %s ms",
                task.title,
                elapsed,
                extra={"event.name": "remige.task.done", **_fields(task), "remige.task.duration_ms": elapsed},
            )
            result = TaskResult(task, "done")
        if store is not None:
            status, error = (FAILED, result.detail) if result.status == "failed" else (DONE, None)
            self._remember(lambda: store.finished(task._key, status, _milliseconds(start), error))
            if code:
                # held until the end of the minute: another server that arrives later doesn't run it again
                end_of_minute = _unix(minute) + 60
                self._remember(lambda: store.release(task._key, code, end_of_minute, _unix(self.clock())))
        return result

    @contextmanager
    def _renewing(self, task: Task, code: str | None) -> Iterator[None]:
        """While the task runs, a thread renews its lock: it expires only if this process stops."""
        if not code or self.store is None:
            yield
            return
        stop = threading.Event()
        seconds = task._overlap_minutes * 60
        every = min(RENEW_EVERY, seconds / 3)  # always well before the lock expires
        thread = threading.Thread(
            target=self._renew, args=(self.store, task, code, seconds, every, stop), name="remige-lock"
        )
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()

    def _renew(
        self, store: ScheduleStore, task: Task, code: str, seconds: int, every: float, stop: threading.Event
    ) -> None:
        fields = _fields(task)
        while not stop.wait(every):
            try:
                renewed = store.renew(task._key, code, seconds, _unix(self.clock()))
            except Exception as exc:  # noqa: BLE001 - e.g. the database is down: the task goes on, it tries again
                logger.warning(
                    "Task %s: lock not renewed, trying again in %g s: %s",
                    task.title,
                    every,
                    exc,
                    extra={"event.name": "remige.task.lock_not_renewed", **fields},
                )
                continue
            if not renewed:
                logger.warning(
                    "Task %s: lost its lock (not renewed for %s minutes): another server may start it",
                    task.title,
                    task._overlap_minutes,
                    extra={"event.name": "remige.task.lock_lost", **fields},
                )
                return

    def _lock(self, task: Task, minute: datetime) -> str | None:
        """The code of the task's lock; ``""`` if it doesn't use one; ``None`` if it's taken."""
        if self.store is None or not task._overlap_minutes:
            return ""
        return self.store.acquire(
            task._key,
            task._overlap_minutes * 60,
            _unix(self.clock()),
            task.title,
            task._expression,
            minute=_unix(minute),
        )

    def _remember(self, action: Callable[[], None]) -> None:
        """Writes the state; if the table is missing it stops nothing (health and schedule:list report it)."""
        try:
            action()
        except ScheduleTableError as exc:
            logger.debug("Task state not saved: %s", exc)

    def _failed(self, task: Task, exc: Exception, start: float) -> TaskResult:
        # a missing table explains itself: no traceback
        trace = not isinstance(exc, ScheduleTableError) and exc
        elapsed = _milliseconds(start)
        logger.error(
            "Task %s: failed (%s ms): %s",
            task.title,
            elapsed,
            exc,
            exc_info=trace,
            extra={"event.name": "remige.task.failed", **_fields(task), "remige.task.duration_ms": elapsed},
        )
        return TaskResult(task, "failed", str(exc))


class ScheduleWorker:
    """The "cron inside Remige" of ``schedule:work``: at the start of every minute it runs the scheduler.

    Each minute starts in its own thread, so a long task doesn't make the next minutes skip
    (to keep it from starting again while it's running: ``without_overlapping()``). :meth:`stop`
    stops the loop, and the running tasks are waited for.
    """

    def __init__(
        self,
        scheduler: Scheduler,
        clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.scheduler = scheduler
        self.clock = clock
        self.sleeper = sleeper
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        #: the last time the loop passed (at most every second).
        self.heartbeat = clock()

    def alive(self) -> bool:
        """``True`` if the loop passed in the last 90 seconds (``/livez`` uses it)."""
        return (self.clock() - self.heartbeat).total_seconds() <= ALIVE_SECONDS

    def stop(self) -> None:
        """Stops launching new minutes (the SIGTERM signal uses it)."""
        self._stop.set()

    def run(self, max_minutes: int | None = None) -> int:
        """Runs the scheduler every minute until stopped; returns how many minutes."""
        minutes = 0
        next_minute = self.clock().replace(second=0, microsecond=0) + timedelta(minutes=1)
        while not self._stop.is_set() and (max_minutes is None or minutes < max_minutes):
            self.heartbeat = self.clock()
            wait = (next_minute - self.clock()).total_seconds()
            if wait > 0:
                self.sleeper(min(wait, 1.0))  # in steps of one second: Ctrl+C answers at once
                continue
            thread = threading.Thread(target=self.scheduler.run, args=(next_minute,), name="remige-schedule")
            thread.start()
            self._threads.append(thread)
            self._threads = [t for t in self._threads if t.is_alive()]
            minutes += 1
            next_minute += timedelta(minutes=1)
        for thread in self._threads:
            thread.join()
        return minutes


def _unix(moment: datetime) -> int:
    """Unix seconds (a time without a time zone is the server's time)."""
    return int(moment.timestamp())


def _milliseconds(start: float) -> int:
    return round((time.monotonic() - start) * 1000)


def _fields(task: Task) -> dict[str, object]:
    """The fields of a task in the log lines, for those who read it as JSON."""
    return {"remige.task.name": task.title, "remige.task.schedule": task._expression}
