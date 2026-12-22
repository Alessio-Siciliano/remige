"""The scheduler tasks: frequencies, conditions, options and what they run."""

from __future__ import annotations

import argparse
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from remige import Application, Command, Config, QueueProvider
from remige.modules.queue import FakeQueue, Queue
from remige.modules.schedule import Schedule
from remige.modules.schedule.schedule import CallTask, CommandTask, JobTask

from ..queue.sample import LOG, Greet

MONDAY_8 = datetime(2026, 12, 14, 8, 0)  # Monday, December 14, 2026, at 8:00


@pytest.fixture(autouse=True)
def _empty_log() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


def a_task() -> CallTask:
    return Schedule().call(lambda: None)


# -- frequencies -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("setter", "expression"),
    [
        (lambda t: t, "* * * * *"),
        (lambda t: t.every_minute(), "* * * * *"),
        (lambda t: t.every_two_minutes(), "*/2 * * * *"),
        (lambda t: t.every_five_minutes(), "*/5 * * * *"),
        (lambda t: t.every_ten_minutes(), "*/10 * * * *"),
        (lambda t: t.every_fifteen_minutes(), "*/15 * * * *"),
        (lambda t: t.every_thirty_minutes(), "*/30 * * * *"),
        (lambda t: t.hourly(), "0 * * * *"),
        (lambda t: t.hourly_at(15), "15 * * * *"),
        (lambda t: t.every_two_hours(), "0 */2 * * *"),
        (lambda t: t.every_six_hours(), "0 */6 * * *"),
        (lambda t: t.daily(), "0 0 * * *"),
        (lambda t: t.daily_at("02:30"), "30 2 * * *"),
        (lambda t: t.twice_daily(), "0 1,13 * * *"),
        (lambda t: t.twice_daily(8, 20), "0 8,20 * * *"),
        (lambda t: t.weekly(), "0 0 * * 0"),
        (lambda t: t.weekly_on("monday", "08:00"), "0 8 * * 1"),
        (lambda t: t.weekly_on(5), "0 0 * * 5"),
        (lambda t: t.monthly(), "0 0 1 * *"),
        (lambda t: t.monthly_on(15, "03:00"), "0 3 15 * *"),
        (lambda t: t.yearly(), "0 0 1 1 *"),
        (lambda t: t.cron("@hourly"), "0 * * * *"),
        (lambda t: t.weekdays().at("07:30"), "30 7 * * 1-5"),
        (lambda t: t.weekdays().daily_at("07:30"), "30 7 * * 1-5"),
        (lambda t: t.weekends().hourly(), "0 * * * 0,6"),
        (lambda t: t.days("thu", "Monday", 7).at("09:00"), "0 9 * * 0,1,4"),
        (lambda t: t.mondays(), "* * * * 1"),
        (lambda t: t.tuesdays(), "* * * * 2"),
        (lambda t: t.wednesdays(), "* * * * 3"),
        (lambda t: t.thursdays(), "* * * * 4"),
        (lambda t: t.fridays(), "* * * * 5"),
        (lambda t: t.saturdays(), "* * * * 6"),
        (lambda t: t.sundays(), "* * * * 0"),
    ],
)
def test_frequencies(setter: object, expression: str) -> None:
    task = a_task()
    assert setter(task) is task  # type: ignore[operator]
    assert task._expression == expression


