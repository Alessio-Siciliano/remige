"""The :class:`Schedule`: the list of the tasks, each with its schedule.

Tasks are written in the ``schedule()`` method of a provider::

    class AppProvider(ServiceProvider):
        def schedule(self, schedule: Schedule) -> None:
            schedule.command("db:export backup.sql").daily_at("02:00")
            schedule.call(ClearSessions).every_fifteen_minutes()
            schedule.job(SendReport(month="current")).weekly_on("monday", "08:00")
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import inspect
import shlex
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime, time, tzinfo
from typing import TYPE_CHECKING, Any, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ...container import get_active_scope
from ..queue.job import Job, dependencies
from .cron import WEEKDAYS, Cron

if TYPE_CHECKING:
    from ...application import Application

DAY_NAMES = {
    **WEEKDAYS,
    "sunday": 0,
    "monday": 1,
    "tuesday": 2,
    "wednesday": 3,
    "thursday": 4,
    "friday": 5,
    "saturday": 6,
}


class Task(ABC):
    """A scheduler task: **what** to do (command, class, job) and **when**.

    Without a frequency method the task runs every minute. The methods return the task
    itself, so they're written one after the other::

        schedule.command("cache:clear").weekdays().at("07:30").environments("production")
    """

    def __init__(self, description: str, identity: str | None = None) -> None:
        #: what the task does, generated from its target (e.g. ``db:export backup.sql``).
        self.description = description
        self._identity = identity or description
        self._fields = ["*", "*", "*", "*", "*"]
        self._title: str | None = None
        self._timezone: tzinfo | None = None
        self._environments: tuple[str, ...] = ()
        self._between: tuple[time, time] | None = None
        self._conditions: list[Callable[[], bool]] = []
        #: minutes after which the lock of :meth:`without_overlapping` expires (0: not used).
        self.overlap_minutes = 0

    # -- what ---------------------------------------------------------------------------------

    @abstractmethod
    def run(self, app: Application) -> None:
        """Runs the task; an error is an exception."""

    # -- when: the frequencies -----------------------------------------------------------------

    def cron(self, expression: str) -> Self:
        """A full cron expression: ``cron("*/10 8-18 * * 1-5")``."""
        self._fields = Cron.parse(expression).expression.split()
        return self

    def every_minute(self) -> Self:
        return self._set(minute="*")

    def every_two_minutes(self) -> Self:
        return self._set(minute="*/2")

    def every_five_minutes(self) -> Self:
        return self._set(minute="*/5")

    def every_ten_minutes(self) -> Self:
        return self._set(minute="*/10")

    def every_fifteen_minutes(self) -> Self:
        return self._set(minute="*/15")

    def every_thirty_minutes(self) -> Self:
        return self._set(minute="*/30")

    def hourly(self) -> Self:
        """At the start of every hour."""
        return self._set(minute="0")

    def hourly_at(self, minute: int) -> Self:
        """Every hour, at that minute: ``hourly_at(15)`` → 00:15, 01:15, ..."""
        if not 0 <= minute <= 59:
            raise ValueError(f"hourly_at(): the minute goes from 0 to 59, not {minute}.")
        return self._set(minute=str(minute))

    def every_two_hours(self) -> Self:
        return self._set(minute="0", hour="*/2")

    def every_six_hours(self) -> Self:
        return self._set(minute="0", hour="*/6")

    def daily(self) -> Self:
        """Every day at midnight."""
        return self._set(minute="0", hour="0")

    def daily_at(self, at: str) -> Self:
        """Every day at that time: ``daily_at("02:30")`` (with ``weekdays()``: the working days)."""
        return self.at(at)

    def at(self, at: str) -> Self:
        """The time, for the days chosen with the other methods: ``mondays().at("08:00")``."""
        hour, minute = _clock(at, "at()")
        return self._set(minute=str(minute), hour=str(hour))

    def twice_daily(self, first: int = 1, second: int = 13) -> Self:
        """Twice a day, at the start of those hours (default 01:00 and 13:00)."""
        for hour in (first, second):
            if not 0 <= hour <= 23:
                raise ValueError(f"twice_daily(): the hour goes from 0 to 23, not {hour}.")
        return self._set(minute="0", hour=f"{first},{second}")

    def weekly(self) -> Self:
        """Every Sunday at midnight."""
        return self._set(minute="0", hour="0", day="*", weekday="0")

    def weekly_on(self, day: str | int, at: str = "00:00") -> Self:
        """Every week, on that day and at that time: ``weekly_on("monday", "08:00")``."""
        return self.days(day).at(at)

    def monthly(self) -> Self:
        """The first of the month at midnight."""
        return self._set(minute="0", hour="0", day="1", weekday="*")

    def monthly_on(self, day: int = 1, at: str = "00:00") -> Self:
        """Every month, on that day and at that time: ``monthly_on(15, "03:00")``."""
        if not 1 <= day <= 31:
            raise ValueError(f"monthly_on(): the day goes from 1 to 31, not {day}.")
        return self._set(day=str(day), weekday="*").at(at)

    def yearly(self) -> Self:
        """January 1 at midnight."""
        return self._set(minute="0", hour="0", day="1", month="1", weekday="*")

    # -- when: the days of the week -------------------------------------------------------

    def days(self, *days: str | int) -> Self:
        """Only those days of the week: ``days("monday", "thursday")`` (0 or 7 = Sunday)."""
        if not days:
            raise ValueError("days(): give at least one day.")
        numbers = sorted({_weekday(day) for day in days})
        return self._set(weekday=",".join(map(str, numbers)))

    def weekdays(self) -> Self:
        """From Monday to Friday."""
        return self._set(weekday="1-5")

    def weekends(self) -> Self:
        """Saturday and Sunday."""
        return self._set(weekday="0,6")

    def mondays(self) -> Self:
        return self.days(1)

    def tuesdays(self) -> Self:
        return self.days(2)

    def wednesdays(self) -> Self:
        return self.days(3)

    def thursdays(self) -> Self:
        return self.days(4)

    def fridays(self) -> Self:
        return self.days(5)

    def saturdays(self) -> Self:
        return self.days(6)

    def sundays(self) -> Self:
        return self.days(0)

    # -- conditions and options -------------------------------------------------------------

    def between(self, start: str, end: str) -> Self:
        """Only between these times, both included: ``between("08:00", "18:00")``.

        With ``start`` after ``end`` the window crosses midnight: ``between("22:00", "06:00")``.
        """
        self._between = (time(*_clock(start, "between()")), time(*_clock(end, "between()")))
        return self

    def when(self, condition: Callable[[], bool]) -> Self:
        """Only if ``condition()`` returns ``True`` (called only when it's time)."""
        self._conditions.append(condition)
        return self

    def environments(self, *names: str) -> Self:
        """Only in these environments (``APP_ENV``): ``environments("production")``."""
        self._environments = names
        return self

    def timezone(self, zone: str | tzinfo) -> Self:
        """The time zone of the times of this task: ``timezone("Europe/Rome")``.

        Without it, ``SCHEDULE_TIMEZONE`` applies or, if it's not set, the server's time.
        """
        self._timezone = _zone(zone)
        return self

    def name(self, title: str) -> Self:
        """The name shown in the output and in ``schedule:list``: ``name("nightly backup")``."""
        self._title = title
        return self

    def without_overlapping(self, expires_after: int = 5) -> Self:
        """Never twice at the same time, not even on different servers. **Needs the database.**

        It doesn't start if the previous run is still going, here or on another server; and in
        each minute it starts on one server only (once finished, the task keeps the lock until
        the end of the minute). While the task runs, its lock is renewed every minute, however
        long the task lasts.

        Args:
            expires_after: minutes without a renewal after which the lock expires: the process
                that held it stopped without releasing it (killed, out of memory). Default 5.
        """
        if expires_after < 1:
            raise ValueError("without_overlapping(): expires_after is at least 1 minute.")
        self.overlap_minutes = expires_after
        return self

    # -- read by the scheduler --------------------------------------------------------------

    @property
    def title(self) -> str:
        """The name shown: the one of :meth:`name`, or the description."""
        return self._title or self.description

    @property
    def expression(self) -> str:
        """The cron expression of the task, e.g. ``0 2 * * *``."""
        return " ".join(self._fields)

    @property
    def needs_locks(self) -> bool:
        """``True`` if it uses :meth:`without_overlapping` (that is, the database)."""
        return bool(self.overlap_minutes)

    @property
    def key(self) -> str:
        """A stable name for the locks, the same on every server: what it does and when."""
        return hashlib.sha256(f"{self._identity}|{self.expression}".encode()).hexdigest()[:24]

    @property
    def zone(self) -> tzinfo | None:
        return self._timezone

    def is_due(self, now: datetime, environment: str = "local", default_zone: tzinfo | None = None) -> bool:
        """``True`` if the task must start in the minute of ``now``."""
        return self.is_scheduled(now, environment, default_zone) and self.conditions_met(now, default_zone)

    def runs_in(self, environment: str) -> bool:
        """``True`` if the task applies in this environment (see :meth:`environments`)."""
        return not self._environments or environment in self._environments

    def is_scheduled(
        self, now: datetime, environment: str = "local", default_zone: tzinfo | None = None
    ) -> bool:
        """``True`` if it's due in the minute of ``now``, before looking at ``between`` and ``when``."""
        if not self.runs_in(environment):
            return False
        return Cron.parse(self.expression).matches(_in_zone(now, self._timezone or default_zone))

    def conditions_met(self, now: datetime, default_zone: tzinfo | None = None) -> bool:
        """``True`` if ``between`` and the conditions of ``when`` let it start now."""
        local = _in_zone(now, self._timezone or default_zone)
        if self._between is not None and not _inside(local.time(), *self._between):
            return False
        return all(condition() for condition in self._conditions)

    def last_scheduled(self, before: datetime, default_zone: tzinfo | None = None) -> datetime:
        """The last minute, up to ``before`` included, in which it was due (without ``between`` and ``when``).

        Raises:
            ValueError: if it never fires.
        """
        return Cron.parse(self.expression).last_before(_in_zone(before, self._timezone or default_zone))

    def next_run(self, now: datetime, default_zone: tzinfo | None = None) -> datetime:
        """The next minute in which it will start (not counting ``between`` and ``when``)."""
        return Cron.parse(self.expression).next_after(_in_zone(now, self._timezone or default_zone))

    def options(self) -> list[str]:
        """The active options, for ``schedule:list``."""
        found = []
        if self._timezone is not None:
            found.append(str(self._timezone))
        if self._between is not None:
            found.append(f"between {self._between[0]:%H:%M} and {self._between[1]:%H:%M}")
        if self._environments:
            found.append("only " + ", ".join(self._environments))
        if self._conditions:
            found.append("with condition")
        if self.overlap_minutes:
            found.append("without_overlapping")
        return found

    def _set(self, **fields: str) -> Self:
        names = ("minute", "hour", "day", "month", "weekday")
        for name, value in fields.items():
            self._fields[names.index(name)] = value
        Cron.parse(self.expression)  # a wrong value is an error right away, not at runtime
        return self


class CommandTask(Task):
    """A ``remige`` command, with its arguments: ``schedule.command("db:export backup.sql")``."""

    def __init__(self, line: str) -> None:
        self.argv = shlex.split(line)
        if not self.argv:
            raise ValueError("schedule.command(): give the command, e.g. 'db:export backup.sql'.")
        super().__init__(" ".join(self.argv))

    def run(self, app: Application) -> None:
        if self.argv[0] not in app.console.commands:
            raise LookupError(f"The command '{self.argv[0]}' doesn't exist (see: remige --help).")
        code = app.console.run(list(self.argv))
        if code != 0:
            raise RuntimeError(f"the command exited with code {code}")


class CallTask(Task):
    """A class with ``handle()`` (created by the container) or a function.

    Dependencies are asked for as parameters of ``handle`` (or of the function), as in jobs;
    those of a class in the constructor too. It runs in its own scope; it can be ``async``.
    """

    def __init__(self, target: type[Any] | Callable[..., Any]) -> None:
        if isinstance(target, type):
            if not callable(getattr(target, "handle", None)):
                raise TypeError(f"schedule.call(): {target.__qualname__} must have a handle() method.")
        elif not callable(target):
            raise TypeError(f"schedule.call() needs a class with handle() or a function, not {target!r}.")
        self.target = target
        name = getattr(target, "__qualname__", repr(target))
        module = getattr(target, "__module__", "")
        # the short name in the output (without "function.<locals>."), the full one in the locks
        super().__init__(name.rsplit("<locals>.", 1)[-1], f"{module}.{name}")

    def run(self, app: Application) -> None:
        handler = getattr(self.target, "handle", None) if isinstance(self.target, type) else self.target
        if inspect.iscoroutinefunction(handler):
            asyncio.run(app.run_in_context_async(self._call_async))
        else:
            app.run_in_context(self._call)

    def _handler(self) -> Callable[..., Any]:
        if isinstance(self.target, type):
            handle: Callable[..., Any] = get_active_scope().resolve(self.target).handle
            return handle
        return self.target

    def _call(self) -> None:
        handler = self._handler()
        handler(**dependencies(handler, get_active_scope()))

    async def _call_async(self) -> None:
        handler = self._handler()
        await handler(**dependencies(handler, get_active_scope()))


class JobTask(Task):
    """A job, queued at the scheduled time: ``schedule.job(SendReport(month="current"))``.

    The worker runs it (``remige queue:work``), with its attempts; with ``QUEUE_DRIVER=sync``
    it starts at once. It needs ``QueueProvider``.
    """

    job: Job
    queue: str | None

    def __init__(self, job: Job, queue: str | None = None) -> None:
        if not isinstance(job, Job) or not dataclasses.is_dataclass(job):
            raise TypeError(
                f"schedule.job(): {type(job).__qualname__} is not a job (a @dataclass subclass of Job)."
            )
        self.job = job
        self.queue = queue
        super().__init__(job.description(), f"{type(job).__module__}.{job!r}|{queue}")

    def run(self, app: Application) -> None:
        from ..queue import Queue

        if not app.container.is_registered(Queue):
            from .._activation import inactive

            raise LookupError(inactive(app, "queue", "schedule.job() queues the job"))
        app.run_in_context(_push, app.resolve(Queue), self.job, self.queue)


class Schedule:
    """The list of the tasks. It's filled in the ``schedule()`` method of the providers.

    You can ask for it in the constructor, in tests too, to know what starts and when::

        schedule.due(datetime(2026, 12, 14, 8, 0))   # the tasks of Monday at 8:00
    """

    def __init__(self, environment: str = "local", timezone: str | tzinfo | None = None) -> None:
        #: the environment (``APP_ENV``), for :meth:`Task.environments`.
        self.environment = environment
        #: the time zone of the times (``SCHEDULE_TIMEZONE``); ``None``: the server's time.
        self.timezone: tzinfo | None = _zone(timezone) if timezone is not None else None
        self.tasks: list[Task] = []

    def command(self, line: str) -> CommandTask:
        """A ``remige`` command with its arguments: ``command("db:export backup.sql")``."""
        return self._add(CommandTask(line))

    def call(self, target: type[Any] | Callable[..., Any]) -> CallTask:
        """A class with ``handle()`` or a function: ``call(ClearSessions)``."""
        return self._add(CallTask(target))

    def job(self, job: Job, *, queue: str | None = None) -> JobTask:
        """A job to queue: ``job(SendReport(month="current"))``."""
        return self._add(JobTask(job, queue))

    def due(self, now: datetime) -> list[Task]:
        """The tasks that start in the minute of ``now``, in the order they're written."""
        return [task for task in self.tasks if task.is_due(now, self.environment, self.timezone)]

    def _add[T: Task](self, task: T) -> T:
        self.tasks.append(task)
        return task


def _push(queue: Any, job: Job, name: str | None) -> None:
    queue.push(job, queue=name)


def _clock(text: str, where: str) -> tuple[int, int]:
    """``"08:30"`` → ``(8, 30)``."""
    hour, colon, minute = text.partition(":")
    if not (colon and hour.isdigit() and minute.isdigit() and len(minute) == 2):
        raise ValueError(f"{where}: write the time as HH:MM, e.g. '08:30', not '{text}'.")
    if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
        raise ValueError(f"{where}: '{text}' is not a valid time.")
    return int(hour), int(minute)


def _weekday(day: str | int) -> int:
    if isinstance(day, int):
        if not 0 <= day <= 7:
            raise ValueError(f"The day of the week goes from 0 to 7 (0 and 7: Sunday), not {day}.")
        return day % 7
    number = DAY_NAMES.get(day.strip().lower())
    if number is None:
        raise ValueError(f"Unknown day '{day}': write it as e.g. 'monday' or 'mon'.")
    return number


def _zone(zone: str | tzinfo) -> tzinfo:
    if not isinstance(zone, str):
        return zone
    try:
        return ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(
            f"Unknown time zone '{zone}': write it as 'Europe/Rome' or 'UTC' "
            "(if the system has no time zones: pip install tzdata)."
        ) from exc


def _in_zone(now: datetime, zone: tzinfo | None) -> datetime:
    """``now`` in the ``zone`` time zone; without a zone, the server's time."""
    if zone is None:
        return now if now.tzinfo is None else now.astimezone()
    return now.astimezone(zone)


def _inside(moment: time, start: time, end: time) -> bool:
    if start <= end:
        return start <= moment <= end
    return moment >= start or moment <= end  # the window crosses midnight
