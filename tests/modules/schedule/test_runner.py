"""The scheduler at work: tasks of the minute, errors, state and locks in the database, schedule:work."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, DatabaseProvider, ScheduleProvider, ServiceProvider
from remige.exceptions import ConfigError
from remige.modules.database import Database
from remige.modules.schedule import Schedule
from remige.modules.schedule import runner as runner_module
from remige.modules.schedule.runner import Scheduler, ScheduleWorker
from remige.modules.schedule.state import ScheduleStore, ScheduleTableError

from ...helpers import log_fields, log_lines
from ..queue.sample import LOG

MONDAY_8 = datetime(2026, 12, 14, 8, 0)


@pytest.fixture(autouse=True)
def _empty_log() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


@pytest.fixture
def log() -> Iterator[list[str]]:
    """The lines the scheduler writes to the ``remige.schedule`` log."""
    with log_lines("remige.schedule") as lines:
        yield lines


def write(text: str) -> None:
    LOG.append(text)


def explode() -> None:
    raise RuntimeError("service down")


def scheduler(schedule: Schedule, store: ScheduleStore | None = None) -> Scheduler:
    return Scheduler(Application(), schedule, store, clock=lambda: MONDAY_8)


def test_runs_the_tasks_of_the_minute_and_an_error_does_not_stop_the_others(log: list[str]) -> None:
    schedule = Schedule()
    schedule.call(lambda: write("first")).daily_at("08:00")
    schedule.call(explode).every_minute().name("breaks")
    schedule.call(lambda: write("not its time")).daily_at("09:00")
    schedule.call(lambda: write("last")).every_minute()
    runner = scheduler(schedule)

    results = runner.run()

    assert LOG == ["first", "last"]
    assert [r.status for r in results] == ["done", "failed", "done"]
    assert results[1].detail == "service down"
    assert log[:3] == ["DEBUG Task <lambda>: running", log[1], "DEBUG Task breaks: running"]
    assert re.fullmatch(r"INFO Task <lambda>: done in \d+ ms", log[1])
    assert re.fullmatch(r"ERROR Task breaks: failed \(\d+ ms\): service down", log[3])


def test_every_scheduler_line_has_its_fields() -> None:
    schedule = Schedule()
    schedule.call(lambda: write("done")).daily_at("08:00").name("report")
    schedule.call(explode).every_minute().name("breaks")
    with log_fields("remige.schedule") as fields, log_lines("remige.schedule") as lines:
        scheduler(schedule).run()
    # one measure: the text and the field say the same time
    assert lines[1] == f"INFO Task report: done in {fields[1]['remige.task.duration_ms']} ms"
    assert lines[3].startswith(f"ERROR Task breaks: failed ({fields[3]['remige.task.duration_ms']} ms)")
    report = {"remige.task.name": "report", "remige.task.schedule": "0 8 * * *"}
    breaks = {"remige.task.name": "breaks", "remige.task.schedule": "* * * * *"}
    assert fields == [
        {"event.name": "remige.task.started", **report},
        {
            "event.name": "remige.task.done",
            **report,
            "remige.task.duration_ms": fields[1]["remige.task.duration_ms"],
        },
        {"event.name": "remige.task.started", **breaks},
        {
            "event.name": "remige.task.failed",
            **breaks,
            "remige.task.duration_ms": fields[3]["remige.task.duration_ms"],
        },
    ]
    assert isinstance(fields[1]["remige.task.duration_ms"], int)


def test_a_failed_task_has_the_traceback(caplog: pytest.LogCaptureFixture) -> None:
    schedule = Schedule()
    schedule.call(explode).every_minute().name("breaks")
    scheduler(schedule).run()
    (record,) = [record for record in caplog.records if record.levelname == "ERROR"]
    assert record.exc_info and str(record.exc_info[1]) == "service down"


def test_the_minute_is_the_given_one_without_seconds() -> None:
    schedule = Schedule()
    schedule.call(lambda: write("at 9")).daily_at("09:00")
    runner = scheduler(schedule)
    assert runner.run(MONDAY_8.replace(hour=9, second=59)) and LOG == ["at 9"]


def test_without_database_without_overlapping_stops() -> None:
    schedule = Schedule()
    schedule.call(lambda: None).name("backup").without_overlapping()
    runner = scheduler(schedule)
    with pytest.raises(ConfigError, match="(?s)'backup' uses without_overlapping\\(\\).*schedule:table"):
        runner.run()


def test_the_provider_says_it_at_startup() -> None:
    class Tasks(ServiceProvider):
        def schedule(self, schedule: Schedule) -> None:
            schedule.call(lambda: None).without_overlapping()

    with pytest.raises(
        ConfigError, match="keeps the lock in the database, but the database module is not active"
    ):
        Application(providers=[ScheduleProvider, Tasks])


# -- with the database --------------------------------------------------------------------------


@pytest.fixture
def app(tmp_path: Path) -> Application:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'app.sqlite3'}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "SCHEDULE_TABLE": "tasks",
        }
    )
    app = Application(providers=[DatabaseProvider, ScheduleProvider], config=config)
    assert app.console.run(["schedule:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    return app


def store(app: Application) -> ScheduleStore:
    return ScheduleStore(app.resolve(Database), "tasks")


def test_remembers_the_state_of_every_task(app: Application) -> None:
    schedule = Schedule()
    schedule.call(lambda: write("ok")).every_minute().name("works")
    schedule.call(explode).every_minute().name("broken")
    schedule.call(lambda: write("never")).daily_at("03:00").name("at night")
    runner = server(app, schedule, Clock())
    assert [r.status for r in runner.run(MONDAY_8)] == ["done", "failed"]

    minute = int(MONDAY_8.timestamp())
    states = {state.title: state for state in store(app).states().values()}
    assert set(states) == {"works", "broken", "at night"}  # the one that wasn't due too
    works, broken, night = states["works"], states["broken"], states["at night"]
    assert (works.created_at, works.last_due_at, works.last_run_at) == (minute, minute, minute)
    assert (works.last_status, works.last_error, works.expression) == ("done", None, "* * * * *")
    assert works.last_duration_ms is not None and works.last_duration_ms >= 0
    assert (broken.last_status, broken.last_error) == ("failed", "service down")
    assert (night.created_at, night.last_due_at, night.last_run_at, night.last_status) == (
        minute,
        None,
        None,
        None,
    )
    assert works.locked_by is None and not works.locked(minute)  # without without_overlapping: no lock


def test_due_but_the_conditions_say_no(app: Application) -> None:
    schedule = Schedule()
    schedule.call(lambda: write("never")).every_minute().when(lambda: False)
    runner = server(app, schedule, Clock())
    assert runner.run(MONDAY_8) == []
    (state,) = store(app).states().values()  # it passed by: the scheduler is running
    assert state.last_due_at == int(MONDAY_8.timestamp()) and state.last_run_at is None


def test_the_missing_table(tmp_path: Path, log: list[str], caplog: pytest.LogCaptureFixture) -> None:
    database = Database(f"sqlite:///{tmp_path / 'empty.sqlite3'}")
    explanation = "The tasks table 'scheduled_tasks' doesn't answer .*remige schedule:table"
    with pytest.raises(ScheduleTableError, match=explanation):
        ScheduleStore(database).acquire("backup", 60, now=1000)

    # without without_overlapping it starts all the same: the state is simply not saved
    schedule = Schedule()
    schedule.call(lambda: write("starts")).every_minute()
    schedule.call(lambda: write("never")).every_minute().without_overlapping()
    runner = scheduler(schedule, ScheduleStore(database))
    assert [r.status for r in runner.run()] == ["done", "failed"] and LOG == ["starts"]
    assert log[-1].startswith("ERROR Task <lambda>: failed (") and "remige schedule:table" in log[-1]
    assert not caplog.records[-1].exc_info  # a missing table explains itself: no traceback


def test_an_interrupt_passes_as_it_is(tmp_path: Path) -> None:
    table = ScheduleStore(Database(f"sqlite:///{tmp_path / 'db.sqlite3'}"))
    with pytest.raises(KeyboardInterrupt), table._connection():
        raise KeyboardInterrupt


def test_the_table_of_the_old_version(tmp_path: Path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'old.sqlite3'}")
    db = database.connect()
    db.execute("CREATE TABLE scheduled_tasks (key VARCHAR(255) PRIMARY KEY, owner VARCHAR(255))")
    db.commit()
    db.close()
    with pytest.raises(ScheduleTableError, match="and is it the one of this version\\?"):
        ScheduleStore(database).acquire("backup", 60, now=1000)


class Clock:
    """The clock of the test servers: moved by hand."""

    def __init__(self) -> None:
        self.now = MONDAY_8

    def __call__(self) -> datetime:
        return self.now


def server(app: Application, schedule: Schedule, clock: Clock) -> Scheduler:
    """A copy of the application: its scheduler, with its locks, on the same database."""
    return Scheduler(app, schedule, store(app), clock=clock)


def test_without_overlapping_one_run_at_a_time(app: Application, log: list[str]) -> None:
    clock = Clock()
    schedule = Schedule()
    task = schedule.call(lambda: write("sync")).every_minute().without_overlapping(10)
    runner = server(app, schedule, clock)
    assert [r.status for r in runner.run(MONDAY_8)] == ["done"]

    clock.now = MONDAY_8.replace(second=30)  # launched again in the same minute: already done
    with log_fields("remige.schedule") as fields:
        results = runner.run(MONDAY_8)
    assert fields == [
        {
            "event.name": "remige.task.skipped",
            "remige.task.name": "<lambda>",
            "remige.task.schedule": "* * * * *",
            "remige.task.skip_reason": "already running, or already done this minute",
        }
    ]
    assert [(r.status, r.detail) for r in results] == [
        ("skipped", "already running, or already done this minute")
    ]
    assert log[-1] == "DEBUG Task <lambda>: skipped: already running, or already done this minute"

    clock.now = MONDAY_8 + timedelta(minutes=1)  # the next minute it starts again
    assert [r.status for r in runner.run(clock.now)] == ["done"]

    # another process is still running it
    clock.now = MONDAY_8 + timedelta(minutes=2)
    assert store(app).acquire(task._key, 600, now=int(clock.now.timestamp()))
    assert [r.status for r in runner.run(clock.now)] == ["skipped"]
    assert LOG == ["sync", "sync"]


def test_without_overlapping_even_if_it_fails(app: Application) -> None:
    clock = Clock()
    schedule = Schedule()
    schedule.call(explode).every_minute().without_overlapping()
    runner = server(app, schedule, clock)
    assert [r.status for r in runner.run(MONDAY_8)] == ["failed"]
    clock.now = MONDAY_8 + timedelta(minutes=1)
    assert [r.status for r in runner.run(clock.now)] == ["failed"]  # not "skipped": the lock is free


def test_without_overlapping_with_three_servers(app: Application) -> None:
    clock = Clock()

    def three_servers() -> list[str]:
        statuses = []
        for _ in range(3):  # three copies of the application, each with its own locks
            schedule = Schedule()
            schedule.call(lambda: write("backup")).every_minute().without_overlapping()
            runner = server(app, schedule, clock)
            statuses += [r.status for r in runner.run(clock.now)]
            clock.now += timedelta(seconds=5)  # the others arrive after the first has finished
        return statuses

    assert three_servers() == ["done", "skipped", "skipped"]
    clock.now = MONDAY_8 + timedelta(minutes=1)  # the next minute it starts over
    assert three_servers() == ["done", "skipped", "skipped"]
    assert LOG == ["backup", "backup"]


DURING: list[tuple[str, str]] = []


def long_sync() -> None:
    """While it runs on server 1, the other servers (and the same server) try to run it again."""
    if DURING:  # if the lock didn't hold, it would start again in here: the test sees it
        DURING.append(("ran again!", ""))
        return
    LOG.append("syncing")
    for name, minutes in (
        ("server 2, same minute", 0),
        ("server 3, next minute", 1),
        ("server 1, next minute", 2),
    ):
        CLOCK.now = MONDAY_8 + timedelta(minutes=minutes, seconds=30)
        runner = server(APP[0], sync(), CLOCK)
        DURING.extend((name, r.status) for r in runner.run(CLOCK.now.replace(second=0)))


def sync() -> Schedule:
    """The schedule of every server: the same code, so the same task."""
    schedule = Schedule()
    schedule.call(long_sync).every_minute().without_overlapping()
    return schedule


CLOCK = Clock()
APP: list[Application] = []


def test_without_overlapping_never_and_anywhere(app: Application) -> None:
    APP[:] = [app]
    DURING.clear()
    CLOCK.now = MONDAY_8
    assert sync()._tasks[0]._key == sync()._tasks[0]._key  # the same on every server

    runner = server(app, sync(), CLOCK)
    assert [r.status for r in runner.run(MONDAY_8)] == ["done"]

    # while it lasted (until 08:02:30), nobody ran it again: neither other servers nor the same one
    assert DURING == [
        ("server 2, same minute", "skipped"),
        ("server 3, next minute", "skipped"),
        ("server 1, next minute", "skipped"),
    ]
    assert LOG == ["syncing"]

    # finished after the end of its minute: the lock is free, the next minute it starts again
    DURING.clear()
    CLOCK.now = MONDAY_8 + timedelta(minutes=3)
    runner = server(app, sync(), CLOCK)
    DURING.append(("server 2", ""))  # so inside it doesn't try to launch it again
    assert [r.status for r in runner.run(CLOCK.now)] == ["done"]


def test_held_until_the_end_of_the_minute_or_released(app: Application) -> None:
    mine, other = store(app), store(app)
    code = mine.acquire("backup", 600, now=1010, minute=1000)
    assert code
    mine.release("backup", code, end_of_minute=1060, now=1020)  # finished early: held to the end
    assert other.acquire("backup", 600, now=1059, minute=1000) is None  # same minute: already done
    assert other.acquire("backup", 600, now=1075, minute=1000) is None  # even reached late
    code = other.acquire("backup", 600, now=1061, minute=1060)  # the next minute starts again
    assert code
    other.release("backup", code, end_of_minute=1120, now=1200)  # finished after its minute
    (state,) = other.states().values()
    assert (state.locked_by, state.locked(1200)) == (None, False)
    assert mine.acquire("backup", 600, now=1200, minute=1200)


def test_a_server_late_on_a_minute_doesnt_run_it_again(app: Application, log: list[str]) -> None:
    # server A runs the minute 8:00 at 8:00:01; server B, slowed down by a task before it,
    # reaches the same minute at 8:01:11, when the lock of A had already "expired" at 8:00:59
    schedule = Schedule()
    schedule.call(lambda: write("invoices")).every_minute().without_overlapping()
    a, b = Clock(), Clock()
    a.now, b.now = MONDAY_8.replace(second=1), MONDAY_8 + timedelta(minutes=1, seconds=11)
    assert [r.status for r in server(app, schedule, a).run(MONDAY_8)] == ["done"]
    assert [r.status for r in server(app, schedule, b).run(MONDAY_8)] == ["skipped"]
    assert [r.status for r in server(app, schedule, b).run(MONDAY_8 + timedelta(minutes=1))] == ["done"]
    assert LOG == ["invoices", "invoices"]  # once per minute


def test_the_locks(app: Application) -> None:
    mine, other = store(app), store(app)
    assert mine.owner != other.owner
    code = mine.acquire("backup", 60, now=1000)
    assert code and code.startswith(mine.owner + ":")
    assert other.acquire("backup", 60, now=1030) is None
    other.release("backup", "someone-else", end_of_minute=0, now=1030)  # not its own: it stays
    assert other.acquire("backup", 60, now=1030) is None
    mine.release("backup", code, end_of_minute=0, now=1030)
    code = other.acquire("backup", 60, now=1031)
    assert code
    newer = mine.acquire("backup", 60, now=1091)  # expired: whoever took it stopped
    assert newer
    (state,) = mine.states().values()
    assert (state.locked_by, state.locked_until, state.locked(1150)) == (newer, 1151, True)


def test_each_run_has_its_own_lock(app: Application) -> None:
    # the same process (schedule:work runs each minute in a thread): run 1 lasted longer than its
    # lock, run 2 took it; when run 1 finishes it must not release the lock of run 2
    table = store(app)
    first = table.acquire("backup", 60, now=1000)
    second = table.acquire("backup", 60, now=1060)
    assert first and second and first != second
    table.release("backup", first, end_of_minute=1060, now=1070)
    assert table.acquire("backup", 60, now=1080) is None  # run 2 still holds it
    assert table.states()["backup"].locked_by == second


def wait_for(condition: Any, seconds: float = 5) -> None:
    """Waits for the renewal thread (it runs every few milliseconds in these tests)."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "the lock wasn't renewed in time"
        time.sleep(0.005)


