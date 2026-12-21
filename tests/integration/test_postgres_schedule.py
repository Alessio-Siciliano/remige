"""The state and the locks of the scheduler on a real PostgreSQL: several servers in the same minute."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, ScheduleProvider
from remige.modules.database import Connection, Database
from remige.modules.schedule import Schedule
from remige.modules.schedule.runner import Scheduler
from remige.modules.schedule.state import ScheduleStore

MINUTE = datetime(2026, 12, 14, 8, 0)


@pytest.fixture
def app(postgres_url: str, tmp_path: Path) -> Iterator[Application]:
    suffix = uuid.uuid4().hex[:8]
    config = Config(
        {
            "DATABASE_URL": postgres_url,
            "SCHEDULE_TABLE": f"scheduled_tasks_{suffix}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "MIGRATIONS_TABLE": f"migrations_{suffix}",
        }
    )
    app = Application(providers=[DatabaseProvider, ScheduleProvider], config=config)
    assert app.console.run(["schedule:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    yield app
    assert app.console.run(["migrate:reset", "--force"]) == 0
    with app.scope():
        db = app.resolve(Connection)
        db.execute(f'DROP TABLE IF EXISTS "migrations_{suffix}"')
        db.commit()


def test_ten_servers_together_only_one_runs_it(app: Application) -> None:
    runs: list[int] = []
    ready = threading.Barrier(10)
    table = app.resolve(Scheduler).store.table  # type: ignore[union-attr]

    def server(number: int) -> None:
        schedule = Schedule()
        schedule.call(lambda: runs.append(number)).every_minute().without_overlapping().name("backup")
        store = ScheduleStore(app.resolve(Database), table)
        scheduler = Scheduler(app, schedule, store, clock=lambda: MINUTE)
        ready.wait()  # they all start at the same instant
        scheduler.run(MINUTE)

    threads = [threading.Thread(target=server, args=(number,)) for number in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(runs) == 1
    (state,) = ScheduleStore(app.resolve(Database), table).states().values()
    assert (state.title, state.last_status, state.last_due_at) == ("backup", "done", int(MINUTE.timestamp()))


def test_without_overlapping_between_two_processes(app: Application) -> None:
    table = app.resolve(Scheduler).store.table  # type: ignore[union-attr]
    inside = threading.Event()
    go = threading.Event()
    statuses: list[str] = []

    def slow() -> None:
        inside.set()
        go.wait(5)

    def server(task: Callable[[], None]) -> None:
        schedule = Schedule()
        schedule.call(task).every_minute().without_overlapping().name("sync")
        store = ScheduleStore(app.resolve(Database), table)
        scheduler = Scheduler(app, schedule, store, clock=lambda: MINUTE)
        statuses.extend(r.status for r in scheduler.run(MINUTE))

    first = threading.Thread(target=server, args=(slow,))
    first.start()
    assert inside.wait(5)
    server(slow)  # the second process, while the first is still at work
    go.set()
    first.join()
    server(slow)  # once the first has finished, in the same minute: already done
    assert statuses == ["skipped", "done", "skipped"]
