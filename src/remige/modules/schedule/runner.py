"""Chi esegue le attività: :class:`Scheduler` (``schedule:run``) e :class:`ScheduleWorker`
(``schedule:work``).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from ...exceptions import ConfigError
from .locks import LockTableError

if TYPE_CHECKING:
    from ...application import Application
    from .locks import ScheduleLocks
    from .schedule import Schedule, Task

logger = logging.getLogger("remige.schedule")

#: perché un'attività con without_overlapping() non parte.
SKIPPED = "già in corso, o già fatta in questo minuto"


@dataclass(frozen=True)
class TaskResult:
    """Com'è andata un'attività: ``fatto``, ``fallito`` o ``saltato``."""

    task: Task
    status: str
    detail: str = ""


class Scheduler:
    """Esegue le attività dello :class:`Schedule` che toccano nel minuto indicato.

    Una dopo l'altra, ognuna in uno scope suo; un'attività fallita finisce nel log e non
    ferma le altre.
    """

    def __init__(
        self,
        app: Application,
        schedule: Schedule,
        locks: ScheduleLocks | None = None,
        output: Callable[[str], None] = print,
        clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self.app = app
        self.schedule = schedule
        self.locks = locks
        self.output = output
        self.clock = clock

    def check(self) -> None:
        """Controlla che le attività con ``without_overlapping`` abbiano il database.

        Raises:
            ConfigError: se ne manca uno, con cosa fare.
        """
        if self.locks is not None:
            return
        for task in self.schedule.tasks:
            if task.needs_locks:
                raise ConfigError(
                    f"L'attività '{task.title}' usa without_overlapping(), che vuole il database: aggiungi "
                    "DatabaseProvider, poi lancia una volta remige schedule:table e remige migrate."
                )

    def run(self, now: datetime | None = None) -> list[TaskResult]:
        """Esegue le attività del minuto di ``now`` (default: adesso); restituisce com'è andata."""
        self.check()
        minute = (now or self.clock()).replace(second=0, microsecond=0)
        return [self.run_task(task, minute) for task in self.schedule.due(minute)]

    def run_task(self, task: Task, minute: datetime) -> TaskResult:
        """Esegue un'attività, con i suoi lucchetti."""
        try:
            skipped = self._skip_reason(task, minute)
        except Exception as exc:  # noqa: BLE001 - es. la tabella dei lucchetti manca
            return self._failed(task, exc, time.monotonic())
        if skipped:
            self._line(task, f"saltata ({skipped})")
            return TaskResult(task, "saltato", skipped)
        start = time.monotonic()
        self._line(task, "in corso")
        try:
            task.run(self.app)
        except Exception as exc:  # noqa: BLE001 - un'attività fallita non ferma le altre
            return self._failed(task, exc, start)
        finally:
            if task.overlap_minutes and self.locks is not None:
                # tenuto fino alla fine del minuto: un altro server che arriva dopo non la rifà
                end_of_minute = _unix(minute) + 59
                self.locks.release(_running(task), keep_until=end_of_minute, now=_unix(self.clock()))
        self._line(task, f"fatta ({_elapsed(start)})")
        return TaskResult(task, "fatto")

    def _skip_reason(self, task: Task, minute: datetime) -> str:
        """Perché l'attività non deve partire (lucchetti già presi), o ``""``."""
        if self.locks is None or not task.overlap_minutes:
            return ""
        if not self.locks.acquire(_running(task), task.overlap_minutes * 60, now=_unix(self.clock())):
            return SKIPPED
        return ""

    def _failed(self, task: Task, exc: Exception, start: float) -> TaskResult:
        self._line(task, f"FALLITA ({_elapsed(start)}): {exc}")
        # una tabella mancante si spiega da sola: niente traceback
        logger.error("Attività %s fallita", task.title, exc_info=not isinstance(exc, LockTableError) and exc)
        return TaskResult(task, "fallito", str(exc))

    def _line(self, task: Task, status: str) -> None:
        stamp = self.clock().strftime("%Y-%m-%d %H:%M:%S")
        self.output(f"{stamp}  {task.title:<40} {status}")


class ScheduleWorker:
    """Il "cron dentro Remige" di ``schedule:work``: all'inizio di ogni minuto lancia lo scheduler.

    Ogni minuto parte in un thread suo, così un'attività lunga non fa saltare i minuti dopo
    (per non farla ripartire mentre è in corso: ``without_overlapping()``). :meth:`stop`
    ferma il ciclo, e si aspetta che le attività in corso finiscano.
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

    def stop(self) -> None:
        """Smette di lanciare minuti nuovi (lo usa il segnale SIGTERM)."""
        self._stop.set()

    def run(self, max_minutes: int | None = None) -> int:
        """Lancia lo scheduler a ogni minuto finché non viene fermato; restituisce quanti minuti."""
        minutes = 0
        next_minute = self.clock().replace(second=0, microsecond=0) + timedelta(minutes=1)
        while not self._stop.is_set() and (max_minutes is None or minutes < max_minutes):
            wait = (next_minute - self.clock()).total_seconds()
            if wait > 0:
                self.sleeper(min(wait, 1.0))  # a passi di un secondo: Ctrl+C risponde subito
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
    """Secondi Unix (un orario senza fuso è l'ora del server)."""
    return int(moment.timestamp())


def _running(task: Task) -> str:
    return f"{task.key}:in-corso"


def _elapsed(start: float) -> str:
    return f"{(time.monotonic() - start) * 1000:.0f} ms"