@pytest.fixture
def fast_renewal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_module, "RENEW_EVERY", 0.01)


@pytest.mark.usefixtures("fast_renewal")
def test_a_long_task_keeps_its_lock(app: Application) -> None:
    # expires_after=1: without renewal, after a minute another server would start it again
    clock = Clock()
    other = Clock()
    seen: list[str] = []

    def renewed() -> bool:  # the expiry moved to one minute after the (fake) present
        return store(app).states()[task._key].locked_until == int(clock.now.timestamp()) + 60

    def long_task() -> None:
        clock.now = other.now = MONDAY_8 + timedelta(minutes=3)  # three times its expiry
        wait_for(renewed)
        seen.extend(r.status for r in server(app, schedule, other).run(other.now))

    schedule = Schedule()
    task = schedule.call(long_task).every_minute().without_overlapping(expires_after=1)
    assert [r.status for r in server(app, schedule, clock).run(MONDAY_8)] == ["done"]
    assert seen == ["skipped"]  # another server, while it was running: the lock was still held
    assert not [t for t in threading.enumerate() if t.name == "remige-lock"]  # renewal stopped


def test_a_crashed_run_frees_the_task_after_expires_after(app: Application) -> None:
    table = store(app)
    assert table.acquire("backup", 300, now=1000, minute=960)  # then the process is killed
    assert table.acquire("backup", 300, now=1260, minute=1260) is None  # 4 minutes: still held
    assert table.acquire("backup", 300, now=1320, minute=1320)  # 5 minutes without renewal: free


