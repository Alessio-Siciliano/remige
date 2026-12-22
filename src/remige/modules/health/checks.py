"""The checks of Remige's modules, registered by themselves when the module is there.

==============  =========  ===================================================================
Check           Critical   What it looks at
==============  =========  ===================================================================
``database``    yes        ``SELECT 1``; warns if there are migrations to run
``storage``     yes        writes and deletes a file
``cache``       no         stores, reads back and deletes a key
``queue``       no, warns  the oldest waiting job, jobs stuck halfway, failed jobs
``scheduler``   no, warns  every task started when it should, and last time it went well
``mail``        no         the SMTP server answers (only with ``HEALTH_MAIL=true``)
==============  =========  ===================================================================

Queue and scheduler never fail, they warn: a late job is not a reason to take an API out of
traffic.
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
    from ..schedule import Schedule
    from ..schedule.state import ScheduleStore
    from ..storage import Storage


class DatabaseCheck:
    """The database answers (``SELECT 1``); warns if there are migrations to run."""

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
            except Exception as exc:  # noqa: BLE001 - the database answers: the migrations are a warning
                return Result.warn(f"answers, but can't read the migrations ({exc})")
        finally:
            db.close()
        if pending:
            count = len(pending)
            return Result.warn(
                f"answers, but {count} {'migration' if count == 1 else 'migrations'} to run: remige migrate"
            )
        return Result.ok(f"answers ({self.database.scheme})")


class StorageCheck:
    """The storage writes and deletes a file."""

    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def check(self) -> Result:
        path = f".remige-health/{uuid.uuid4().hex}"
        self.storage.put(path, "ok")
        file = self.storage.path(path)
        try:
            if file.read_bytes() != b"ok":
                return Result.fail("reads back a different file from the one written")
        finally:
            file.unlink(missing_ok=True)
        return Result.ok("writes and deletes")


class CacheCheck:
    """The cache stores, reads back and deletes a key."""

    def __init__(self, cache: Cache) -> None:
        self.cache = cache

    def check(self) -> Result:
        key = f"remige:health:{uuid.uuid4().hex}"
        self.cache.set(key, "ok", ttl=60)
        try:
            if self.cache.get(key) != "ok":
                return Result.fail("doesn't return the value just stored")
        finally:
            self.cache.delete(key)
        return Result.ok("stores and reads back")


class QueueCheck:
    """The queue in the database: who's been waiting too long, who's stuck halfway, who failed.

    Only warnings: if the queue is behind, the API works all the same.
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
        except Exception as exc:  # noqa: BLE001 - the queue warns, it doesn't fail
            return Result.warn(f"can't read the queue ({exc}). The tables: remige queue:table")
        finally:
            db.close()
        problems = []
        if oldest is not None and now - oldest > self.max_wait:
            age, limit = _duration(now - oldest), _duration(self.max_wait)
            problems.append(
                f"the oldest job has been waiting for {age} (limit {limit}): are the workers running?"
            )
        if stuck:
            problems.append(
                f"{stuck} {'job' if stuck == 1 else 'jobs'} taken by a worker and not finished for more "
                f"than {queue.retry_after} s: did a worker stop halfway?"
            )
        if failed:
            problems.append(f"{failed} {'job' if failed == 1 else 'jobs'} failed: remige queue:failed")
        if problems:
            return Result.warn("; ".join(problems))
        return Result.ok(f"{waiting} waiting, none failed")


class SchedulerCheck:
    """Every task started when it should, and last time it went well.

    Looks at the tasks table: for each one, the last time it was due (plus ``max_delay``
    seconds of tolerance) and whether the scheduler came by. Only warnings.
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
        from ..schedule.state import FAILED, ScheduleTableError

        now = self.clock()
        try:
            states = self.store.states()
        except ScheduleTableError as exc:
            return Result.warn(str(exc))
        problems = []
        tasks = [task for task in self.schedule._tasks if task._runs_in(self.schedule._environment)]
        before = now - timedelta(seconds=self.max_delay)
        for task in tasks:
            try:
                expected = task._last_scheduled(before, self.schedule._timezone)
            except ValueError:  # never fires
                continue
            state = states.get(task._key)
            expected_at = int(expected.timestamp())
            if state is None or state.created_at > expected_at:
                continue  # new: it appeared after the last time it was due
            if state.last_due_at is None or state.last_due_at < expected_at:
                problems.append(
                    f"'{task.title}' was due at {expected:%Y-%m-%d %H:%M} and the scheduler didn't come by: "
                    "is schedule:run or schedule:work running?"
                )
            elif state.last_status == FAILED:
                problems.append(f"'{task.title}' failed last time: {state.last_error}")
        if problems:
            return Result.warn("; ".join(problems))
        return Result.ok(f"{len(tasks)} {'task' if len(tasks) == 1 else 'tasks'} on time")


class MailCheck:
    """The SMTP servers answer (it connects and sends ``NOOP``, without logging in or sending anything).

    With ``MAIL_DRIVER=failover`` it looks at all the SMTP servers: if at least one answers, sending
    still works, so it's a warning (``warn``), not an error.
    """

    def __init__(self, servers: SmtpTransport | Sequence[SmtpTransport]) -> None:
        self.servers = [servers] if not isinstance(servers, Sequence) else list(servers)

    def check(self) -> Result:
        answers: list[str] = []
        down: list[str] = []
        for server in self.servers:
            try:
                code, reply = server.ping()
            except Exception as exc:  # noqa: BLE001 - with more servers, one down doesn't stop the others
                if len(self.servers) == 1:
                    raise
                down.append(f"{server.server} doesn't answer ({exc})")
                continue
            if code == 250:
                answers.append(f"{server.server} answers")
            else:
                down.append(f"{server.server} answers {code} {reply}")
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
