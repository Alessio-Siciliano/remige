"""Lo :class:`Schedule`: l'elenco delle attività, ognuna con il suo orario.

Le attività si scrivono nel metodo ``schedule()`` di un provider::

    class AppProvider(ServiceProvider):
        def schedule(self, schedule: Schedule) -> None:
            schedule.command("db:export backup.sql").daily_at("02:00")
            schedule.call(PulisciSessioni).every_fifteen_minutes()
            schedule.job(MandaReport(mese="corrente")).weekly_on("monday", "08:00")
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
    """Un'attività dello scheduler: **cosa** fare (comando, classe, job) e **quando**.

    Senza un metodo di frequenza l'attività gira ogni minuto. I metodi restituiscono
    l'attività stessa, quindi si scrivono uno dopo l'altro::

        schedule.command("cache:clear").weekdays().at("07:30").environments("production")
    """

    def __init__(self, description: str, identity: str | None = None) -> None:
        #: cosa fa l'attività, generato dal suo bersaglio (es. ``db:export backup.sql``).
        self.description = description
        self._identity = identity or description
        self._fields = ["*", "*", "*", "*", "*"]
        self._title: str | None = None
        self._timezone: tzinfo | None = None
        self._environments: tuple[str, ...] = ()
        self._between: tuple[time, time] | None = None
        self._conditions: list[Callable[[], bool]] = []
        #: minuti dopo i quali il lucchetto di :meth:`without_overlapping` scade (0: non lo usa).
        self.overlap_minutes = 0

    # -- cosa ---------------------------------------------------------------------------------

    @abstractmethod
    def run(self, app: Application) -> None:
        """Esegue l'attività; un errore è un'eccezione."""

    # -- quando: le frequenze -------------------------------------------------------------------

    def cron(self, expression: str) -> Self:
        """Un'espressione cron completa: ``cron("*/10 8-18 * * 1-5")``."""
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
        """All'inizio di ogni ora."""
        return self._set(minute="0")

    def hourly_at(self, minute: int) -> Self:
        """Ogni ora, a quel minuto: ``hourly_at(15)`` → 00:15, 01:15, ..."""
        if not 0 <= minute <= 59:
            raise ValueError(f"hourly_at(): il minuto va da 0 a 59, non {minute}.")
        return self._set(minute=str(minute))

    def every_two_hours(self) -> Self:
        return self._set(minute="0", hour="*/2")

    def every_six_hours(self) -> Self:
        return self._set(minute="0", hour="*/6")

    def daily(self) -> Self:
        """Ogni giorno a mezzanotte."""
        return self._set(minute="0", hour="0")

    def daily_at(self, at: str) -> Self:
        """Ogni giorno a quell'ora: ``daily_at("02:30")`` (con ``weekdays()``: i giorni feriali)."""
        return self.at(at)

    def at(self, at: str) -> Self:
        """L'ora, per i giorni scelti con gli altri metodi: ``mondays().at("08:00")``."""
        hour, minute = _clock(at, "at()")
        return self._set(minute=str(minute), hour=str(hour))

    def twice_daily(self, first: int = 1, second: int = 13) -> Self:
        """Due volte al giorno, all'inizio di quelle ore (default 01:00 e 13:00)."""
        for hour in (first, second):
            if not 0 <= hour <= 23:
                raise ValueError(f"twice_daily(): l'ora va da 0 a 23, non {hour}.")
        return self._set(minute="0", hour=f"{first},{second}")

    def weekly(self) -> Self:
        """Ogni domenica a mezzanotte."""
        return self._set(minute="0", hour="0", day="*", weekday="0")

    def weekly_on(self, day: str | int, at: str = "00:00") -> Self:
        """Ogni settimana, quel giorno e a quell'ora: ``weekly_on("monday", "08:00")``."""
        return self.days(day).at(at)

    def monthly(self) -> Self:
        """Il primo del mese a mezzanotte."""
        return self._set(minute="0", hour="0", day="1", weekday="*")

    def monthly_on(self, day: int = 1, at: str = "00:00") -> Self:
        """Ogni mese, quel giorno e a quell'ora: ``monthly_on(15, "03:00")``."""
        if not 1 <= day <= 31:
            raise ValueError(f"monthly_on(): il giorno va da 1 a 31, non {day}.")
        return self._set(day=str(day), weekday="*").at(at)

    def yearly(self) -> Self:
        """Il primo gennaio a mezzanotte."""
        return self._set(minute="0", hour="0", day="1", month="1", weekday="*")

    # -- quando: i giorni della settimana ---------------------------------------------------

    def days(self, *days: str | int) -> Self:
        """Solo quei giorni della settimana: ``days("monday", "thursday")`` (0 o 7 = domenica)."""
        if not days:
            raise ValueError("days(): indica almeno un giorno.")
        numbers = sorted({_weekday(day) for day in days})
        return self._set(weekday=",".join(map(str, numbers)))

    def weekdays(self) -> Self:
        """Dal lunedì al venerdì."""
        return self._set(weekday="1-5")

    def weekends(self) -> Self:
        """Sabato e domenica."""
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

    # -- condizioni e opzioni ---------------------------------------------------------------

    def between(self, start: str, end: str) -> Self:
        """Solo tra queste ore, estremi compresi: ``between("08:00", "18:00")``.

        Con ``start`` dopo ``end`` la fascia passa la mezzanotte: ``between("22:00", "06:00")``.
        """
        self._between = (time(*_clock(start, "between()")), time(*_clock(end, "between()")))
        return self

    def when(self, condition: Callable[[], bool]) -> Self:
        """Solo se ``condition()`` restituisce ``True`` (chiamata solo quando è l'ora)."""
        self._conditions.append(condition)
        return self

    def environments(self, *names: str) -> Self:
        """Solo in questi ambienti (``APP_ENV``): ``environments("production")``."""
        self._environments = names
        return self

    def timezone(self, zone: str | tzinfo) -> Self:
        """Il fuso orario degli orari di questa attività: ``timezone("Europe/Rome")``.

        Senza, vale ``SCHEDULE_TIMEZONE`` o, se non c'è, l'ora del server.
        """
        self._timezone = _zone(zone)
        return self

    def name(self, title: str) -> Self:
        """Il nome mostrato nell'output e in ``schedule:list``: ``name("backup notturno")``."""
        self._title = title
        return self

    def without_overlapping(self, expires_after: int = 1440) -> Self:
        """Mai due volte insieme, nemmeno su server diversi. **Vuole il database.**

        Non parte se il giro precedente è ancora in corso, qui o su un altro server; e in ogni
        minuto parte su un server solo (finita, l'attività tiene il lucchetto fino alla fine del
        minuto).

        Args:
            expires_after: minuti dopo i quali il lucchetto scade comunque, se il processo
                che lo teneva si è fermato senza liberarlo (default 1440, un giorno).
        """
        if expires_after < 1:
            raise ValueError("without_overlapping(): expires_after è almeno 1 minuto.")
        self.overlap_minutes = expires_after
        return self

    # -- letti dallo scheduler --------------------------------------------------------------

    @property
    def title(self) -> str:
        """Il nome mostrato: quello di :meth:`name`, o la descrizione."""
        return self._title or self.description

    @property
    def expression(self) -> str:
        """L'espressione cron dell'attività, es. ``0 2 * * *``."""
        return " ".join(self._fields)

    @property
    def needs_locks(self) -> bool:
        """``True`` se usa :meth:`without_overlapping` (cioè il database)."""
        return bool(self.overlap_minutes)

    @property
    def key(self) -> str:
        """Un nome stabile per i lucchetti, uguale su ogni server: cosa fa e quando."""
        return hashlib.sha256(f"{self._identity}|{self.expression}".encode()).hexdigest()[:24]

    @property
    def zone(self) -> tzinfo | None:
        return self._timezone

    def is_due(self, now: datetime, environment: str = "local", default_zone: tzinfo | None = None) -> bool:
        """``True`` se l'attività deve partire nel minuto di ``now``."""
        return self.is_scheduled(now, environment, default_zone) and self.conditions_met(now, default_zone)

    def runs_in(self, environment: str) -> bool:
        """``True`` se l'attività vale in questo ambiente (vedi :meth:`environments`)."""
        return not self._environments or environment in self._environments

    def is_scheduled(
        self, now: datetime, environment: str = "local", default_zone: tzinfo | None = None
    ) -> bool:
        """``True`` se nel minuto di ``now`` tocca a lei, prima di guardare ``between`` e ``when``."""
        if not self.runs_in(environment):
            return False
        return Cron.parse(self.expression).matches(_in_zone(now, self._timezone or default_zone))

    def conditions_met(self, now: datetime, default_zone: tzinfo | None = None) -> bool:
        """``True`` se ``between`` e le condizioni di ``when`` le permettono di partire adesso."""
        local = _in_zone(now, self._timezone or default_zone)
        if self._between is not None and not _inside(local.time(), *self._between):
            return False
        return all(condition() for condition in self._conditions)

    def last_scheduled(self, before: datetime, default_zone: tzinfo | None = None) -> datetime:
        """L'ultimo minuto, fino a ``before`` compreso, in cui toccava a lei (senza ``between`` e ``when``).

        Raises:
            ValueError: se non scatta mai.
        """
        return Cron.parse(self.expression).last_before(_in_zone(before, self._timezone or default_zone))

    def next_run(self, now: datetime, default_zone: tzinfo | None = None) -> datetime:
        """Il prossimo minuto in cui partirà (senza contare ``between`` e ``when``)."""
        return Cron.parse(self.expression).next_after(_in_zone(now, self._timezone or default_zone))

    def options(self) -> list[str]:
        """Le opzioni attive, per ``schedule:list``."""
        found = []
        if self._timezone is not None:
            found.append(str(self._timezone))
        if self._between is not None:
            found.append(f"tra le {self._between[0]:%H:%M} e le {self._between[1]:%H:%M}")
        if self._environments:
            found.append("solo " + ", ".join(self._environments))
        if self._conditions:
            found.append("con condizione")
        if self.overlap_minutes:
            found.append("without_overlapping")
        return found

    def _set(self, **fields: str) -> Self:
        names = ("minute", "hour", "day", "month", "weekday")
        for name, value in fields.items():
            self._fields[names.index(name)] = value
        Cron.parse(self.expression)  # un valore sbagliato è un errore subito, non a runtime
        return self