@pytest.mark.parametrize(
    ("mistake", "message"),
    [
        (lambda t: t.hourly_at(60), "the minute goes from 0 to 59"),
        (lambda t: t.daily_at("8"), "HH:MM"),
        (lambda t: t.daily_at("8:5"), "HH:MM"),
        (lambda t: t.at("25:00"), "is not a valid time"),
        (lambda t: t.twice_daily(1, 24), "the hour goes from 0 to 23"),
        (lambda t: t.monthly_on(32), "the day goes from 1 to 31"),
        (lambda t: t.days(), "at least one day"),
        (lambda t: t.days(8), "from 0 to 7"),
        (lambda t: t.days("someday"), "Unknown day 'someday'"),
        (lambda t: t.cron("every day"), "it needs 5 fields"),
        (lambda t: t.between("8", "18:00"), "HH:MM"),
        (lambda t: t.timezone("Europa/Roma"), "Unknown time zone 'Europa/Roma'"),
        (lambda t: t.without_overlapping(0), "at least 1 minute"),
    ],
)
def test_errors_right_away(mistake: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        mistake(a_task())  # type: ignore[operator]


# -- when it starts --------------------------------------------------------------------------


def test_is_due() -> None:
    task = a_task().daily_at("08:00")
    assert task._is_due(MONDAY_8)
    assert task._is_due(MONDAY_8.replace(second=40))
    assert not task._is_due(MONDAY_8.replace(minute=1))


def test_between_also_across_midnight() -> None:
    day = a_task().hourly().between("08:00", "18:00")
    assert day._is_due(MONDAY_8) and day._is_due(MONDAY_8.replace(hour=18))
    assert not day._is_due(MONDAY_8.replace(hour=7)) and not day._is_due(MONDAY_8.replace(hour=19))
    night = a_task().hourly().between("22:00", "06:00")
    assert night._is_due(MONDAY_8.replace(hour=23)) and night._is_due(MONDAY_8.replace(hour=3))
    assert not night._is_due(MONDAY_8)


def test_when_called_only_when_it_is_time() -> None:
    calls: list[int] = []

    def condition() -> bool:
        calls.append(1)
        return len(calls) > 1

    task = a_task().daily_at("08:00").when(condition)
    assert not task._is_due(MONDAY_8.replace(hour=9)) and calls == []
    assert not task._is_due(MONDAY_8)
    assert task._is_due(MONDAY_8)


def test_environments() -> None:
    task = a_task().environments("production", "staging")
    assert task._is_due(MONDAY_8, "production") and task._is_due(MONDAY_8, "staging")
    assert not task._is_due(MONDAY_8, "local")


@pytest.fixture
def server_in_utc(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The server on UTC time (the system TZ variable), as in containers."""
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.setenv("TZ", "Europe/Rome")
    time.tzset()


@pytest.mark.usefixtures("server_in_utc")
def test_time_zone_of_the_task_and_the_default_one() -> None:
    eight_in_rome = datetime(2026, 12, 14, 7, 0, tzinfo=UTC)  # in winter Rome is UTC+1
    task = a_task().daily_at("08:00")
    assert not task._is_due(eight_in_rome)  # without a zone: the server's time, here UTC
    assert task._is_due(eight_in_rome.replace(hour=8))
    assert task._is_due(eight_in_rome, default_zone=ZoneInfo("Europe/Rome"))
    assert a_task().daily_at("08:00").timezone("Europe/Rome")._is_due(eight_in_rome)
    fixed = timezone(timedelta(hours=1))
    assert a_task().daily_at("08:00").timezone(fixed)._is_due(eight_in_rome)  # 8 at UTC+1


def test_next_run() -> None:
    task = a_task().weekly_on("monday", "08:00")
    assert task._next_run(datetime(2026, 12, 11, 10, 0)) == MONDAY_8
    now = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    upcoming = a_task().daily_at("08:00")._next_run(now, ZoneInfo("Europe/Rome"))
    assert upcoming == datetime(2026, 12, 12, 8, 0, tzinfo=ZoneInfo("Europe/Rome"))


def test_last_scheduled() -> None:
    assert a_task().daily_at("08:00")._last_scheduled(MONDAY_8 + timedelta(hours=3)) == MONDAY_8
    now = datetime(2026, 12, 14, 7, 30, tzinfo=UTC)  # 8:30 in Rome
    last = a_task().daily_at("08:00").timezone("Europe/Rome")._last_scheduled(now)
    assert last == datetime(2026, 12, 14, 8, 0, tzinfo=ZoneInfo("Europe/Rome"))


def test_name_options_and_key() -> None:
    task = Schedule().command("db:export backup.sql").daily_at("02:00")
    assert task.title == task._description == "db:export backup.sql"
    assert task._options() == [] and not task._needs_locks
    key = task._key
    task.name("nightly backup").timezone("Europe/Rome").between("01:00", "03:00")
    task.environments("production").when(lambda: True).without_overlapping()
    assert task.title == "nightly backup"
    assert task._key == key  # the name doesn't change the key of the locks
    assert task._options() == [
        "Europe/Rome",
        "between 01:00 and 03:00",
        "only production",
        "with condition",
        "without_overlapping",
    ]
    assert task._needs_locks and task._overlap_minutes == 5  # minutes without a renewal
    assert Schedule().command("db:export backup.sql").hourly()._key != key  # different schedule


def test_schedule_due_in_order_and_with_environment_and_time_zone() -> None:
    schedule = Schedule(environment="production", timezone="Europe/Rome")
    first = schedule.call(lambda: None).daily_at("08:00")
    schedule.call(lambda: None).daily_at("09:00")
    third = schedule.call(lambda: None).every_minute().environments("production")
    schedule.call(lambda: None).every_minute().environments("local")
    assert schedule.due(datetime(2026, 12, 14, 7, 0, tzinfo=UTC)) == [first, third]
    assert isinstance(schedule._timezone, ZoneInfo)
    assert Schedule()._timezone is None and Schedule()._environment == "local"


# -- what it runs ----------------------------------------------------------------------------


class Exit(Command):
    name = "test:exit"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("code", type=int)

    def handle(self, args: argparse.Namespace) -> int:
        LOG.append(f"exiting with {args.code}")
        return int(args.code)


def test_command() -> None:
    app = Application()
    app.console.add(Exit)
    task = Schedule().command("test:exit  0")
    assert task.argv == ["test:exit", "0"] and task._description == "test:exit 0"
    task.run(app)
    with pytest.raises(RuntimeError, match="exited with code 3"):
        Schedule().command("test:exit 3").run(app)
    with pytest.raises(LookupError, match="'no:such' doesn't exist"):
        Schedule().command("no:such").run(app)
    assert LOG == ["exiting with 0", "exiting with 3"]
    with pytest.raises(ValueError, match="give the command"):
        Schedule().command("  ")


class Counter:
    def __init__(self) -> None:
        self.times = 0


class ClearSessions:
    def __init__(self, counter: Counter) -> None:
        self.counter = counter

    def handle(self, config: Config) -> None:
        self.counter.times += 1
        LOG.append(f"cleared ({config.get('APP_NAME')})")


class ClearAsync:
    async def handle(self, counter: Counter) -> None:
        counter.times += 10
        LOG.append("cleared async")


def function(counter: Counter) -> None:
    counter.times += 100


async def function_async() -> None:
    LOG.append("function async")


def test_call_with_classes_and_functions() -> None:
    app = Application(config=Config({"APP_NAME": "test"}))
    app.singleton(Counter)
    schedule = Schedule()
    for target in (ClearSessions, ClearAsync, function, function_async):
        schedule.call(target).run(app)
    assert app.resolve(Counter).times == 111
    assert LOG == ["cleared (test)", "cleared async", "function async"]
    assert [task._description for task in schedule._tasks] == [
        "ClearSessions",
        "ClearAsync",
        "function",
        "function_async",
    ]


def test_wrong_calls() -> None:
    with pytest.raises(TypeError, match="must have a handle\\(\\) method"):
        Schedule().call(Counter)
    with pytest.raises(TypeError, match="class with handle\\(\\) or a function"):
        Schedule().call(42)  # type: ignore[arg-type]


def test_queued_job() -> None:
    app = Application(providers=[QueueProvider])
    task = Schedule().job(Greet("Ada"), queue="mail")
    assert isinstance(task, JobTask) and task._description == "Greet"
    with app.override(Queue, FakeQueue()) as queue:
        task.run(app)
        task.run(app)
    queue.assert_pushed_times(Greet, 2)
    queue.assert_pushed(Greet, lambda job: job.name == "Ada", queue="mail")


def test_job_without_queue_or_not_a_job() -> None:
    with pytest.raises(LookupError, match="add QueueProvider"):
        Schedule().job(Greet("Ada")).run(Application())
    with pytest.raises(TypeError, match="is not a job"):
        Schedule().job(object())  # type: ignore[arg-type]


def test_the_task_types() -> None:
    schedule = Schedule()
    assert isinstance(schedule.command("test:exit 0"), CommandTask)
    assert isinstance(schedule.call(function), CallTask)
