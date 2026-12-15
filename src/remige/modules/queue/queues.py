"""Le code: :class:`Queue` e le sue implementazioni, scelte da ``QUEUE_DRIVER``.

    ============  ===========================================================================
    ``sync``      :class:`SyncQueue`: esegue il job subito, senza worker (default, sviluppo)
    ``database``  :class:`DatabaseQueue`: salva il job in una tabella; lo esegue ``queue:work``
    ============  ===========================================================================

Nei test: :class:`FakeQueue`, che registra i job senza eseguirli.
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
from ..database.connection import quote
from .job import Job
from .payload import dumps, loads

if TYPE_CHECKING:
    from ...application import Application
    from ..database import Connection, Database


class Queue(ABC):
    """Mette i job in coda: ``queue.push(InviaReport(utente_id=7))``.

    Dentro un metodo ``@transactional`` il job entra in coda solo **dopo il commit**: con il
    rollback non parte, così non lavora su dati che non esistono.
    """

    #: ``True`` se il job è eseguito dallo stesso processo che lo mette in coda (sync, fake).
    same_process = False

    def __init__(self, default_queue: str = "default") -> None:
        #: la coda dei job che non ne indicano una.
        self.default_queue = default_queue

    def push(self, job: Job, *, delay: float | timedelta = 0, queue: str | None = None) -> None:
        """Mette ``job`` in coda.

        Args:
            job: il lavoro, un'istanza di una dataclass sottoclasse di :class:`Job`.
            delay: dopo quanti secondi (o ``timedelta``) può partire.
            queue: il nome della coda; senza, quella del job o ``QUEUE_NAME``.

        Raises:
            TypeError: se ``job`` non è un job valido o ha dati che non si possono salvare.
        """
        name, payload, seconds = self._prepare(job, delay, queue)
        _after_commit(lambda: self._store(job, payload, name, seconds))

    async def push_async(self, job: Job, *, delay: float | timedelta = 0, queue: str | None = None) -> None:
        """Come :meth:`push`, da codice ``async``: serve con ``QUEUE_DRIVER=sync`` e un job ``async``."""
        name, payload, seconds = self._prepare(job, delay, queue)
        outcome = _after_commit(lambda: self._store_async(job, payload, name, seconds))
        if inspect.isawaitable(outcome):
            await outcome

    def _prepare(self, job: Job, delay: float | timedelta, queue: str | None) -> tuple[str, str, float]:
        if not isinstance(job, Job) or not dataclasses.is_dataclass(job):
            raise TypeError(
                f"{type(job).__qualname__} non è un job: dev'essere una @dataclass sottoclasse di Job."
            )
        job.handler()  # un job senza handle() è un errore subito, non nel worker
        seconds = delay.total_seconds() if isinstance(delay, timedelta) else float(delay)
        if seconds < 0:
            raise ValueError(f"delay non può essere negativo: {delay!r}.")
        # il job continua la storia di chi lo mette in coda: nel log hanno lo stesso trace_id
        trace = _trace.current()
        payload = dumps(job, self.same_process, trace.trace_id if trace else None)
        return queue or job.queue_name() or self.default_queue, payload, seconds

    @abstractmethod
    def _store(self, job: Job, payload: str, queue: str, delay: float) -> None:
        """Salva (o esegue) il job: l'implementazione di ogni coda."""

    async def _store_async(self, job: Job, payload: str, queue: str, delay: float) -> None:
        self._store(job, payload, queue, delay)


def _after_commit(action: Callable[[], Any]) -> Any:
    """Esegue ``action`` dopo il commit, se c'è una transazione in corso; altrimenti subito."""
    try:
        scope = get_active_scope()
    except NoActiveScopeError:
        return action()
    if scope.in_transaction:
        scope.after_commit(action)
        return None
    return action()


