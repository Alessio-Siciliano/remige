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

from ... import _trace
from ...exceptions import ConfigError
from .state import DONE, FAILED, ScheduleTableError

if TYPE_CHECKING:
    from ...application import Application
    from .schedule import Schedule, Task
    from .state import ScheduleStore

logger = logging.getLogger("remige.schedule")

#: perché un'attività con without_overlapping() non parte.
#: oltre questi secondi senza un giro, ``schedule:work`` è bloccato.
ALIVE_SECONDS = 90

SKIPPED = "già in corso, o già fatta in questo minuto"


@dataclass(frozen=True)
class TaskResult:
    """Com'è andata un'attività: ``fatto``, ``fallito`` o ``saltato``."""

    task: Task
    status: str
    detail: str = ""


class Scheduler:
    """Esegue le attività dello :class:`Schedule` che toccano nel minuto indicato.

    Una dopo l'altra, ognuna in uno scope suo; un'attività fallita non ferma le altre.
    Ogni passaggio finisce nel log ``remige.schedule``, una riga ``Attività <nome>: <stato>``:
    in corso e saltata a ``DEBUG``, fatta a ``INFO``, fallita a ``ERROR`` (con il traceback).
    Con ``store`` (il database) ricorda lo stato di ogni attività e gestisce i lucchetti di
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
        """Controlla che le attività con ``without_overlapping`` abbiano il database.

        Raises:
            ConfigError: se ne manca uno, con cosa fare.
        """
        if self.store is not None:
            return
        for task in self.schedule.tasks:
            if task.needs_locks:
                from .._activation import inactive

                reason = (
                    f"L'attività '{task.title}' usa without_overlapping(), che tiene il lucchetto "
                    "nel database"
                )
                raise ConfigError(
                    inactive(self.app, "database", reason)
                    + "\nPoi, una volta: remige schedule:table e remige migrate."
                )

    def run(self, now: datetime | None = None) -> list[TaskResult]:
        """Esegue le attività del minuto di ``now`` (default: adesso); restituisce com'è andata."""
        self.check()
        minute = (now or self.clock()).replace(second=0, microsecond=0)
        scheduled = [
            task
            for task in self.schedule.tasks
            if task.is_scheduled(minute, self.schedule.environment, self.schedule.timezone)
        ]
        # ricorda che è passato di qui: lo usa remige health per capire se lo scheduler gira
        if self.store is not None:
            store = self.store
            self._remember(lambda: store.mark(self.schedule.tasks, scheduled, _unix(minute)))
        return [
            self.run_task(task, minute)
            for task in scheduled
            if task.conditions_met(minute, self.schedule.timezone)
        ]

    def run_task(self, task: Task, minute: datetime) -> TaskResult:
        """Esegue un'attività, con il suo lucchetto e il suo stato.

        Ogni esecuzione è una storia nuova nel log (``trace_id``): i job che mette in coda la
        continuano.
        """
        with _trace.traced():
            return self._run_task(task, minute)

    def _run_task(self, task: Task, minute: datetime) -> TaskResult:
        try:
            skipped = self._skip_reason(task)
        except Exception as exc:  # noqa: BLE001 - es. la tabella manca
            return self._failed(task, exc, time.monotonic())
        if skipped:
            logger.debug(
                "Attività %s: saltata: %s",
                task.title,
                skipped,
                extra={
                    "event.name": "remige.task.skipped",
                    **_fields(task),
                    "remige.task.skip_reason": skipped,
                },
            )
            return TaskResult(task, "saltato", skipped)
        logger.debug(
            "Attività %s: in corso", task.title, extra={"event.name": "remige.task.started", **_fields(task)}
        )
        store = self.store
        if store is not None:
            self._remember(lambda: store.started(task.key, _unix(self.clock())))
        start = time.monotonic()  # dopo il database: la durata è quella dell'attività, non anche la sua
        result: TaskResult
        try:
            task.run(self.app)
        except Exception as exc:  # noqa: BLE001 - un'attività fallita non ferma le altre
            result = self._failed(task, exc, start)
        else:
            elapsed = _milliseconds(start)  # una misura sola: il testo e il campo dicono lo stesso tempo
            logger.info(
                "Attività %s: fatta in %s ms",
                task.title,
                elapsed,
                extra={"event.name": "remige.task.done", **_fields(task), "remige.task.duration_ms": elapsed},
            )
            result = TaskResult(task, "fatto")
        if store is not None:
            status, error = (FAILED, result.detail) if result.status == "fallito" else (DONE, None)
            self._remember(lambda: store.finished(task.key, status, _milliseconds(start), error))
            if task.overlap_minutes:
                # tenuto fino alla fine del minuto: un altro server che arriva dopo non la rifà
                end_of_minute = _unix(minute) + 59
                self._remember(lambda: store.release(task.key, end_of_minute, _unix(self.clock())))
        return result

    def _skip_reason(self, task: Task) -> str:
        """Perché l'attività non deve partire (il lucchetto è già preso), o ``""``."""
        if self.store is None or not task.overlap_minutes:
            return ""
        acquired = self.store.acquire(
            task.key, task.overlap_minutes * 60, _unix(self.clock()), task.title, task.expression
        )
        return "" if acquired else SKIPPED

    def _remember(self, action: Callable[[], None]) -> None:
        """Scrive lo stato; se la tabella manca non ferma niente (lo segnalano health e schedule:list)."""
        try:
            action()
        except ScheduleTableError as exc:
            logger.debug("Stato dell'attività non salvato: %s", exc)

    def _failed(self, task: Task, exc: Exception, start: float) -> TaskResult:
        # una tabella mancante si spiega da sola: niente traceback
        trace = not isinstance(exc, ScheduleTableError) and exc
        elapsed = _milliseconds(start)
        logger.error(
            "Attività %s: fallita (%s ms): %s",
            task.title,
            elapsed,
            exc,
            exc_info=trace,
            extra={"event.name": "remige.task.failed", **_fields(task), "remige.task.duration_ms": elapsed},
        )
        return TaskResult(task, "fallito", str(exc))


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
        #: l'ultima volta che il ciclo è passato (al massimo ogni secondo).
        self.heartbeat = clock()

    def alive(self) -> bool:
        """``True`` se il ciclo è passato negli ultimi 90 secondi (lo usa ``/livez``)."""
        return (self.clock() - self.heartbeat).total_seconds() <= ALIVE_SECONDS

    def stop(self) -> None:
        """Smette di lanciare minuti nuovi (lo usa il segnale SIGTERM)."""
        self._stop.set()

    def run(self, max_minutes: int | None = None) -> int:
        """Lancia lo scheduler a ogni minuto finché non viene fermato; restituisce quanti minuti."""
        minutes = 0
        next_minute = self.clock().replace(second=0, microsecond=0) + timedelta(minutes=1)
        while not self._stop.is_set() and (max_minutes is None or minutes < max_minutes):
            self.heartbeat = self.clock()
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


def _milliseconds(start: float) -> int:
    return round((time.monotonic() - start) * 1000)


def _fields(task: Task) -> dict[str, object]:
    """I campi di un'attività nelle righe del log, per chi lo legge in JSON."""
    return {"remige.task.name": task.title, "remige.task.schedule": task.expression}
