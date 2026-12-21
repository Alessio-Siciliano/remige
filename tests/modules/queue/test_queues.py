"""The queues: sync, database (with the worker), fake; the jobs inside transactions."""

from __future__ import annotations

import logging
import smtplib
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from remige import (
    Application,
    AsyncResourceError,
    Config,
    ConfigError,
    DatabaseProvider,
    QueueProvider,
    ServiceProvider,
    transactional,
)
from remige.modules.database import AsyncConnection, Connection, Database
from remige.modules.queue import FakeQueue, Job, Queue
from remige.modules.queue.queues import DatabaseQueue, FailedJob, Reserved, SyncQueue
from remige.modules.queue.worker import Worker, WorkerOptions
from remige.modules.security.keys import Keys

from ...helpers import TEST_APP_KEY, log_fields, log_lines
from .sample import (
    LOG,
    BadData,
    BrokenFailed,
    BrokenShouldRetry,
    Cancelled,
    CountUsers,
    EmailsARefusedAddress,
    Exits,
    Fails,
    FailsAsync,
    Greet,
    GreetAsync,
)


@pytest.fixture(autouse=True)
def _empty_log() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


def make_app(tmp_path: Path, driver: str = "database", **extra: str) -> Application:
    tmp_path.mkdir(parents=True, exist_ok=True)
    config = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "QUEUE_DRIVER": driver,
        "APP_KEY": TEST_APP_KEY,
        "MIGRATIONS_PATH": str(tmp_path / "migrations"),
        **extra,
    }
    app = Application(providers=[DatabaseProvider, QueueProvider], config=Config(config))
    with app.scope():
        db = app.resolve(Connection)
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)")
        db.execute("INSERT INTO users (name) VALUES ('Ada'), ('Alan')")
        db.commit()
    return app


@pytest.fixture
def app(tmp_path: Path) -> Application:
    app = make_app(tmp_path)
    assert app.console.run(["queue:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    return app


def database_queue(app: Application) -> DatabaseQueue:
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    return queue


class FakeClock:
    """A fake clock: the worker doesn't really wait."""

    def __init__(self) -> None:
        # the queued jobs have the real time, in whole seconds: create the clock after pushing
        # them, or a job pushed in the next second isn't available yet for the worker
        self.now = time.time()
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def worker(app: Application, clock: FakeClock) -> Worker:
    return Worker(app, database_queue(app), clock=clock, sleeper=clock.sleep)


# -- configuration ---------------------------------------------------------------------------


def test_driver_from_the_configuration(tmp_path: Path) -> None:
    assert isinstance(make_app(tmp_path / "a", "sync").resolve(Queue), SyncQueue)
    queue = database_queue(make_app(tmp_path / "b", QUEUE_NAME="high", QUEUE_RETRY_AFTER="30"))
    assert (queue.default_queue, queue.retry_after, queue.table) == ("high", 30, "jobs")
    with pytest.raises(ConfigError, match="Invalid QUEUE_DRIVER 'redis'"):
        Application(providers=[QueueProvider], config=Config({"QUEUE_DRIVER": "redis"}))
    with pytest.raises(ConfigError, match="DatabaseProvider"):
        Application(
            providers=[QueueProvider], config=Config({"APP_KEY": TEST_APP_KEY, "QUEUE_DRIVER": "database"})
        )


def test_invalid_jobs(tmp_path: Path) -> None:
    queue = FakeQueue()
    with pytest.raises(TypeError, match="isn't a job"):
        queue.push("not a job")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="negative"):
        queue.push(Greet("x"), delay=-1)


# -- sync ------------------------------------------------------------------------------------


def test_sync_runs_at_once_in_its_own_scope(tmp_path: Path) -> None:
    app = make_app(tmp_path, "sync")
    queue = app.resolve(Queue)
    queue.push(Greet("Ada"))
    with app.scope():
        app.resolve(Queue).push(CountUsers("users"))
    assert LOG == ["hello Ada", "users: 2"]
    with pytest.raises(AsyncResourceError, match="push_async"):
        queue.push(GreetAsync("Ada"))


async def test_sync_async(tmp_path: Path) -> None:
    app = make_app(tmp_path, "sync")
    await app.resolve(Queue).push_async(GreetAsync("Ada"))
    await app.resolve(Queue).push_async(Greet("Bob"))
    assert LOG == ["hello async Ada", "hello Bob"]


# -- inside a transaction --------------------------------------------------------------------


class Service:
    def __init__(self, db: Connection, queue: Queue) -> None:
        self.db = db
        self.queue = queue

    @transactional(Connection)
    def register(self, name: str, fail: bool = False) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (name,))
        self.queue.push(Greet(name))
        assert f"hello {name}" not in LOG  # inside the transaction the job waits
        if fail:
            raise ValueError("rollback")


