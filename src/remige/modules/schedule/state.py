"""The state of the tasks in the database: one row per task, in the ``scheduled_tasks`` table.

Each row says when the task appeared, the last time it was due, the last time it started and
how it went. It also holds the lock of ``without_overlapping``: who is running it and until
when. The database is the same for all the servers, so the state and the locks hold
everywhere.

The table is created with ``remige schedule:table`` and then ``remige migrate``. Without the
database the scheduler works all the same, but it remembers nothing and ``without_overlapping``
is not available.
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

#: the states of a run, in the ``last_status`` column.
RUNNING, DONE, FAILED = "running", "done", "failed"


class ScheduleTableError(RuntimeError):
    """The tasks table doesn't answer: it wasn't created, or it's the one of an old version."""


@dataclass(frozen=True)
class TaskState:
    """A row of the table: the state of a task. The times are Unix seconds."""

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
        """``True`` if the lock is held right now."""
        return self.locked_until is not None and self.locked_until > now


class ScheduleStore:
    """The state of the tasks and the locks, in the ``SCHEDULE_TABLE`` table (``scheduled_tasks``)."""

    def __init__(self, database: Database, table: str = "scheduled_tasks") -> None:
        self.database = database
        self.table = table
        #: who runs the tasks of this process: machine, process and a random suffix. Each lock
        #: adds a code of its own: two runs of the same process never release each other's lock.
        self.owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

    # -- at every loop ------------------------------------------------------------------------

    def mark(self, tasks: Iterable[Task], due: Iterable[Task], now: int) -> None:
        """Records the new tasks (``tasks``) and marks the ones that were due this minute (``due``)."""
        with self._connection() as db:
            for task in tasks:
                self._insert(db, task._key, task.title, task._expression, now)
            for task in due:
                db.execute(
                    self._sql(
                        f"UPDATE {self._table} SET last_due_at = ?, title = ?, expression = ? "
                        "WHERE task_key = ?"
                    ),
                    (now, task.title, task._expression, task._key),
                )

    def acquire(
        self,
        key: str,
        seconds: int,
        now: int,
        title: str = "",
        expression: str = "",
        minute: int | None = None,
    ) -> str | None:
        """Takes the lock of the task ``key`` for ``seconds`` seconds, for the run of ``minute``.

        Returns the code of this lock, for :meth:`release`; ``None`` if someone else holds it.
        The lock is free when it expired **by the start of ``minute``** (default: ``now``): a
        run that finished keeps it until the end of its minute (:meth:`release`), so a server
        that reaches the same minute late, even after it ended, doesn't run the task again. An
        expired lock (of a process that stopped without releasing it) is taken back. It's a
        single ``UPDATE`` with the condition: two servers trying together never both get it.
        """
        code = f"{self.owner}:{uuid.uuid4().hex[:8]}"
        with self._connection() as db:
            self._insert(db, key, title, expression, now)
            changed = db.execute(
                self._sql(
                    f"UPDATE {self._table} SET locked_by = ?, locked_until = ? "
                    "WHERE task_key = ? AND (locked_until IS NULL OR locked_until <= ?)"
                ),
                (code, now + seconds, key, now if minute is None else minute),
            ).rowcount
        return code if changed else None

    def renew(self, key: str, code: str, seconds: int, now: int) -> bool:
        """Moves the expiry of the lock ``code`` to ``seconds`` from ``now``: the run is alive.

        ``False`` if the lock isn't that one any more (it expired and someone else took it).
        """
        with self._connection() as db:
            changed = db.execute(
                self._sql(f"UPDATE {self._table} SET locked_until = ? WHERE task_key = ? AND locked_by = ?"),
                (now + seconds, key, code),
            ).rowcount
        return bool(changed)

    def started(self, key: str, now: int) -> None:
        """The task started."""
        with self._connection() as db:
            db.execute(
                self._sql(f"UPDATE {self._table} SET last_run_at = ?, last_status = ? WHERE task_key = ?"),
                (now, RUNNING, key),
            )

    def finished(self, key: str, status: str, duration_ms: int, error: str | None = None) -> None:
        """The task finished: ``done`` or ``failed``, in ``duration_ms`` milliseconds."""
        with self._connection() as db:
            db.execute(
                self._sql(
                    f"UPDATE {self._table} SET last_status = ?, last_duration_ms = ?, last_error = ? "
                    "WHERE task_key = ?"
                ),
                (status, duration_ms, error, key),
            )

    def release(self, key: str, code: str, end_of_minute: int, now: int) -> None:
        """Releases the lock ``code`` (from :meth:`acquire`), if it's still that one.

        It expires at ``end_of_minute``, the end of the minute of the run: until then it stays
        held, and after that only a later minute takes it again. If the lock expired meanwhile
        and was taken by another run, it isn't touched.
        """
        holder = code if end_of_minute > now else None  # who holds it until the end of the minute
        with self._connection() as db:
            db.execute(
                self._sql(
                    f"UPDATE {self._table} SET locked_by = ?, locked_until = ? "
                    "WHERE task_key = ? AND locked_by = ?"
                ),
                (holder, end_of_minute, key, code),
            )

    # -- reading and pruning ------------------------------------------------------------------

    def states(self) -> dict[str, TaskState]:
        """All the rows: ``{key: state}``."""
        with self._connection() as db:
            rows = db.fetch_all(f"SELECT * FROM {self._table}")
        return {str(row["task_key"]): _state(row) for row in rows}

    def stale(self, keys: Iterable[str], now: int) -> list[TaskState]:
        """The rows of tasks that no longer exist (not in ``keys``) and without a held lock."""
        current = set(keys)
        return sorted(
            (state for key, state in self.states().items() if key not in current and not state.locked(now)),
            key=lambda state: state.title,
        )

    def prune(self, keys: Iterable[str], now: int) -> list[TaskState]:
        """Deletes the rows of :meth:`stale` and returns them."""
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

    # -- internals ----------------------------------------------------------------------------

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
    """One connection per operation: commit at the end, rollback and a clear error if it fails."""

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
                f"The tasks table '{self.store.table}' doesn't answer ({error}). Does it exist, and is it "
                "the one of this version? Create it with: remige schedule:table, then remige migrate."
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
