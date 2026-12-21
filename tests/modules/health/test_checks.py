"""The checks of Remige's modules: when they are there and what they say."""

from __future__ import annotations

import smtplib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from remige import (
    Application,
    CacheProvider,
    Config,
    DatabaseProvider,
    HealthProvider,
    MailProvider,
    QueueProvider,
    ScheduleProvider,
    ServiceProvider,
    StorageProvider,
)
from remige.modules.cache import MemoryCache
from remige.modules.database import Database
from remige.modules.health import Health
from remige.modules.health.checks import (
    CacheCheck,
    DatabaseCheck,
    MailCheck,
    QueueCheck,
    SchedulerCheck,
    StorageCheck,
)
from remige.modules.health.health import FAIL, OK, WARN
from remige.modules.mail import SmtpTransport
from remige.modules.queue import Queue
from remige.modules.queue.queues import DatabaseQueue
from remige.modules.schedule import Schedule
from remige.modules.schedule.runner import Scheduler
from remige.modules.schedule.state import FAILED, ScheduleStore
from remige.modules.storage import Storage

from ...helpers import TEST_APP_KEY
from ..queue.sample import Greet

MONDAY_8 = datetime(2026, 12, 14, 8, 0).astimezone()


def nothing() -> None:
    pass


class Tasks(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(nothing).daily_at("08:00").name("backup")
        schedule.call(nothing).hourly().name("hourly")
        schedule.call(nothing).cron("0 0 31 2 *").name("never")
        schedule.call(nothing).every_minute().environments("production").name("production only")


def make_app(tmp_path: Path, *providers: type[ServiceProvider], **settings: str) -> Application:
    config = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "MIGRATIONS_PATH": str(tmp_path / "migrations"),
        "STORAGE_ROOT": str(tmp_path / "storage"),
        "APP_KEY": TEST_APP_KEY,
        "QUEUE_DRIVER": "database",
        **settings,
    }
    return Application(providers=[*providers, HealthProvider], config=Config(config))


def everything(tmp_path: Path, **settings: str) -> Application:
    """An app with all the modules, the tables and the migrations run."""
    app = make_app(
        tmp_path,
        DatabaseProvider,
        StorageProvider,
        CacheProvider,
        QueueProvider,
        ScheduleProvider,
        MailProvider,
        Tasks,
        **settings,
    )
    app.resolve(Scheduler).clock = lambda: MONDAY_8
    for command in (["queue:table"], ["schedule:table"], ["migrate", "--force"]):
        assert app.console.run(command) == 0
    return app


def results(app: Application) -> dict[str, tuple[str, str]]:
    return {check.name: (check.status, check.detail) for check in app.resolve(Health).run().checks}


# -- which are there ------------------------------------------------------------------------------


def test_the_checks_of_the_modules_that_are_there(tmp_path: Path) -> None:
    app = everything(tmp_path)
    checks = app.resolve(Health).checks
    assert list(checks) == ["database", "storage", "cache", "queue", "scheduler"]
    assert [name for name, c in checks.items() if c.critical] == ["database", "storage"]


def test_without_modules_no_checks(tmp_path: Path) -> None:
    app = make_app(tmp_path, QueueProvider, ScheduleProvider, Tasks, QUEUE_DRIVER="sync")
    assert app.resolve(Health).checks == {}  # sync queue and scheduler without database: nothing to look at


def test_the_scheduler_without_tasks_is_not_checked(tmp_path: Path) -> None:
    app = make_app(tmp_path, DatabaseProvider, ScheduleProvider)
    assert list(app.resolve(Health).checks) == ["database"]


