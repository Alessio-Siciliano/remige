"""Lo stato delle attività nel database: una riga per attività, nella tabella ``scheduled_tasks``.

Ogni riga dice quando l'attività è comparsa, l'ultima volta che toccava a lei, l'ultima volta
che è partita e com'è andata. Contiene anche il lucchetto di ``without_overlapping``: chi la
sta eseguendo e fino a quando. Il database è lo stesso per tutti i server, quindi lo stato e i
lucchetti valgono ovunque.

La tabella si crea con ``remige schedule:table`` e poi ``remige migrate``. Senza database lo
scheduler funziona lo stesso, ma non ricorda niente e ``without_overlapping`` non è disponibile.
"""

from __future__ import annotations

import os
import socket
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..database.connection import quote

if TYPE_CHECKING:
    from ..database import Connection, Database
    from .schedule import Task

#: gli stati di un'esecuzione, nella colonna ``last_status``.
RUNNING, DONE, FAILED = "in corso", "fatta", "fallita"


class ScheduleTableError(RuntimeError):
    """La tabella delle attività non risponde: non è stata creata, o è quella di una versione vecchia."""


@dataclass(frozen=True)
class TaskState:
    """Una riga della tabella: lo stato di un'attività. I tempi sono secondi Unix."""

    key: str
    title: str
    expression: str
    created_at: int
    last_due_at: int | None
    last_run_at: int | None
    last_status: str | None
    last_duration_ms: int | None
    last_error: str | None
    locked_by: str | None
    locked_until: int | None

    def locked(self, now: int) -> bool:
        """``True`` se il lucchetto è chiuso in questo momento."""
        return self.locked_until is not None and self.locked_until > now