class AsyncService:
    def __init__(self, db: AsyncConnection, queue: Queue) -> None:
        self.db = db
        self.queue = queue

    @transactional(AsyncConnection)
    async def register(self, name: str) -> None:
        await self.db.execute("INSERT INTO users (name) VALUES (?)", (name,))
        await self.queue.push_async(GreetAsync(name))
        assert f"hello async {name}" not in LOG


def test_in_a_transaction_the_job_starts_after_the_commit(tmp_path: Path) -> None:
    app = make_app(tmp_path, "sync")
    with app.scope():
        app.resolve(Service).register("Ada")
    assert LOG == ["hello Ada"]
    with app.scope(), pytest.raises(ValueError):
        app.resolve(Service).register("Bob", fail=True)
    assert LOG == ["hello Ada"]  # with the rollback the job never started


async def test_in_an_async_transaction(tmp_path: Path) -> None:
    app = make_app(tmp_path, "sync")
    async with app.scope_async():
        await app.resolve(AsyncService).register("Ada")
    assert LOG == ["hello async Ada"]


def test_fake_queue_in_a_transaction(tmp_path: Path) -> None:
    app = make_app(tmp_path, "sync")
    with app.override(Queue, FakeQueue()) as fake:
        with app.scope(), pytest.raises(ValueError):
            app.resolve(Service).register("Bob", fail=True)
        fake.assert_nothing_pushed()
        with app.scope():
            app.resolve(Service).register("Ada")
    fake.assert_pushed(Greet, lambda job: job.name == "Ada", queue="default")
    assert LOG == []


# -- fake ------------------------------------------------------------------------------------


def test_fake_queue_and_its_assertions() -> None:
    queue = FakeQueue()
    queue.assert_nothing_pushed()
    queue.push(Greet("Ada"), delay=60)
    queue.push(CountUsers("x"))
    assert [item.queue for item in queue.pushed] == ["default", "report"]
    assert queue.pushed[0].delay == 60
    assert queue.jobs(Greet) == [Greet("Ada")]
    queue.assert_pushed(Greet)
    queue.assert_pushed_times(Greet, 1)
    queue.assert_not_pushed(Fails)
    with pytest.raises(AssertionError, match="with the given condition and on the queue 'other'"):
        queue.assert_pushed(Greet, lambda job: job.name == "Bob", queue="other")
    with pytest.raises(AssertionError, match="No Fails job was queued."):
        queue.assert_pushed(Fails)
    with pytest.raises(AssertionError, match="queued 1 times instead of 2"):
        queue.assert_pushed_times(Greet, 2)
    with pytest.raises(AssertionError, match="Greet was queued"):
        queue.assert_not_pushed(Greet)
    with pytest.raises(AssertionError, match="Greet, CountUsers"):
        queue.assert_nothing_pushed()


# -- database and worker ---------------------------------------------------------------------