@pytest.mark.usefixtures("fast_renewal")
def test_a_renewal_that_fails_doesnt_stop_the_task(
    app: Application, monkeypatch: pytest.MonkeyPatch, log: list[str]
) -> None:
    attempts: list[int] = []

    def database_down(*args: object) -> bool:
        attempts.append(1)
        raise ScheduleTableError("the database doesn't answer")

    monkeypatch.setattr(ScheduleStore, "renew", database_down)
    schedule = Schedule()
    schedule.call(lambda: wait_for(lambda: len(attempts) >= 2)).every_minute().without_overlapping()
    with log_fields("remige.schedule") as fields:
        assert [r.status for r in server(app, schedule, Clock()).run(MONDAY_8)] == ["done"]
    assert (
        "WARNING Task <lambda>: lock not renewed, trying again in 0.01 s: the database doesn't answer" in log
    )
    assert {
        "event.name": "remige.task.lock_not_renewed",
        "remige.task.name": "<lambda>",
        "remige.task.schedule": "* * * * *",
    } in fields


@pytest.mark.usefixtures("fast_renewal")
def test_a_lock_taken_by_someone_else_isnt_renewed(
    app: Application, monkeypatch: pytest.MonkeyPatch, log: list[str]
) -> None:
    calls: list[int] = []

    def taken(*args: object) -> bool:
        calls.append(1)
        return False  # it expired (the database was down for minutes) and another server took it

    monkeypatch.setattr(ScheduleStore, "renew", taken)
    schedule = Schedule()
    schedule.call(lambda: time.sleep(0.1)).every_minute().without_overlapping()
    assert [r.status for r in server(app, schedule, Clock()).run(MONDAY_8)] == ["done"]
    assert calls == [1]  # it stops trying
    assert (
        "WARNING Task <lambda>: lost its lock (not renewed for 5 minutes): another server may start it" in log
    )