class ScheduleStore:
    """Lo stato delle attività e i lucchetti, nella tabella ``SCHEDULE_TABLE`` (``scheduled_tasks``)."""

    def __init__(self, database: Database, table: str = "scheduled_tasks") -> None:
        self.database = database
        self.table = table
        #: chi esegue le attività di questo processo: macchina, processo e un suffisso a caso.
        self.owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

    # -- a ogni giro --------------------------------------------------------------------------

    def mark(self, tasks: Iterable[Task], due: Iterable[Task], now: int) -> None:
        """Registra le attività nuove (``tasks``) e segna quelle che toccavano in questo minuto (``due``)."""
        with self._connection() as db:
            for task in tasks:
                self._insert(db, task.key, task.title, task.expression, now)
            for task in due:
                db.execute(
                    self._sql(
                        f"UPDATE {self._table} SET last_due_at = ?, title = ?, expression = ? "
                        "WHERE task_key = ?"
                    ),
                    (now, task.title, task.expression, task.key),
                )

    def acquire(self, key: str, seconds: int, now: int, title: str = "", expression: str = "") -> bool:
        """Prende il lucchetto dell'attività ``key`` per ``seconds`` secondi.

        ``False`` se è già chiuso da qualcun altro. Un lucchetto scaduto (di un processo che si è
        fermato senza liberarlo) si riprende. È un solo ``UPDATE`` con la condizione: due server
        che ci provano insieme non lo prendono mai tutti e due.
        """
        with self._connection() as db:
            self._insert(db, key, title, expression, now)
            changed = db.execute(
                self._sql(
                    f"UPDATE {self._table} SET locked_by = ?, locked_until = ? "
                    "WHERE task_key = ? AND (locked_until IS NULL OR locked_until <= ?)"
                ),
                (self.owner, now + seconds, key, now),
            ).rowcount
        return bool(changed)

    def started(self, key: str, now: int) -> None:
        """L'attività è partita."""
        with self._connection() as db:
            db.execute(
                self._sql(f"UPDATE {self._table} SET last_run_at = ?, last_status = ? WHERE task_key = ?"),
                (now, RUNNING, key),
            )

    def finished(self, key: str, status: str, duration_ms: int, error: str | None = None) -> None:
        """L'attività è finita: ``fatta`` o ``fallita``, in ``duration_ms`` millisecondi."""
        with self._connection() as db:
            db.execute(
                self._sql(
                    f"UPDATE {self._table} SET last_status = ?, last_duration_ms = ?, last_error = ? "
                    "WHERE task_key = ?"
                ),
                (status, duration_ms, error, key),
            )

    def release(self, key: str, keep_until: int, now: int) -> None:
        """Libera il lucchetto, se è di questo processo.

        Con ``keep_until`` nel futuro non lo apre: lo tiene chiuso fino a quel momento (la fine
        del minuto, così un server che arriva dopo non rifà l'attività).
        """
        with self._connection() as db:
            if keep_until > now:
                sql = f"UPDATE {self._table} SET locked_until = ? WHERE task_key = ? AND locked_by = ?"
                db.execute(self._sql(sql), (keep_until, key, self.owner))
            else:
                sql = (
                    f"UPDATE {self._table} SET locked_by = NULL, locked_until = NULL "
                    "WHERE task_key = ? AND locked_by = ?"
                )
                db.execute(self._sql(sql), (key, self.owner))

    # -- letture e pulizia --------------------------------------------------------------------

    def states(self) -> dict[str, TaskState]:
        """Tutte le righe: ``{chiave: stato}``."""
        with self._connection() as db:
            rows = db.fetch_all(f"SELECT * FROM {self._table}")
        return {str(row["task_key"]): _state(row) for row in rows}

    def stale(self, keys: Iterable[str], now: int) -> list[TaskState]:
        """Le righe di attività che non esistono più (non in ``keys``) e senza un lucchetto chiuso."""
        current = set(keys)
        return sorted(
            (state for key, state in self.states().items() if key not in current and not state.locked(now)),
            key=lambda state: state.title,
        )

    def prune(self, keys: Iterable[str], now: int) -> list[TaskState]:
        """Cancella le righe di :meth:`stale` e le restituisce."""
        removed = self.stale(keys, now)
        if removed:
            with self._connection() as db:
                for state in removed:
                    db.execute(
                        self._sql(
                            f"DELETE FROM {self._table} WHERE task_key = ? "
                            "AND (locked_until IS NULL OR locked_until <= ?)"
                        ),
                        (state.key, now),
                    )
        return removed

    # -- interni ------------------------------------------------------------------------------

    @property
    def _table(self) -> str:
        return quote(self.table)

    def _insert(self, db: Connection, key: str, title: str, expression: str, now: int) -> None:
        db.execute(
            self._sql(
                f"INSERT INTO {self._table} (task_key, title, expression, created_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (task_key) DO NOTHING"
            ),
            (key, title, expression, now),
        )

    def _connection(self) -> _Connection:
        return _Connection(self)

    def _sql(self, sql: str) -> str:
        return sql.replace("?", self.database.placeholder)


class _Connection:
    """Una connessione per un'operazione: commit alla fine, rollback e un errore chiaro se fallisce."""

    def __init__(self, store: ScheduleStore) -> None:
        self.store = store
        self.db: Connection | None = None

    def __enter__(self) -> Connection:
        self.db = self.store.database.connect()
        return self.db

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None, trace: Any) -> None:
        assert self.db is not None
        try:
            if error is None:
                self.db.commit()
                return
            self.db.rollback()
        finally:
            self.db.close()
        if isinstance(error, Exception):
            raise ScheduleTableError(
                f"La tabella delle attività '{self.store.table}' non risponde ({error}). Esiste, ed è "
                "quella di questa versione? Si crea con: remige schedule:table, poi remige migrate."
            ) from error


def _state(row: dict[str, Any]) -> TaskState:
    def number(name: str) -> int | None:
        return None if row[name] is None else int(row[name])

    return TaskState(
        key=str(row["task_key"]),
        title=str(row["title"]),
        expression=str(row["expression"]),
        created_at=int(row["created_at"]),
        last_due_at=number("last_due_at"),
        last_run_at=number("last_run_at"),
        last_status=row["last_status"],
        last_duration_ms=number("last_duration_ms"),
        last_error=row["last_error"],
        locked_by=row["locked_by"],
        locked_until=number("locked_until"),
    )