def test_the_worker_runs_the_jobs_in_order_and_by_queue(app: Application) -> None:
    queue = app.resolve(Queue)
    queue.push(Greet("Ada"))
    queue.push(CountUsers("users"))  # queue "report"
    queue.push(Greet("Bob"), queue="report")
    with app.scope():
        assert database_queue(app).size(app.resolve(Connection)) == 3
        assert database_queue(app).size(app.resolve(Connection), "report") == 2

    with log_lines("remige.queue") as lines:
        processed = worker(app, FakeClock()).run(
            WorkerOptions(queues=["report", "default"], stop_when_empty=True)
        )
    assert processed == 3
    assert LOG == ["users: 2", "hello Bob", "hello Ada"]  # the "report" queue first
    assert [line.split(" in 0 ms")[0] for line in lines] == [
        "DEBUG Job CountUsers: running",
        "INFO Job CountUsers: done",
        "DEBUG Job Greet: running",
        "INFO Job Greet: done",
        "DEBUG Job Greet: running",
        "INFO Job Greet: done",
    ]
    with app.scope():
        assert database_queue(app).size(app.resolve(Connection)) == 0


def test_read_and_then_queue_outside_a_transaction(app: Application) -> None:
    """#44: with SQLite the read kept the file locked and the job wasn't saved ("database
    is locked" after 5 seconds). It happens in a scheduled task, a job, a command."""
    with app.scope():
        assert app.resolve(Connection).table("users").count() == 2  # the scope's connection reads
        app.resolve(Queue).push(Greet("Ada"))  # and the queue writes with a connection of its own
    with app.scope():  # the job is saved: whoever starts afterwards sees it, like the worker
        assert database_queue(app).size(app.resolve(Connection)) == 1


def test_job_with_a_delay(app: Application) -> None:
    app.resolve(Queue).push(Greet("later"), delay=60)
    clock = FakeClock()
    w = worker(app, clock)
    assert w.run(WorkerOptions(stop_when_empty=True)) == 0  # not available yet
    clock.now += 61
    assert w.run(WorkerOptions(stop_when_empty=True)) == 1
    assert LOG == ["hello later"]


def test_async_job_in_the_worker(app: Application) -> None:
    app.resolve(Queue).push(GreetAsync("Ada"))
    assert worker(app, FakeClock()).run(WorkerOptions(stop_when_empty=True)) == 1
    assert LOG == ["hello async Ada"]


def test_attempts_backoff_and_failed_jobs(app: Application) -> None:
    app.resolve(Queue).push(Fails("broken"))
    clock = FakeClock()
    w = worker(app, clock)

    with log_lines("remige.queue") as lines:
        assert w.run(WorkerOptions(stop_when_empty=True)) == 1  # attempt 1: back on the queue in 5 s
        assert w.run(WorkerOptions(stop_when_empty=True)) == 0
        clock.now += 5
        assert w.run(WorkerOptions(stop_when_empty=True)) == 1  # attempt 2: in 30 s
        clock.now += 30
        assert w.run(WorkerOptions(stop_when_empty=True)) == 1  # attempt 3: failed
    problems = [line for line in lines if not line.startswith("DEBUG")]
    assert problems == [
        "WARNING Job Fails: failed (attempt 1 of 3, 0 ms), retrying in 5 s: broken",
        "WARNING Job Fails: failed (attempt 2 of 3, 0 ms), retrying in 30 s: broken",
        "ERROR Job Fails: failed for good (attempt 3 of 3, 0 ms): broken",
    ]
    assert LOG == ["failed: broken"]

    with app.scope():
        db = app.resolve(Connection)
        failed = database_queue(app).failed(db)
        assert database_queue(app).size(db) == 0
    assert len(failed) == 1
    assert failed[0].name == "Fails"
    assert failed[0].queue == "default"
    assert "RuntimeError: broken" in failed[0].exception