class SyncQueue(Queue):
    """Esegue il job **subito**, in uno scope suo, come farebbe il worker. Niente da avviare.

    Utile in sviluppo: il job passa comunque da JSON e ritorno, quindi un dato che non si
    può mettere in coda dà errore anche qui. ``delay`` è ignorato e non ci sono altri
    tentativi: un errore arriva a chi ha chiamato :meth:`push`.
    """

    same_process = True

    def __init__(self, app: Application, default_queue: str = "default") -> None:
        super().__init__(default_queue)
        self.app = app

    def _store(self, job: Job, payload: str, queue: str, delay: float) -> None:
        copy: Job = loads(payload)
        if copy.is_async():
            raise AsyncResourceError(
                f"Il job {copy.description()} è async: con QUEUE_DRIVER=sync mettilo in coda con "
                "`await queue.push_async(...)`."
            )
        with _trace.traced(_trace.from_payload(payload)):  # come nel worker: un pezzo suo
            self.app.run_in_context(_run_sync, copy)

    async def _store_async(self, job: Job, payload: str, queue: str, delay: float) -> None:
        copy: Job = loads(payload)
        with _trace.traced(_trace.from_payload(payload)):
            await self.app.run_in_context_async(_run_async, copy)


def _run_sync(job: Job) -> None:
    job.call(get_active_scope())


async def _run_async(job: Job) -> None:
    outcome = job.call(get_active_scope())
    if inspect.isawaitable(outcome):
        await outcome


@dataclass(frozen=True)
class Reserved:
    """Un job preso dal worker: la riga della tabella ``jobs``."""

    id: int
    queue: str
    payload: str
    attempts: int


@dataclass(frozen=True)
class FailedJob:
    """Un job fallito, nella tabella ``failed_jobs``."""

    id: int
    queue: str
    payload: str
    exception: str
    failed_at: int

    @property
    def name(self) -> str:
        """Il nome del job, letto dal JSON senza importarne la classe."""
        import json

        try:
            path = json.loads(self.payload).get("class", "")
        except (ValueError, AttributeError):
            return "?"
        return str(path).rpartition(":")[2] or "?"


class DatabaseQueue(Queue):
    """La coda in una tabella del database: ``push`` inserisce, ``remige queue:work`` esegue.

    Le tabelle (``jobs`` e ``failed_jobs``) si creano con una migrazione:
    ``remige queue:table`` e poi ``remige migrate``.

    I tempi sono secondi Unix (interi): funzionano uguali su ogni database.
    """

    def __init__(
        self,
        database: Database,
        table: str = "jobs",
        failed_table: str = "failed_jobs",
        retry_after: int = 90,
        default_queue: str = "default",
    ) -> None:
        super().__init__(default_queue)
        self.database = database
        self.table = table
        self.failed_table = failed_table
        #: dopo quanti secondi un job preso da un worker che non ha finito torna disponibile.
        self.retry_after = retry_after

    def _store(self, job: Job, payload: str, queue: str, delay: float) -> None:
        now = int(time.time())
        db = self.database.connect()
        try:
            db.table(self.table).insert(
                {
                    "queue": queue,
                    "payload": payload,
                    "attempts": 0,
                    "reserved_at": None,
                    "available_at": now + int(delay),
                    "created_at": now,
                }
            )
            db.commit()
        finally:
            db.close()

    # -- il worker ----------------------------------------------------------------------------

    def reserve(self, db: Connection, queues: Iterable[str], now: int | None = None) -> Reserved | None:
        """Prende il prossimo job disponibile delle code ``queues`` (nell'ordine), o ``None``.

        Lo segna come preso (``reserved_at``) e conta il tentativo, in un'unica istruzione:
        due worker non prendono mai lo stesso job. Su PostgreSQL con ``FOR UPDATE SKIP
        LOCKED``, così i worker non si aspettano a vicenda.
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

    def delete(self, db: Connection, job_id: int) -> None:
        """Toglie il job dalla coda: è finito."""
        db.table(self.table).where("id", job_id).delete()
        db.commit()

    def release(self, db: Connection, job_id: int, delay: int, now: int | None = None) -> None:
        """Rimette il job in coda, disponibile tra ``delay`` secondi: un altro tentativo."""
        now = int(time.time()) if now is None else now
        db.table(self.table).where("id", job_id).update({"reserved_at": None, "available_at": now + delay})
        db.commit()

    def fail(self, db: Connection, job: Reserved, exception: str, now: int | None = None) -> None:
        """Sposta il job in ``failed_jobs``: tentativi finiti (o job illeggibile)."""
        now = int(time.time()) if now is None else now
        db.table(self.failed_table).insert(
            {"queue": job.queue, "payload": job.payload, "exception": exception, "failed_at": now}
        )
        db.table(self.table).where("id", job.id).delete()
        db.commit()

    def size(self, db: Connection, queue: str | None = None) -> int:
        """Quanti job ci sono in coda (di una coda, o di tutte)."""
        query = db.table(self.table)
        if queue is not None:
            query.where("queue", queue)
        return query.count()

    # -- i job falliti ------------------------------------------------------------------------

    def failed(self, db: Connection) -> list[FailedJob]:
        """I job falliti, dal più vecchio."""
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
        """Rimette in coda i job falliti (``ids``, o tutti) con i tentativi da capo; restituisce quanti."""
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
        """Elimina un job fallito; ``False`` se non c'era."""
        deleted = db.table(self.failed_table).where("id", job_id).delete()
        db.commit()
        return deleted > 0

    def flush(self, db: Connection) -> int:
        """Elimina tutti i job falliti; restituisce quanti."""
        count = db.table(self.failed_table).count()
        db.table(self.failed_table).truncate()
        db.commit()
        return count

    def _sql(self, sql: str) -> str:
        return sql.replace("?", self.database.placeholder)


