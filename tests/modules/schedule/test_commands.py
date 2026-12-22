"""The scheduler commands and the provider that collects the tasks from the schedule() methods."""

from __future__ import annotations

import signal
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from remige import Application, Config, DatabaseProvider, ScheduleProvider, ServiceProvider
from remige.modules.schedule import Schedule
from remige.modules.schedule import commands as schedule_commands
from remige.modules.schedule.runner import Scheduler

from ...helpers import log_fields, log_lines
from ..queue.sample import LOG

MONDAY_8 = datetime(2026, 12, 14, 8, 0)


@pytest.fixture(autouse=True)
def _empty_log() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


@pytest.fixture(autouse=True)
def _signals(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    installed: list[Any] = []
    monkeypatch.setattr(signal, "signal", lambda number, handler: installed.append((number, handler)))
    return installed


def greet() -> None:
    LOG.append("hello")


def explode() -> None:
    raise RuntimeError("down")


class Tasks(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(greet).daily_at("08:00")
        schedule.command("schedule:list").weekly_on("monday", "09:00").timezone("Europe/Rome")
        schedule.call(greet).cron("0 0 31 2 *").name("february 31")


class MoreTasks(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(explode).daily_at("08:00").environments("production")


class NoTasks(ServiceProvider):
    pass


def app_with(*providers: type[ServiceProvider], **settings: str) -> Application:
    app = Application(providers=[ScheduleProvider, *providers], config=Config(settings))
    app.resolve(Scheduler).clock = lambda: MONDAY_8
    return app


def test_the_provider_collects_the_tasks_with_environment_and_time_zone() -> None:
    app = app_with(Tasks, NoTasks, MoreTasks, APP_ENV="production", SCHEDULE_TIMEZONE="Europe/Rome")
    schedule = app.resolve(Schedule)
    assert [task.title for task in schedule._tasks] == ["greet", "schedule:list", "february 31", "explode"]
    assert schedule._environment == "production" and schedule._timezone == ZoneInfo("Europe/Rome")
    default = app_with().resolve(Schedule)
    assert default._environment == "local" and default._timezone is None and default._tasks == []


def test_schedule_run(capsys: pytest.CaptureFixture[str]) -> None:
    app = app_with(Tasks)
    with log_lines("remige.schedule") as lines:
        assert app.console.run(["schedule:run"]) == 0
    assert LOG == ["hello"]
    assert lines[0] == "DEBUG Task greet: running"
    assert capsys.readouterr().out == ""  # everything in the log


def test_schedule_run_with_an_error_exits_with_1() -> None:
    assert app_with(Tasks, MoreTasks, APP_ENV="production").console.run(["schedule:run"]) == 1
    assert LOG == ["hello"]


def test_schedule_run_with_nothing_to_do() -> None:
    app = app_with(Tasks)
    app.resolve(Scheduler).clock = lambda: MONDAY_8.replace(hour=10, minute=7)
    with log_lines("remige.schedule") as lines, log_fields("remige.schedule") as fields:
        assert app.console.run(["schedule:run"]) == 0
    assert lines == ["DEBUG No tasks to run at 10:07."]
    assert fields == [{"event.name": "remige.scheduler.idle"}]


def test_schedule_run_and_work_without_database_for_the_locks(capsys: pytest.CaptureFixture[str]) -> None:
    app = app_with()
    app.resolve(Schedule).call(greet).without_overlapping()  # added after startup
    assert app.console.run(["schedule:run"]) == 1
    assert app.console.run(["schedule:work"]) == 1
    message = "keeps the lock in the database, but the database module is not active"
    assert capsys.readouterr().out.count(message) == 2


def test_schedule_work(monkeypatch: pytest.MonkeyPatch, _signals: list[Any]) -> None:
    started: list[Any] = []

    class FakeWorker:
        def __init__(self, scheduler: Scheduler) -> None:
            started.append(scheduler)

        def stop(self) -> None:
            started.append("stop")

        def alive(self) -> bool:
            return True

        def run(self) -> int:
            handler = _signals[0][1]
            handler(signal.SIGTERM, None)  # as if SIGTERM arrived
            return 3

    monkeypatch.setattr(schedule_commands, "ScheduleWorker", FakeWorker)
    app = app_with(Tasks)
    with log_lines("remige.schedule") as lines, log_fields("remige.schedule") as fields:
        assert app.console.run(["schedule:work"]) == 0
    assert fields == [
        {"event.name": "remige.scheduler.started"},
        {"event.name": "remige.scheduler.stopping"},
        {"event.name": "remige.scheduler.stopped"},
    ]
    assert started == [app.resolve(Scheduler), "stop"]
    assert [number for number, _ in _signals] == [signal.SIGTERM, signal.SIGINT]
    assert lines == [
        "INFO Scheduler started: checking the tasks at the start of every minute. Ctrl+C to stop it.",
        "INFO Stop requested: waiting for the running tasks.",
        "INFO Scheduler stopped.",
    ]


def test_schedule_list(capsys: pytest.CaptureFixture[str]) -> None:
    app = app_with(Tasks)
    assert app.console.run(["schedule:list"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Schedule    Next              Task",
        "0 8 * * *   2026-12-15 08:00  greet",
        "0 9 * * 1   2026-12-14 09:00  schedule:list   (Europe/Rome)",
        "0 0 31 2 *  never             february 31",
    ]


def test_schedule_list_empty(capsys: pytest.CaptureFixture[str]) -> None:
    assert app_with().console.run(["schedule:list"]) == 0
    assert "add the method `schedule(self, schedule)`" in capsys.readouterr().out


def test_schedule_table(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = app_with(MIGRATIONS_PATH=str(tmp_path / "migrations"), SCHEDULE_TABLE="locks")
    assert app.console.run(["schedule:table"]) == 0
    (file,) = (tmp_path / "migrations").glob("*_create_scheduled_tasks_table.py")
    assert 'self.schema.create("locks")' in file.read_text()
    assert capsys.readouterr().out.endswith("Next: remige migrate\n")

    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "schedule.table.stub").write_text("# mine: {{ table }}\n")
    app = app_with(STUBS_PATH=str(stubs), SCHEDULE_TABLE="locks")
    assert app.console.run(["schedule:table", "--path", str(tmp_path / "others")]) == 0
    (mine,) = (tmp_path / "others").glob("*.py")
    assert mine.read_text() == "# mine: locks\n"


def test_with_the_database_there_is_the_table(tmp_path: Path) -> None:
    app = Application(
        providers=[DatabaseProvider, ScheduleProvider],
        config=Config({"DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}"}),
    )
    store = app.resolve(Scheduler).store
    assert store is not None and store.table == "scheduled_tasks"


def app_with_table(tmp_path: Path, *providers: type[ServiceProvider], **settings: str) -> Application:
    settings = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "MIGRATIONS_PATH": str(tmp_path / "migrations"),
        **settings,
    }
    app = Application(providers=[DatabaseProvider, ScheduleProvider, *providers], config=Config(settings))
    app.resolve(Scheduler).clock = lambda: MONDAY_8
    assert app.console.run(["schedule:table"]) == 0
    assert app.console.run(["migrate", "--force"]) == 0
    return app


def removed_task(app: Application) -> None:
    """A row of a task that is no longer in the code."""
    store = app.resolve(Scheduler).store
    assert store is not None
    store.acquire("old", 0, now=1000, title="send_newsletter", expression="0 9 * * 1")


def test_schedule_list_warns_about_removed_rows(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = app_with_table(tmp_path, Tasks)
    capsys.readouterr()
    assert app.console.run(["schedule:list"]) == 0
    assert "tasks that no longer exist" not in capsys.readouterr().out
    removed_task(app)
    assert app.console.run(["schedule:list"]) == 0
    assert capsys.readouterr().out.endswith("\n1 row of tasks that no longer exist: remige schedule:prune\n")


def test_schedule_list_warns_if_the_table_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = Application(
        providers=[DatabaseProvider, ScheduleProvider, Tasks],
        config=Config({"DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}"}),
    )
    assert app.console.run(["schedule:list"]) == 0
    assert "\nWarning: The tasks table 'scheduled_tasks' doesn't answer" in capsys.readouterr().out


def test_schedule_prune(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = app_with_table(tmp_path, Tasks, MoreTasks)
    assert app.console.run(["schedule:run"]) == 0  # records the rows of the tasks in the code
    capsys.readouterr()
    assert app.console.run(["schedule:prune"]) == 0
    assert capsys.readouterr().out == "Nothing to prune: every row belongs to a task that exists.\n"

    removed_task(app)
    assert app.console.run(["schedule:prune"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Rows of tasks that no longer exist:",
        "  0 9 * * 1      send_newsletter",
        "Deleted: 1.",
    ]
    store = app.resolve(Scheduler).store
    assert store is not None and len(store.states()) == 4  # the ones in the code stay


def test_schedule_prune_in_production_asks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = app_with_table(tmp_path, APP_ENV="production")
    removed_task(app)
    capsys.readouterr()
    assert app.console.run(["schedule:prune"]) == 1  # no terminal: it can't ask
    assert capsys.readouterr().out.endswith("use --force to go ahead.\nNothing deleted.\n")
    assert app.console.run(["schedule:prune", "--force"]) == 0
    assert capsys.readouterr().out.endswith("Deleted: 1.\n")


def test_schedule_prune_without_table(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert app_with().console.run(["schedule:prune"]) == 0
    assert "without the database" in capsys.readouterr().out
    app = Application(
        providers=[DatabaseProvider, ScheduleProvider],
        config=Config({"DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}"}),
    )
    assert app.console.run(["schedule:prune"]) == 1
    assert "remige schedule:table" in capsys.readouterr().out