def test_mail_only_if_asked_and_with_smtp(tmp_path: Path) -> None:
    def checks(**settings: str) -> list[str]:
        return list(make_app(tmp_path, MailProvider, **settings).resolve(Health).checks)

    smtp = {"MAIL_DRIVER": "smtp", "MAIL_HOST": "smtp.example.com"}
    assert checks(**smtp) == []
    assert checks(HEALTH_MAIL="true") == []  # MAIL_DRIVER=log: no server to look at
    assert checks(HEALTH_MAIL="true", **smtp) == ["mail"]
    failover = {"MAIL_DRIVER": "failover", "MAIL_FAILOVER": "log,smtp", **smtp}
    assert checks(HEALTH_MAIL="true", **failover) == ["mail"]  # the SMTP servers of the failover
    assert checks(HEALTH_MAIL="true", MAIL_DRIVER="failover", MAIL_FAILOVER="log,file") == []


def test_all_in_order(tmp_path: Path) -> None:
    assert results(everything(tmp_path)) == {
        "database": (OK, "answers (sqlite)"),
        "storage": (OK, "writes and deletes"),
        "cache": (OK, "stores and reads back"),
        "queue": (OK, "0 waiting, none failed"),
        "scheduler": (OK, "3 tasks on time"),  # the tasks that just appeared are on time
    }


# -- database -------------------------------------------------------------------------------------


def test_database_with_migrations_to_run(tmp_path: Path) -> None:
    app = everything(tmp_path)
    assert app.console.run(["make:migration", "add_orders"]) == 0
    assert results(app)["database"] == (WARN, "answers, but 1 migration to run: remige migrate")
    assert app.console.run(["make:migration", "add_customers"]) == 0
    assert results(app)["database"][1].endswith("2 migrations to run: remige migrate")


def test_database_with_unreadable_migrations(tmp_path: Path) -> None:
    app = make_app(tmp_path, DatabaseProvider)
    (tmp_path / "migrations").mkdir()
    (tmp_path / "migrations" / "name with spaces.py").write_text("")
    status, detail = results(app)["database"]
    assert status == WARN and detail.startswith("answers, but can't read the migrations (")


def test_database_that_does_not_answer(tmp_path: Path) -> None:
    app = make_app(
        tmp_path, DatabaseProvider, DATABASE_URL=f"sqlite:///{tmp_path / 'missing' / 'db.sqlite3'}"
    )
    status, detail = results(app)["database"]
    assert status == FAIL and detail.startswith("OperationalError: ")


# -- storage and cache ----------------------------------------------------------------------------


class ScatterbrainedStorage(Storage):
    def put(self, path: str, content: bytes | str) -> None:
        super().put(path, "other")


class ForgetfulCache(MemoryCache):
    def get(self, key: str, default: Any = None) -> Any:
        return default


def test_storage_and_cache_that_get_it_wrong(tmp_path: Path) -> None:
    storage = ScatterbrainedStorage(tmp_path)
    assert StorageCheck(storage).check().status == FAIL
    assert storage.files() == []  # the test file is deleted anyway
    assert StorageCheck(Storage(tmp_path)).check().status == OK
    assert CacheCheck(ForgetfulCache()).check().detail == "doesn't return the value just stored"


# -- queue ----------------------------------------------------------------------------------------


def database_queue(app: Application) -> DatabaseQueue:
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    return queue


def queued(queue: DatabaseQueue, name: str) -> int:
    """Queues a job and returns when it became available (Unix seconds)."""
    queue.push(Greet(name))
    db = queue.database.connect()
    try:
        return int(db.fetch_value("SELECT MAX(available_at) FROM jobs"))
    finally:
        db.close()