class CommandTask(Task):
    """Un comando ``remige``, con i suoi argomenti: ``schedule.command("db:export backup.sql")``."""

    def __init__(self, line: str) -> None:
        self.argv = shlex.split(line)
        if not self.argv:
            raise ValueError("schedule.command(): indica il comando, es. 'db:export backup.sql'.")
        super().__init__(" ".join(self.argv))

    def run(self, app: Application) -> None:
        if self.argv[0] not in app.console.commands:
            raise LookupError(f"Il comando '{self.argv[0]}' non esiste (vedi: remige --help).")
        code = app.console.run(list(self.argv))
        if code != 0:
            raise RuntimeError(f"il comando è uscito con codice {code}")


class CallTask(Task):
    """Una classe con ``handle()`` (creata dal container) o una funzione.

    Le dipendenze si chiedono come parametri di ``handle`` (o della funzione), come nei job;
    quelle di una classe anche nel costruttore. Gira in uno scope suo; può essere ``async``.
    """

    def __init__(self, target: type[Any] | Callable[..., Any]) -> None:
        if isinstance(target, type):
            if not callable(getattr(target, "handle", None)):
                raise TypeError(f"schedule.call(): {target.__qualname__} deve avere un metodo handle().")
        elif not callable(target):
            raise TypeError(f"schedule.call() vuole una classe con handle() o una funzione, non {target!r}.")
        self.target = target
        name = getattr(target, "__qualname__", repr(target))
        module = getattr(target, "__module__", "")
        # nell'output il nome breve (senza "funzione.<locals>."), nei lucchetti quello completo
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
    """Un job, messo in coda all'orario: ``schedule.job(MandaReport(mese="corrente"))``.

    Lo esegue il worker (``remige queue:work``), con i suoi tentativi; con ``QUEUE_DRIVER=sync``
    parte subito. Serve ``QueueProvider``.
    """

    job: Job
    queue: str | None

    def __init__(self, job: Job, queue: str | None = None) -> None:
        if not isinstance(job, Job) or not dataclasses.is_dataclass(job):
            raise TypeError(
                f"schedule.job(): {type(job).__qualname__} non è un job (una @dataclass sottoclasse di Job)."
            )
        self.job = job
        self.queue = queue
        super().__init__(job.description(), f"{type(job).__module__}.{job!r}|{queue}")

    def run(self, app: Application) -> None:
        from ..queue import Queue

        if not app.container.is_registered(Queue):
            from .._activation import inactive

            raise LookupError(inactive(app, "queue", "schedule.job() mette il job in coda"))
        app.run_in_context(_push, app.resolve(Queue), self.job, self.queue)