def test_the_rows_of_removed_tasks(app: Application) -> None:
    table = store(app)
    for key in ("stays", "removed", "removed-running"):
        table.acquire(key, 0, now=1000, title=key, expression="* * * * *")
    table.acquire("removed-running", 600, now=1000)
    assert [s.key for s in table.stale(["stays"], now=1010)] == ["removed"]  # not the running one
    assert [s.key for s in table.prune(["stays"], now=1010)] == ["removed"]
    assert sorted(table.states()) == ["removed-running", "stays"]
    assert table.prune(["stays"], now=1010) == []


def test_the_scheduler_of_the_container_uses_the_table(app: Application) -> None:
    runner = app.resolve(Scheduler)
    assert isinstance(runner.store, ScheduleStore) and runner.store.table == "tasks"
    assert app.resolve(Scheduler) is runner
    assert Application(providers=[ScheduleProvider]).resolve(Scheduler).store is None


# -- schedule:work ------------------------------------------------------------------------------


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now
        self.waits: list[float] = []

    def __call__(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.now += timedelta(seconds=seconds)


def test_schedule_work_launches_every_minute_in_a_thread() -> None:
    minutes: list[tuple[datetime, str]] = []
    schedule = Schedule()
    runner = scheduler(schedule)

    def record(now: datetime | None = None) -> list[Any]:
        assert now is not None
        minutes.append((now, threading.current_thread().name))
        return []

    runner.run = record  # type: ignore[method-assign]
    clock = FakeClock(MONDAY_8.replace(second=58, microsecond=500_000))

    assert ScheduleWorker(runner, clock=clock, sleeper=clock.sleep).run(max_minutes=2) == 2

    assert minutes == [
        (MONDAY_8 + timedelta(minutes=1), "remige-schedule"),
        (MONDAY_8 + timedelta(minutes=2), "remige-schedule"),
    ]
    assert clock.waits[:2] == [1.0, 0.5] and max(clock.waits) == 1.0


def test_schedule_work_stops_and_waits_for_the_tasks() -> None:
    schedule = Schedule()
    stopped = threading.Event()
    runner = scheduler(schedule)
    worker = ScheduleWorker(runner, clock=lambda: MONDAY_8)

    def slow_task(now: datetime | None = None) -> list[object]:
        worker.stop()  # SIGTERM arrives while the task is running
        stopped.wait(0.05)
        LOG.append("finished")
        return []

    runner.run = slow_task  # type: ignore[assignment,method-assign]
    clock = FakeClock(MONDAY_8.replace(second=59, microsecond=999_000))
    worker.clock, worker.sleeper = clock, clock.sleep
    assert worker.run() == 1
    assert LOG == ["finished"]  # run() returned only after the end of the task

    worker.stop()
    assert worker.run() == 0
