"""Il :class:`Worker`: il processo che esegue i job della coda (``remige queue:work``)."""

from __future__ import annotations

import asyncio
import logging
import time
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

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
    """Le opzioni di ``queue:work``."""

    queues: Sequence[str] = ("default",)
    #: secondi di attesa quando la coda è vuota, prima di guardare di nuovo.
    sleep: float = 3.0
    #: esce quando la coda è vuota, invece di aspettare.
    stop_when_empty: bool = False
    #: esce dopo questo numero di job (0: mai).
    max_jobs: int = 0
    #: esce dopo questi secondi (0: mai), finito il job in corso.
    max_time: float = 0.0


class Worker:
    """Prende i job dalla coda uno alla volta e li esegue, ognuno in uno **scope suo**.

    - riuscito: il job esce dalla coda;
    - fallito con tentativi rimasti: torna in coda, dopo il ``backoff`` del job;
    - fallito all'ultimo tentativo, con un errore che ``job.should_retry()`` dice di non
      riprovare, o illeggibile: passa in ``failed_jobs`` e il worker chiama ``job.failed(errore)``.

    Un errore in un job non ferma il worker: viene scritto nel log e si passa al prossimo.
    """

    def __init__(
        self,
        app: Application,
        queue: DatabaseQueue,
        output: Callable[[str], None] = print,
        clock: Callable[[], float] = time.time,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.app = app
        self.queue = queue
        self.output = output
        self.clock = clock
        self.sleeper = sleeper
        self._stop = False
        #: l'ultima volta che il ciclo è passato a guardare la coda (secondi Unix).
        self.heartbeat = clock()

    def stop(self) -> None:
        """Chiede di fermarsi dopo il job in corso (lo usa il segnale SIGTERM)."""
        self._stop = True

    def alive(self) -> bool:
        """``True`` se il ciclo è passato da poco: entro ``retry_after`` + 60 secondi.

        Un job più lungo di ``retry_after`` torna comunque disponibile per un altro worker, quindi
        oltre quel limite questo worker è da considerare bloccato (lo usa ``/livez``).
        """
        return self.clock() - self.heartbeat <= self.queue.retry_after + 60

    def run(self, options: WorkerOptions) -> int:
        """Esegue i job finché non è il momento di fermarsi; restituisce quanti ne ha eseguiti."""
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
        """Esegue un job preso dalla coda; ``True`` se è riuscito."""
        try:
            job: Job = loads(reserved.payload)
            if not isinstance(job, Job):
                raise PayloadError("il testo in coda non è un Job.")
        except Exception as exc:  # noqa: BLE001 - illeggibile: inutile riprovarlo
            self._line(f"job #{reserved.id}", "ILLEGGIBILE")
            logger.error("Job #%s illeggibile: %s", reserved.id, exc)
            self.queue.fail(db, reserved, _describe(exc), int(self.clock()))
            return False

        name = job.description()
        start = self.clock()
        self._line(name, "in corso")
        try:
            self._execute(job)
        except Exception as exc:  # noqa: BLE001 - un job fallito non ferma il worker
            elapsed = self._elapsed(start)
            if reserved.attempts < job.max_tries() and job.should_retry(exc):
                delay = job.retry_delay(reserved.attempts)
                self._line(name, f"FALLITO, riprovo tra {delay} s ({elapsed})")
                logger.warning("Job %s fallito (tentativo %s): %s", name, reserved.attempts, exc)
                self.queue.release(db, reserved.id, delay, int(self.clock()))
            else:
                self._line(name, f"FALLITO ({elapsed})")
                logger.error("Job %s fallito definitivamente", name, exc_info=exc)
                self.queue.fail(db, reserved, _describe(exc), int(self.clock()))
                self._failed(job, exc)
            return False
        self.queue.delete(db, reserved.id)
        self._line(name, f"fatto ({self._elapsed(start)})")
        return True

    def _execute(self, job: Job) -> None:
        if job.is_async():
            asyncio.run(self.app.run_in_context_async(_call_async, job))
        else:
            self.app.run_in_context(_call, job)

    def _failed(self, job: Job, error: BaseException) -> None:
        """``job.failed(errore)``, in uno scope suo: un errore qui finisce nel log, non ferma il worker."""
        try:
            if job.failed_is_async():
                asyncio.run(self.app.run_in_context_async(_failed_async, job, error))
            else:
                self.app.run_in_context(job.failed, error)
        except Exception:  # noqa: BLE001
            logger.exception("Errore in %s.failed()", job.description())

    def _line(self, name: str, status: str) -> None:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.clock()))
        self.output(f"{stamp}  {name:<40} {status}")

    def _elapsed(self, start: float) -> str:
        return f"{(self.clock() - start) * 1000:.0f} ms"


def _call(job: Job) -> None:
    job.call(get_active_scope())


async def _call_async(job: Job) -> None:
    await job.call(get_active_scope())  # is_async(): handle è async def


async def _failed_async(job: Job, error: BaseException) -> None:
    await job.failed(error)


def _describe(error: BaseException) -> str:
    """L'errore con il traceback, per ``failed_jobs``."""
    return "".join(traceback.format_exception(error)).strip()