def test_no_address_in_failed_jobs_nor_in_the_log(
    app: Application, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # smtplib's exception has the address ({'ada@example.com': (550, ...)}): Remige's message
    # hides it, and the exception isn't chained, so neither failed_jobs nor the log print it
    smtp = mock.MagicMock()
    smtp.return_value.send_message.side_effect = smtplib.SMTPRecipientsRefused(
        {"ada@example.com": (550, b"5.1.1 <ada@example.com>: unknown user")}
    )
    monkeypatch.setattr(smtplib, "SMTP", smtp)
    app.resolve(Queue).push(EmailsARefusedAddress("ada@example.com"))
    with caplog.at_level(logging.DEBUG, logger="remige"):
        assert worker(app, FakeClock()).run(WorkerOptions(stop_when_empty=True)) == 1
    with app.scope():
        [failed] = database_queue(app).failed(app.resolve(Connection))
    assert "MailError: smtp (smtp.example.com:587): the recipient was refused" in failed.exception
    assert "<recipient>: unknown user" in failed.exception
    log = "\n".join(logging.Formatter().format(record) for record in caplog.records)  # with the tracebacks
    assert "the recipient was refused" in log
    for text in (failed.exception, log):
        assert "ada@example.com" not in text
        assert "SMTPRecipientsRefused" not in text


def test_every_line_of_the_worker_has_its_fields(app: Application) -> None:
    app.resolve(Queue).push(Greet("Ada"))
    app.resolve(Queue).push(Fails("broken"))
    clock = FakeClock()
    w = worker(app, clock)
    with log_fields("remige.queue") as fields:
        w.run(WorkerOptions(stop_when_empty=True))
        clock.now += 5
        w.run(WorkerOptions(stop_when_empty=True))
        clock.now += 30
        w.run(WorkerOptions(stop_when_empty=True))

    greet = {"remige.job.name": "Greet", "remige.job.id": 1, "remige.job.queue": "default"}
    fails = {"remige.job.name": "Fails", "remige.job.id": 2, "remige.job.queue": "default"}
    duration = {"remige.job.duration_ms": 0}
    assert fields == [
        {"event.name": "remige.job.started", **greet, "remige.job.attempt": 1},
        {"event.name": "remige.job.done", **greet, "remige.job.attempt": 1, **duration},
        {"event.name": "remige.job.started", **fails, "remige.job.attempt": 1},
        {
            "event.name": "remige.job.retry",
            **fails,
            "remige.job.attempt": 1,
            "remige.job.max_tries": 3,
            **duration,
            "remige.job.retry_in_s": 5,
        },
        {"event.name": "remige.job.started", **fails, "remige.job.attempt": 2},
        {
            "event.name": "remige.job.retry",
            **fails,
            "remige.job.attempt": 2,
            "remige.job.max_tries": 3,
            **duration,
            "remige.job.retry_in_s": 30,
        },
        {"event.name": "remige.job.started", **fails, "remige.job.attempt": 3},
        {
            "event.name": "remige.job.failed",
            **fails,
            "remige.job.attempt": 3,
            "remige.job.max_tries": 3,
            **duration,
        },
    ]


def test_should_retry_false_fails_at_once(app: Application) -> None:
    app.resolve(Queue).push(BadData("x"))
    with log_lines("remige.queue") as lines:
        assert worker(app, FakeClock()).run(WorkerOptions(stop_when_empty=True)) == 1
    # on the first of 3 attempts, without trying again
    assert lines[-1] == "ERROR Job BadData: failed for good (attempt 1 of 3, 0 ms): invalid value: x"
    assert LOG == ["failed at once: invalid value: x"]
    with app.scope():
        assert len(database_queue(app).failed(app.resolve(Connection))) == 1


def test_async_failed_and_failed_that_fails(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    app.resolve(Queue).push(FailsAsync())
    app.resolve(Queue).push(BrokenFailed())
    assert worker(app, FakeClock()).run(WorkerOptions(stop_when_empty=True)) == 2
    assert LOG == ["failed async: async broken"]
    assert "Job BrokenFailed: error in failed()" in caplog.text
    [record] = [r for r in caplog.records if r.getMessage() == "Job BrokenFailed: error in failed()"]
    assert record.__dict__["event.name"] == "remige.job.failed_hook_error"
    assert record.__dict__["remige.job.name"] == "BrokenFailed"


ADDRESS = (
    '{"__remige__":"dataclass","class":"tests.modules.queue.sample:Address",'
    '"fields":{"city":"Rome","zip_code":"00100"}}'
)


def test_an_unreadable_job_goes_among_the_failed_ones(app: Application) -> None:
    sign = database_queue(app)._signed.sign
    with app.scope():
        db = app.resolve(Connection)
        for payload in [sign('{"broken"'), sign(ADDRESS)]:
            db.table("jobs").insert(
                {"queue": "default", "payload": payload, "attempts": 0, "available_at": 0, "created_at": 0}
            )
        db.commit()
    with log_lines("remige.queue") as lines, log_fields("remige.queue") as fields:
        assert worker(app, FakeClock()).run(WorkerOptions(stop_when_empty=True)) == 2
    assert fields == [
        {"event.name": "remige.job.unreadable", "remige.job.id": 1, "remige.job.queue": "default"},
        {"event.name": "remige.job.unreadable", "remige.job.id": 2, "remige.job.queue": "default"},
    ]
    assert [line.split(": ")[:2] for line in lines] == [
        ["ERROR Job #1", "unreadable"],
        ["ERROR Job #2", "unreadable"],
    ]
    with app.scope():
        failed = database_queue(app).failed(app.resolve(Connection))
    assert [job.name for job in failed] == ["?", "Address"]
    assert "isn't valid JSON" in failed[0].exception
    assert "isn't a Job" in failed[1].exception


def test_only_signed_jobs_are_read(app: Application) -> None:
    """A job written into the table by someone else (or changed) is never read: nothing is imported."""
    queue = database_queue(app)
    other_key = DatabaseQueue(app.resolve(Database), Keys("another-key-another-key-another-key-12"))
    nowhere = '{"__remige__":"dataclass","class":"tests.modules.queue.no_such_module:X","fields":{}}'
    payloads = {
        "unsigned": nowhere,  # it would be imported: the error would be "No module named ..."
        "changed": queue._signed.sign(ADDRESS).replace("Rome", "Milan"),
        "another key": other_key._signed.sign(ADDRESS),
        "made up": "v1.AAAA." + ADDRESS,
        "not ascii": "v1.\u00e9." + ADDRESS,
    }
    with app.scope():
        db = app.resolve(Connection)
        for payload in payloads.values():
            db.table("jobs").insert(
                {"queue": "default", "payload": payload, "attempts": 0, "available_at": 0, "created_at": 0}
            )
        db.commit()
    assert worker(app, FakeClock()).run(WorkerOptions(stop_when_empty=True)) == len(payloads)
    with app.scope():
        failed = queue.failed(app.resolve(Connection))
    reasons = [job.exception.splitlines()[-1] for job in failed]
    assert "the job isn't signed" in reasons[0] and "empty the queue before upgrading" in reasons[0]
    assert all("the job's signature doesn't match" in reason for reason in reasons[1:])
    assert all("upgrading" not in reason for reason in reasons[1:])  # the hint only where it helps
    assert "tests.modules.queue.no_such_module" not in sys.modules


def test_the_previous_keys_still_open_the_jobs(app: Application, tmp_path: Path) -> None:
    """After `remige key:generate --rotate` the jobs already queued keep running."""
    with app.scope():
        app.resolve(Queue).push(Greet("Ada"))
    settings = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "QUEUE_DRIVER": "database",
        "APP_KEY": "the-new-key-the-new-key-the-new-key-123",
        "APP_PREVIOUS_KEYS": TEST_APP_KEY,
    }
    rotated = Application(providers=[DatabaseProvider, QueueProvider], config=Config(settings))
    assert worker(rotated, FakeClock()).run(WorkerOptions(stop_when_empty=True)) == 1
    assert LOG == ["hello Ada"]


def test_a_job_taken_by_a_crashed_worker_becomes_available_again(app: Application) -> None:
    now = int(time.time())
    app.resolve(Queue).push(Greet("Ada"))
    with app.scope():
        db = app.resolve(Connection)
        taken = database_queue(app).reserve(db, ["default"], now)
        assert taken is not None and taken.attempts == 1
        assert database_queue(app).reserve(db, ["default"], now + 10) is None  # still "in progress"
        again = database_queue(app).reserve(db, ["default"], now + 90)  # retry_after has passed
        assert again is not None and again.attempts == 2


def test_a_job_that_ends_the_process_only_fails(app: Application) -> None:
    for job in (Exits(), Cancelled(), Greet("Ada")):
        app.resolve(Queue).push(job)
    clock = FakeClock()
    with log_lines("remige.queue") as lines:
        # Exits twice (no backoff: at once), Cancelled, Greet: the worker is still running
        assert worker(app, clock).run(WorkerOptions(stop_when_empty=True)) == 4
    problems = [line for line in lines if line.startswith(("WARNING", "ERROR"))]
    assert problems == [
        "WARNING Job Exits: failed (attempt 1 of 2, 0 ms), retrying in 0 s: SystemExit: 3",
        "ERROR Job Exits: failed for good (attempt 2 of 2, 0 ms): SystemExit: 3",
        "ERROR Job Cancelled: failed for good (attempt 1 of 1, 0 ms): CancelledError",
    ]
    assert LOG == ["failed: SystemExit", "hello Ada"]


def test_poison_payloads_fail_and_the_worker_goes_on(app: Application) -> None:
    sign = database_queue(app)._signed.sign
    # a valid Job whose field is nested deeper than Python can rebuild (JSON in C may read it:
    # since 3.14 its limit depends on the stack, but rebuilding the fields is Python, limit 1000)
    nested = (
        '{"__remige__":"dataclass","class":"tests.modules.queue.sample:Greet","fields":{"name":'
        + "[" * 100_000
        + "]" * 100_000
        + "}}"
    )
    exits = '{"__remige__":"dataclass","class":"tests.modules.queue.exits_on_import:Anything","fields":{}}'
    with app.scope():
        db = app.resolve(Connection)
        for payload in (sign(nested), sign(exits)):
            db.table("jobs").insert(
                {"queue": "default", "payload": payload, "attempts": 0, "available_at": 0, "created_at": 0}
            )
        db.commit()
    app.resolve(Queue).push(Greet("Ada"))
    assert worker(app, FakeClock()).run(WorkerOptions(stop_when_empty=True)) == 3
    assert LOG == ["hello Ada"]
    with app.scope():
        failed = database_queue(app).failed(app.resolve(Connection))
    assert "RecursionError" in failed[0].exception
    assert "SystemExit: exits_on_import: imported" in failed[1].exception


def test_an_attempt_that_never_finished_is_not_repeated(app: Application) -> None:
    app.resolve(Queue).push(Fails("broken"))  # 3 tries
    clock = FakeClock()
    with app.scope():
        db = app.resolve(Connection)
        for _ in range(3):  # three workers took it and died in the middle (killed, out of memory)
            assert database_queue(app).reserve(db, ["default"], int(clock.now)) is not None
            clock.now += 90  # QUEUE_RETRY_AFTER
    with log_lines("remige.queue") as lines, log_fields("remige.queue") as fields:
        assert worker(app, clock).run(WorkerOptions(stop_when_empty=True)) == 1
    assert lines == [
        "ERROR Job Fails: failed for good: attempt 3 of 3 never finished: the worker stopped in the "
        "middle (it was killed or ran out of memory) or the job took longer than QUEUE_RETRY_AFTER. "
        "It isn't tried again."
    ]
    assert fields[0]["event.name"] == "remige.job.failed"
    assert fields[0]["remige.job.attempt"] == 4
    assert LOG == [f"failed: {lines[0].split('good: ')[1]}"]  # failed() is told, handle() doesn't run
    with app.scope():
        db = app.resolve(Connection)
        assert database_queue(app).size(db) == 0
        assert "never finished" in database_queue(app).failed(db)[0].exception


def test_a_reservation_taken_over_is_left_alone(app: Application) -> None:
    """A job longer than retry_after is taken again by worker B: worker A can't touch B's row."""
    queue = database_queue(app)
    queue.push(Greet("Ada"))
    now = int(time.time())
    with app.scope():
        db = app.resolve(Connection)
        a = queue.reserve(db, ["default"], now)
        assert a is not None and a.attempts == 1
        assert queue.reserve(db, ["default"], now + 10) is None  # still A's
        b = queue.reserve(db, ["default"], now + queue.retry_after)
        assert b is not None and (b.id, b.attempts) == (a.id, 2)
        # A finishes late: nothing it does reaches B's row
        assert queue.delete(db, a) is False
        assert queue.release(db, a, 0, now + 100) is False
        assert queue.fail(db, a, "late", now + 100) is False
        assert queue.size(db) == 1
        assert queue.failed(db) == []
        assert queue.reserve(db, ["default"], now + 100) is None  # B's reservation is intact
        assert queue.delete(db, b) is True
        assert queue.size(db) == 0


def taken_over(app: Application, clock: FakeClock, method: str) -> mock._patch[Any]:
    """Before worker A calls ``method``, worker B takes the job: A ran longer than retry_after."""
    queue = database_queue(app)
    real = getattr(queue, method)

    def late(db: Connection, job: Reserved, *args: Any) -> Any:
        clock.now += queue.retry_after
        assert queue.reserve(db, ["default"], int(clock.now)) is not None  # worker B
        return real(db, job, *args)

    return mock.patch.object(queue, method, late)


TAKEN_OVER = (
    "WARNING Job {}: it took longer than QUEUE_RETRY_AFTER (90 s) and another worker took it "
    "again: this worker leaves the job to that one, so it may run twice. Set QUEUE_RETRY_AFTER "
    "longer than the slowest job."
)


@pytest.mark.parametrize(
    ("job", "method", "before"),
    [
        (Greet("Ada"), "delete", []),
        (Fails("broken"), "release", ["WARNING Job Fails: failed (attempt 1 of 3, 0 ms), retrying in 5 s"]),
        (BadData("x"), "fail", ["ERROR Job BadData: failed for good (attempt 1 of 3, 0 ms)"]),
    ],
)
def test_a_job_taken_over_by_another_worker(
    app: Application, job: Job, method: str, before: list[str]
) -> None:
    app.resolve(Queue).push(job)
    clock = FakeClock()
    with (
        taken_over(app, clock, method),
        log_lines("remige.queue") as lines,
        log_fields("remige.queue") as fields,
    ):
        worker(app, clock).run(WorkerOptions(max_jobs=1))
    problems = [line for line in lines if line.startswith(("WARNING", "ERROR"))]
    assert len(problems) == len(before) + 1
    assert all(line.startswith(start) for line, start in zip(problems, before, strict=False))
    assert problems[-1] == TAKEN_OVER.format(type(job).__name__)
    assert fields[-1]["event.name"] == "remige.job.taken_over"
    assert fields[-1]["remige.job.attempt"] == 1
    assert LOG in ([], ["hello Ada"])  # failed() isn't called: the other worker's attempt may succeed
    with app.scope():
        db = app.resolve(Connection)
        assert database_queue(app).size(db) == 1  # the row is worker B's, untouched
        assert database_queue(app).failed(db) == []
        assert database_queue(app).reserve(db, ["default"], int(clock.now)) is None


def test_an_unreadable_or_lost_job_taken_over(app: Application) -> None:
    clock = FakeClock()
    with app.scope():
        db = app.resolve(Connection)
        db.table("jobs").insert(
            {"queue": "default", "payload": "not signed", "attempts": 0, "available_at": 0, "created_at": 0}
        )
        db.commit()
    with taken_over(app, clock, "fail"), log_lines("remige.queue") as lines:
        worker(app, clock).run(WorkerOptions(max_jobs=1))
    assert lines[-1] == TAKEN_OVER.format("#1")

    app.resolve(Queue).push(Fails("broken"))  # 3 tries, all of them never finished
    with app.scope():
        db = app.resolve(Connection)
        db.table("jobs").where("id", 1).delete()
        for _ in range(3):
            clock.now += 90
            assert database_queue(app).reserve(db, ["default"], int(clock.now)) is not None
    clock.now += 90
    with taken_over(app, clock, "fail"), log_lines("remige.queue") as lines:
        worker(app, clock).run(WorkerOptions(max_jobs=1))
    assert lines[-1] == TAKEN_OVER.format("Fails")
    assert LOG == []  # failed() isn't called


def test_an_error_in_should_retry_means_no_more_attempts(
    app: Application, caplog: pytest.LogCaptureFixture
) -> None:
    app.resolve(Queue).push(BrokenShouldRetry())
    assert worker(app, FakeClock()).run(WorkerOptions(stop_when_empty=True)) == 1
    assert "Job BrokenShouldRetry: error in should_retry(): no more attempts" in caplog.text
    assert "ERROR" in caplog.text and "failed for good (attempt 1 of 3" in caplog.text
    with app.scope():
        assert len(database_queue(app).failed(app.resolve(Connection))) == 1


def interrupt(*args: object) -> None:
    raise KeyboardInterrupt


@pytest.mark.parametrize(
    ("job", "method", "failed"),
    [
        (Fails("x"), "_description", 0),  # while reading the job
        (Fails("x"), "handle", 0),  # while running it
        (BadData("x"), "should_retry", 0),  # while deciding to retry
        (BadData("x"), "failed", 1),  # in failed(): the job is already among the failed ones
    ],
)
def test_ctrl_c_stops_the_worker(
    app: Application, monkeypatch: pytest.MonkeyPatch, job: Fails | BadData, method: str, failed: int
) -> None:
    monkeypatch.setattr(type(job), method, interrupt)
    app.resolve(Queue).push(job)
    with pytest.raises(KeyboardInterrupt):
        worker(app, FakeClock()).run(WorkerOptions(stop_when_empty=True))
    with app.scope():
        db = app.resolve(Connection)
        assert len(database_queue(app).failed(db)) == failed
        # otherwise still on the queue, taken: QUEUE_RETRY_AFTER brings it back
        assert database_queue(app).size(db) == 1 - failed


def test_worker_options(app: Application) -> None:
    queue = app.resolve(Queue)
    for name in ("a", "b", "c"):
        queue.push(Greet(name))
    clock = FakeClock()
    assert worker(app, clock).run(WorkerOptions(max_jobs=2)) == 2

    w = worker(app, clock)
    w.stop()
    assert w.run(WorkerOptions()) == 0  # stopped before starting

    assert worker(app, clock).run(WorkerOptions(max_time=0.5, sleep=1)) == 1  # then the time runs out
    assert LOG == ["hello a", "hello b", "hello c"]
    assert clock.sleeps == [1]


def test_retry_forget_flush(app: Application) -> None:
    queue = app.resolve(Queue)
    for _ in range(3):
        queue.push(BrokenFailed())
    worker(app, FakeClock()).run(WorkerOptions(stop_when_empty=True))
    with app.scope():
        db = app.resolve(Connection)
        dbq = database_queue(app)
        ids = [job.id for job in dbq.failed(db)]
        assert dbq.retry(db, [ids[0]]) == 1
        assert dbq.size(db) == 1
        assert dbq.forget(db, ids[1]) is True
        assert dbq.forget(db, 999) is False
        assert dbq.flush(db) == 1
        assert dbq.failed(db) == []
        assert dbq.retry(db) == 0


def test_name_of_a_failed_job() -> None:
    assert FailedJob(1, "q", "not json", "", 0).name == "?"
    assert FailedJob(1, "q", "[1, 2]", "", 0).name == "?"
    assert FailedJob(1, "q", '{"class": "a.b:Job"}', "", 0).name == "Job"


def test_the_queue_is_asked_for_in_a_provider(tmp_path: Path) -> None:
    class AppProvider(ServiceProvider):
        def boot(self) -> None:
            self.app.resolve(Queue).push(Greet("the provider"))

    Application(providers=[QueueProvider, AppProvider], config=Config({"QUEUE_DRIVER": "sync"}))
    assert LOG == ["hello the provider"]


async def test_push_async_on_the_queues_that_save(app: Application) -> None:
    await app.resolve(Queue).push_async(Greet("Ada"))
    fake = FakeQueue()
    await fake.push_async(Greet("Bob"))
    assert fake.jobs(Greet) == [Greet("Bob")]
    with app.scope():
        assert database_queue(app).size(app.resolve(Connection)) == 1


def test_a_queue_command_must_implement_run(app: Application) -> None:
    import argparse

    from remige.modules.queue.commands import _DatabaseQueueCommand

    with pytest.raises(NotImplementedError, match="run"):
        _DatabaseQueueCommand(app.resolve(Queue)).run(database_queue(app), argparse.Namespace())