def test_queue_late_stuck_and_with_failed_jobs(tmp_path: Path) -> None:
    app = everything(tmp_path)
    queue = database_queue(app)
    now = queued(queue, "Ada")
    queue.push(Greet("Alan"), delay=3600)  # not available yet: it's not late
    # read from the database: Alan may be queued one second after Ada
    db = queue.database.connect()
    alan = int(db.fetch_value("SELECT MAX(available_at) FROM jobs"))
    db.close()
    assert alan >= now + 3600
    assert QueueCheck(queue, 300, clock=lambda: now).check().detail == "1 waiting, none failed"
    assert QueueCheck(queue, 300, clock=lambda: now + 301).check().status == WARN

    db = queue.database.connect()
    taken = queue.reserve(db, ["default"], now=now)
    assert taken is not None
    queue.fail(db, taken, "down", now=now)  # Ada fails
    taken = queue.reserve(db, ["default"], now=alan)  # Alan, taken and never finished
    assert taken is not None
    db.close()
    result = QueueCheck(queue, 300, clock=lambda: alan + 91).check()
    assert result.status == WARN
    assert result.detail.split("; ") == [
        "1 job taken by a worker and not finished for more than 90 s: did a worker stop halfway?",
        "1 job failed: remige queue:failed",
    ]


def test_queue_more_stuck_and_failed_jobs(tmp_path: Path) -> None:
    app = everything(tmp_path)
    queue = database_queue(app)
    now = max(queued(queue, name) for name in ("Ada", "Alan", "Grace", "Linus"))
    db = queue.database.connect()
    for _ in range(2):
        taken = queue.reserve(db, ["default"], now=now)
        assert taken is not None
        queue.fail(db, taken, "down")
    for _ in range(2):
        queue.reserve(db, ["default"], now=now)
    db.close()
    detail = QueueCheck(queue, 300, clock=lambda: now + 100).check().detail
    assert detail.split("; ") == [
        "2 jobs taken by a worker and not finished for more than 90 s: did a worker stop halfway?",
        "2 jobs failed: remige queue:failed",
    ]


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(101, "101 s"), (600, "10 min"), (3 * 3600, "3 h")],
)
def test_queue_how_long_it_waits(tmp_path: Path, seconds: int, text: str) -> None:
    app = everything(tmp_path)
    queue = database_queue(app)
    now = queued(queue, "Ada")
    result = QueueCheck(queue, max_wait=100, clock=lambda: now + seconds).check()
    assert result.detail == (
        f"the oldest job has been waiting for {text} (limit 100 s): are the workers running?"
    )


def test_queue_without_tables_warns(tmp_path: Path) -> None:
    app = make_app(tmp_path, DatabaseProvider, QueueProvider, HEALTH_QUEUE_MAX_WAIT="60")
    status, detail = results(app)["queue"]
    assert status == WARN and detail.endswith("The tables: remige queue:table")


# -- scheduler ------------------------------------------------------------------------------------


def scheduler_check(app: Application, now: datetime, delay: int = 180) -> SchedulerCheck:
    runner = app.resolve(Scheduler)
    assert runner.store is not None
    return SchedulerCheck(runner.schedule, runner.store, delay, lambda: now)