@dataclass(frozen=True)
class Pushed:
    """Un job messo in coda in un test, con :class:`FakeQueue`."""

    job: Job
    queue: str
    delay: float


class FakeQueue(Queue):
    """Per i test: registra i job in :attr:`pushed` invece di eseguirli.

    ::

        with app.override(Queue, FakeQueue()) as queue:
            ...
        queue.assert_pushed(InviaReport, lambda job: job.utente_id == 7)

    Come le code vere, dentro una transazione registra il job solo dopo il commit.
    """

    same_process = True

    def __init__(self, default_queue: str = "default") -> None:
        super().__init__(default_queue)
        self.pushed: list[Pushed] = []

    def _store(self, job: Job, payload: str, queue: str, delay: float) -> None:
        self.pushed.append(Pushed(job, queue, delay))

    def jobs[J: Job](self, job_class: type[J]) -> list[J]:
        """I job di quella classe messi in coda."""
        return [item.job for item in self.pushed if isinstance(item.job, job_class)]

    def assert_pushed[J: Job](
        self, job_class: type[J], where: Callable[[J], bool] | None = None, *, queue: str | None = None
    ) -> None:
        """Almeno un job di quella classe (che rispetta ``where``, sulla coda ``queue``) in coda."""
        matching = [
            item
            for item in self.pushed
            if isinstance(item.job, job_class)
            and (where is None or where(item.job))
            and (queue is None or item.queue == queue)
        ]
        if not matching:
            raise AssertionError(f"Nessun job {job_class.__qualname__} in coda{_described(where, queue)}.")

    def assert_pushed_times(self, job_class: type[Job], times: int) -> None:
        count = len(self.jobs(job_class))
        if count != times:
            raise AssertionError(f"{job_class.__qualname__} in coda {count} volte invece di {times}.")

    def assert_not_pushed(self, job_class: type[Job]) -> None:
        if self.jobs(job_class):
            raise AssertionError(f"{job_class.__qualname__} è stato messo in coda.")

    def assert_nothing_pushed(self) -> None:
        if self.pushed:
            names = ", ".join(type(item.job).__qualname__ for item in self.pushed)
            raise AssertionError(f"Nessun job doveva andare in coda; invece: {names}.")


def _described(where: object, queue: str | None) -> str:
    parts = []
    if where is not None:
        parts.append("con la condizione data")
    if queue is not None:
        parts.append(f"sulla coda '{queue}'")
    return (" " + " e ".join(parts)) if parts else ""


__all__ = [
    "DatabaseQueue",
    "FailedJob",
    "FakeQueue",
    "Pushed",
    "Queue",
    "Reserved",
    "SyncQueue",
]
