"""Il :class:`Worker`: il processo che esegue i job della coda (``remige queue:work``)."""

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

    Ogni evento è una riga del logger ``remige.queue``: ``DEBUG`` per un job in corso, ``INFO``
    per uno fatto, ``WARNING`` per un job fallito che verrà riprovato, ``ERROR`` per uno fallito all'ultimo
    tentativo o illeggibile.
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
        """Esegue un job preso dalla coda; ``True`` se è riuscito.

        Ogni tentativo è un pezzo nuovo (``span_id``) della storia di chi ha messo in coda il
        job (``trace_id``): nel log le sue righe si legano a quelle della richiesta.
        """
        with _trace.traced(_trace.from_payload(reserved.payload)):
            return self._process(db, reserved)

    def _process(self, db: Connection, reserved: Reserved) -> bool:
        try:
            job: Job = loads(reserved.payload)
            if not isinstance(job, Job):
                raise PayloadError("il testo in coda non è un Job.")
        except Exception as exc:  # noqa: BLE001 - illeggibile: inutile riprovarlo
            logger.error(
                "Job #%s: illeggibile: %s",
                reserved.id,
                exc,
                extra={
                    "event.name": "remige.job.unreadable",
                    "remige.job.id": reserved.id,
                    "remige.job.queue": reserved.queue,
                },
            )
            self.queue.fail(db, reserved, _describe(exc), int(self.clock()))
            return False

        name = job.description()
        # i campi della riga, per chi legge il log in JSON (nel testo non si vedono)
        fields = {
            "remige.job.name": name,
            "remige.job.id": reserved.id,
            "remige.job.queue": reserved.queue,
            "remige.job.attempt": reserved.attempts,
        }
        logger.debug("Job %s: in corso", name, extra={"event.name": "remige.job.started", **fields})
        start = self.clock()  # dopo la riga "in corso": la durata è quella del job, non anche del log
        try:
            self._execute(job)
        except Exception as exc:  # noqa: BLE001 - un job fallito non ferma il worker
            elapsed = self._ms(start)  # una misura sola: il testo e il campo dicono lo stesso tempo
            attempt = f"tentativo {reserved.attempts} di {job.max_tries()}, {elapsed} ms"
            fields |= {"remige.job.max_tries": job.max_tries(), "remige.job.duration_ms": elapsed}
            if reserved.attempts < job.max_tries() and job.should_retry(exc):
                delay = job.retry_delay(reserved.attempts)
                logger.warning(
                    "Job %s: fallito (%s), riprovo tra %s s: %s",
                    name,
                    attempt,
                    delay,
                    exc,
                    extra={"event.name": "remige.job.retry", **fields, "remige.job.retry_in_s": delay},
                )
                self.queue.release(db, reserved.id, delay, int(self.clock()))
            else:
                logger.error(
                    "Job %s: fallito definitivamente (%s): %s",
                    name,
                    attempt,
                    exc,
                    exc_info=exc,
                    extra={"event.name": "remige.job.failed", **fields},
                )
                self.queue.fail(db, reserved, _describe(exc), int(self.clock()))
                self._failed(job, exc)
            return False
        elapsed = self._ms(start)  # appena finito il job: il suo tempo, non anche quello del database
        self.queue.delete(db, reserved.id)
        logger.info(
            "Job %s: fatto in %s ms",
            name,
            elapsed,
            extra={"event.name": "remige.job.done", **fields, "remige.job.duration_ms": elapsed},
        )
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
            logger.exception(
                "Job %s: errore in failed()",
                job.description(),
                extra={"event.name": "remige.job.failed_hook_error", "remige.job.name": job.description()},
            )

    def _ms(self, start: float) -> int:
        return round((self.clock() - start) * 1000)


def _call(job: Job) -> None:
    job.call(get_active_scope())


async def _call_async(job: Job) -> None:
    await job.call(get_active_scope())  # is_async(): handle è async def


async def _failed_async(job: Job, error: BaseException) -> None:
    await job.failed(error)


def _describe(error: BaseException) -> str:
    """L'errore con il traceback, per ``failed_jobs``."""
    return "".join(traceback.format_exception(error)).strip()
