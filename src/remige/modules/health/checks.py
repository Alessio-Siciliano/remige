"""I controlli dei moduli di Remige, registrati da soli quando il modulo c'è.

==============  =========  ===================================================================
Controllo       Critico    Cosa guarda
==============  =========  ===================================================================
``database``    sì         ``SELECT 1``; avvisa se ci sono migrazioni da eseguire
``storage``     sì         scrive e cancella un file
``cache``       no         salva, rilegge e cancella una chiave
``queue``       no, avvisa il job più vecchio in attesa, job bloccati a metà, job falliti
``scheduler``   no, avvisa ogni attività è partita quando doveva, e l'ultima volta è andata
``mail``        no         il server SMTP risponde (solo con ``HEALTH_MAIL=true``)
==============  =========  ===================================================================

Coda e scheduler non falliscono mai, avvisano: un job in ritardo non è un motivo per togliere
un'API dal traffico.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from ...config import Config
from .health import Result

if TYPE_CHECKING:
    from ..cache import Cache
    from ..database import Database
    from ..mail import SmtpTransport
    from ..queue.queues import DatabaseQueue
    from ..schedule import Schedule, ScheduleStore
    from ..storage import Storage


class DatabaseCheck:
    """Il database risponde (``SELECT 1``); avvisa se ci sono migrazioni da eseguire."""

    def __init__(self, database: Database, config: Config) -> None:
        self.database = database
        self.config = config

    def check(self) -> Result:
        from ..database.migrations import Migrator

        db = self.database.connect()
        try:
            db.fetch_value("SELECT 1")
            try:
                pending = Migrator(db, self.config, self.database).pending()
            except Exception as exc:  # noqa: BLE001 - il database risponde: le migrazioni sono un avviso
                return Result.warn(f"risponde, ma non riesco a leggere le migrazioni ({exc})")
        finally:
            db.close()
        if pending:
            count = len(pending)
            return Result.warn(
                f"risponde, ma {count} {'migrazione' if count == 1 else 'migrazioni'} da eseguire: "
                "remige migrate"
            )
        return Result.ok(f"risponde ({self.database.scheme})")


class StorageCheck:
    """Lo storage scrive e cancella un file."""

    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def check(self) -> Result:
        path = f".remige-health/{uuid.uuid4().hex}"
        self.storage.put(path, "ok")
        try:
            if self.storage.get(path) != b"ok":
                return Result.fail("rilegge un file diverso da quello scritto")
        finally:
            self.storage.delete(path)
        return Result.ok("scrive e cancella")


class CacheCheck:
    """La cache salva, rilegge e cancella una chiave."""

    def __init__(self, cache: Cache) -> None:
        self.cache = cache

    def check(self) -> Result:
        key = f"remige:health:{uuid.uuid4().hex}"
        self.cache.set(key, "ok", ttl=60)
        try:
            if self.cache.get(key) != "ok":
                return Result.fail("non restituisce il valore appena salvato")
        finally:
            self.cache.delete(key)
        return Result.ok("salva e rilegge")


class QueueCheck:
    """La coda nel database: chi aspetta da troppo, chi è bloccato a metà, chi è fallito.

    Solo avvisi: se la coda è indietro, l'API funziona lo stesso.
    """

    def __init__(self, queue: DatabaseQueue, max_wait: int, clock: Callable[[], float] = time.time) -> None:
        self.queue = queue
        self.max_wait = max_wait
        self.clock = clock

    def check(self) -> Result:
        from ..database.connection import quote

        queue = self.queue
        now = int(self.clock())
        table = quote(queue.table)
        db = queue.database.connect()
        try:
            waiting, oldest = _row(
                db.fetch_one(
                    queue._sql(
                        f"SELECT COUNT(*) AS waiting, MIN(available_at) AS oldest FROM {table} "
                        "WHERE reserved_at IS NULL AND available_at <= ?"
                    ),
                    (now,),
                )
            )
            stuck = db.fetch_value(
                queue._sql(
                    f"SELECT COUNT(*) FROM {table} WHERE reserved_at IS NOT NULL AND reserved_at <= ?"
                ),
                (now - queue.retry_after,),
            )
            failed = db.table(queue.failed_table).count()
        except Exception as exc:  # noqa: BLE001 - la coda avvisa, non fa fallire
            return Result.warn(f"non riesco a leggere la coda ({exc}). Le tabelle: remige queue:table")
        finally:
            db.close()
        problems = []
        if oldest is not None and now - oldest > self.max_wait:
            age, limit = _duration(now - oldest), _duration(self.max_wait)
            problems.append(f"il job più vecchio aspetta da {age} (soglia {limit}): i worker girano?")
        if stuck:
            problems.append(
                f"{stuck} {'job preso' if stuck == 1 else 'job presi'} da un worker e non "
                f"{'finito' if stuck == 1 else 'finiti'} da più di {queue.retry_after} s: un worker "
                "si è fermato a metà?"
            )
        if failed:
            problems.append(f"{failed} job {'fallito' if failed == 1 else 'falliti'}: remige queue:failed")
        if problems:
            return Result.warn("; ".join(problems))
        return Result.ok(f"{waiting} in attesa, nessuno fallito")


class SchedulerCheck:
    """Ogni attività è partita quando doveva, e l'ultima volta è andata bene.

    Guarda la tabella delle attività: per ognuna, l'ultimo orario in cui toccava a lei (più
    ``max_delay`` secondi di tolleranza) e se lo scheduler è passato di lì. Solo avvisi.
    """

    def __init__(
        self,
        schedule: Schedule,
        store: ScheduleStore,
        max_delay: int,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.schedule = schedule
        self.store = store
        self.max_delay = max_delay
        self.clock = clock or (lambda: datetime.now().astimezone())

    def check(self) -> Result:
        from ..schedule import ScheduleTableError
        from ..schedule.state import FAILED

        now = self.clock()
        try:
            states = self.store.states()
        except ScheduleTableError as exc:
            return Result.warn(str(exc))
        problems = []
        tasks = [task for task in self.schedule.tasks if task.runs_in(self.schedule.environment)]
        before = now - timedelta(seconds=self.max_delay)
        for task in tasks:
            try:
                expected = task.last_scheduled(before, self.schedule.timezone)
            except ValueError:  # non scatta mai
                continue
            state = states.get(task.key)
            expected_at = int(expected.timestamp())
            if state is None or state.created_at > expected_at:
                continue  # nuova: è comparsa dopo l'ultima volta che toccava a lei
            if state.last_due_at is None or state.last_due_at < expected_at:
                problems.append(
                    f"'{task.title}' doveva partire alle {expected:%Y-%m-%d %H:%M} e lo scheduler non è "
                    "passato: schedule:run o schedule:work girano?"
                )
            elif state.last_status == FAILED:
                problems.append(f"'{task.title}' è fallita l'ultima volta: {state.last_error}")
        if problems:
            return Result.warn("; ".join(problems))
        return Result.ok(f"{len(tasks)} attività in orario")


class MailCheck:
    """I server SMTP rispondono (si collega e manda ``NOOP``, senza login e senza inviare niente).

    Con ``MAIL_DRIVER=failover`` guarda tutti i server SMTP: se ne risponde almeno uno l'invio
    funziona ancora, quindi è un avviso (``warn``), non un errore.
    """

    def __init__(self, servers: SmtpTransport | Sequence[SmtpTransport]) -> None:
        self.servers = [servers] if not isinstance(servers, Sequence) else list(servers)

    def check(self) -> Result:
        answers: list[str] = []
        down: list[str] = []
        for server in self.servers:
            try:
                code, reply = server.ping()
            except Exception as exc:  # noqa: BLE001 - con più server, uno giù non ferma gli altri
                if len(self.servers) == 1:
                    raise
                down.append(f"{server.server} non risponde ({exc})")
                continue
            if code == 250:
                answers.append(f"{server.server} risponde")
            else:
                down.append(f"{server.server} risponde {code} {reply}")
        if not down:
            return Result.ok(", ".join(answers))
        if not answers:
            return Result.fail("; ".join(down))
        return Result.warn("; ".join([*down, *answers]))


def _row(row: dict[str, object] | None) -> tuple[int, int | None]:
    assert row is not None
    oldest = row["oldest"]
    return int(str(row["waiting"])), None if oldest is None else int(str(oldest))


def _duration(seconds: int) -> str:
    if seconds < 120:
        return f"{seconds} s"
    if seconds < 7200:
        return f"{seconds // 60} min"
    return f"{seconds // 3600} h"