class Schedule:
    """L'elenco delle attività. Si riempie nel metodo ``schedule()`` dei provider.

    Si può chiedere nel costruttore, anche nei test, per sapere cosa parte e quando::

        schedule.due(datetime(2026, 12, 14, 8, 0))   # le attività di lunedì alle 8:00
    """

    def __init__(self, environment: str = "local", timezone: str | tzinfo | None = None) -> None:
        #: l'ambiente (``APP_ENV``), per :meth:`Task.environments`.
        self.environment = environment
        #: il fuso degli orari (``SCHEDULE_TIMEZONE``); ``None``: l'ora del server.
        self.timezone: tzinfo | None = _zone(timezone) if timezone is not None else None
        self.tasks: list[Task] = []

    def command(self, line: str) -> CommandTask:
        """Un comando ``remige`` con i suoi argomenti: ``command("db:export backup.sql")``."""
        return self._add(CommandTask(line))

    def call(self, target: type[Any] | Callable[..., Any]) -> CallTask:
        """Una classe con ``handle()`` o una funzione: ``call(PulisciSessioni)``."""
        return self._add(CallTask(target))

    def job(self, job: Job, *, queue: str | None = None) -> JobTask:
        """Un job da mettere in coda: ``job(MandaReport(mese="corrente"))``."""
        return self._add(JobTask(job, queue))

    def due(self, now: datetime) -> list[Task]:
        """Le attività che partono nel minuto di ``now``, nell'ordine in cui sono scritte."""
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
        raise ValueError(f"{where}: l'ora si scrive HH:MM, es. '08:30', non '{text}'.")
    if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
        raise ValueError(f"{where}: '{text}' non è un'ora valida.")
    return int(hour), int(minute)


def _weekday(day: str | int) -> int:
    if isinstance(day, int):
        if not 0 <= day <= 7:
            raise ValueError(f"Il giorno della settimana va da 0 a 7 (0 e 7: domenica), non {day}.")
        return day % 7
    number = DAY_NAMES.get(day.strip().lower())
    if number is None:
        raise ValueError(f"Giorno '{day}' sconosciuto: scrivilo in inglese, es. 'monday' o 'mon'.")
    return number


def _zone(zone: str | tzinfo) -> tzinfo:
    if not isinstance(zone, str):
        return zone
    try:
        return ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(
            f"Fuso orario '{zone}' sconosciuto: si scrive come 'Europe/Rome' o 'UTC' "
            "(se il sistema non ha i fusi: pip install tzdata)."
        ) from exc


def _in_zone(now: datetime, zone: tzinfo | None) -> datetime:
    """``now`` nel fuso ``zone``; senza fuso, l'ora del server."""
    if zone is None:
        return now if now.tzinfo is None else now.astimezone()
    return now.astimezone(zone)


def _inside(moment: time, start: time, end: time) -> bool:
    if start <= end:
        return start <= moment <= end
    return moment >= start or moment <= end  # la fascia passa la mezzanotte