def test_scheduler_that_does_not_come_by(tmp_path: Path) -> None:
    app = everything(tmp_path)
    runner = app.resolve(Scheduler)
    yesterday = MONDAY_8 - timedelta(days=1)
    runner.run(yesterday)  # the tasks appear yesterday at 8, and the backup starts
    assert scheduler_check(app, yesterday + timedelta(minutes=5)).check().status == OK

    # then the scheduler stops: at 9:05 yesterday "hourly" hasn't come by
    result = scheduler_check(app, yesterday + timedelta(hours=1, minutes=5)).check()
    at_9 = (yesterday + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    assert result.status == WARN
    assert result.detail == (
        f"'hourly' was due at {at_9} and the scheduler didn't come by: "
        "is schedule:run or schedule:work running?"
    )
    # not within the tolerance: at 9:02 it's still too early to tell
    assert scheduler_check(app, yesterday + timedelta(hours=1, minutes=2)).check().status == OK
    # today at 8:05 both are missing
    detail = scheduler_check(app, MONDAY_8 + timedelta(minutes=5)).check().detail
    assert detail.count("didn't come by") == 2


def test_scheduler_with_a_failed_task(tmp_path: Path) -> None:
    app = everything(tmp_path)
    runner = app.resolve(Scheduler)
    runner.run(MONDAY_8)
    assert runner.store is not None
    key = next(task._key for task in runner.schedule._tasks if task.title == "backup")
    runner.store.finished(key, FAILED, 12, "disk full")
    result = scheduler_check(app, MONDAY_8 + timedelta(minutes=5)).check()
    assert (result.status, result.detail) == (WARN, "'backup' failed last time: disk full")


def test_scheduler_with_one_task(tmp_path: Path) -> None:
    app = everything(tmp_path)
    runner = app.resolve(Scheduler)
    assert runner.store is not None
    schedule = Schedule()
    schedule.call(nothing).daily_at("08:00").name("backup")
    check = SchedulerCheck(schedule, runner.store, 180, lambda: MONDAY_8)
    assert check.check().detail == "1 task on time"


def test_scheduler_without_table(tmp_path: Path) -> None:
    app = make_app(tmp_path, DatabaseProvider, ScheduleProvider, Tasks)
    status, detail = results(app)["scheduler"]
    assert status == WARN and "Create it with: remige schedule:table" in detail


def test_scheduler_with_the_real_clock(tmp_path: Path) -> None:
    app = everything(tmp_path)
    runner = app.resolve(Scheduler)
    assert runner.store is not None
    result = SchedulerCheck(runner.schedule, runner.store, 180).check()
    assert result.status == OK


# -- mail -----------------------------------------------------------------------------------------


class FakeSmtp:
    """Instead of smtplib.SMTP: answers NOOP with the chosen code."""

    code = 250
    opened: list[tuple[Any, ...]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        FakeSmtp.opened.append((type(self).__name__, *args))

    def __enter__(self) -> FakeSmtp:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def noop(self) -> tuple[int, bytes]:
        return self.code, b"service not available"


class FakeSmtpSsl(FakeSmtp):
    pass


def test_mail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSmtpSsl)
    FakeSmtp.opened = []
    server = SmtpTransport("smtp.example.com", 587)
    assert MailCheck(server).check().detail == "smtp.example.com:587 answers"
    assert MailCheck(SmtpTransport("smtp.example.com", 465, use_ssl=True)).check().status == OK
    assert FakeSmtp.opened == [
        ("FakeSmtp", "smtp.example.com", 587),
        ("FakeSmtpSsl", "smtp.example.com", 465),
    ]
    monkeypatch.setattr(FakeSmtp, "code", 421)
    result = MailCheck(server).check()
    assert (result.status, result.detail) == (
        FAIL,
        "smtp.example.com:587 answers 421 service not available",
    )


def test_mail_with_more_servers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    first, backup = SmtpTransport("a.example.com"), SmtpTransport("b.example.com")
    assert MailCheck([first, backup]).check().detail == "a.example.com:587 answers, b.example.com:587 answers"

    def down(self: SmtpTransport) -> tuple[int, str]:
        if self.host == "a.example.com":
            raise ConnectionRefusedError("refused")
        return 250, "OK"

    monkeypatch.setattr(SmtpTransport, "ping", down)
    result = MailCheck([first, backup]).check()  # the backup works: only a warning
    assert (result.status, result.detail) == (
        WARN,
        "a.example.com:587 doesn't answer (refused); b.example.com:587 answers",
    )
    result = MailCheck([first, first]).check()
    assert result.status == FAIL
    with pytest.raises(ConnectionRefusedError):  # with a single server, Health tells the error
        MailCheck(first).check()


def test_database_check_on_its_own(tmp_path: Path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'db.sqlite3'}")
    config = Config({"MIGRATIONS_PATH": str(tmp_path / "none")})
    assert DatabaseCheck(database, config).check().detail == "answers (sqlite)"


def test_empty_store(tmp_path: Path) -> None:
    app = everything(tmp_path)
    store = app.resolve(Scheduler).store
    assert isinstance(store, ScheduleStore) and store.states() == {}
