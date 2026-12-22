"""The health checks on a real PostgreSQL: database, queue and scheduler, with their SQL."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import (
    Application,
    Config,
    DatabaseProvider,
    HealthProvider,
    QueueProvider,
    ScheduleProvider,
    ServiceProvider,
)
from remige.modules.database import Connection
from remige.modules.health import Health
from remige.modules.health.checks import QueueCheck
from remige.modules.queue import Queue
from remige.modules.queue.queues import DatabaseQueue
from remige.modules.schedule import Schedule
from remige.modules.schedule.runner import Scheduler

from ..helpers import TEST_APP_KEY
from ..modules.queue.sample import Greet


def nothing() -> None:
    pass


class Tasks(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(nothing).every_minute().name("every minute")


@pytest.fixture
def app(postgres_url: str, tmp_path: Path) -> Iterator[Application]:
    suffix = uuid.uuid4().hex[:8]
    config = Config(
        {
            "DATABASE_URL": postgres_url,
            "APP_KEY": TEST_APP_KEY,
            "QUEUE_DRIVER": "database",
            "QUEUE_TABLE": f"jobs_{suffix}",
            "QUEUE_FAILED_TABLE": f"failed_jobs_{suffix}",
            "SCHEDULE_TABLE": f"scheduled_tasks_{suffix}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "MIGRATIONS_TABLE": f"migrations_{suffix}",
        }
    )
    providers = [DatabaseProvider, QueueProvider, ScheduleProvider, HealthProvider, Tasks]
    app = Application(providers=providers, config=config)
    for command in (["queue:table"], ["schedule:table"], ["migrate"]):
        assert app.console.run(command) == 0
    yield app
    assert app.console.run(["migrate:reset", "--force"]) == 0
    with app.scope():
        db = app.resolve(Connection)
        db.execute(f'DROP TABLE IF EXISTS "migrations_{suffix}"')
        db.commit()


def test_database_queue_and_scheduler(app: Application) -> None:
    app.resolve(Scheduler).run()
    results = {c.name: (c.status, c.detail) for c in app.resolve(Health).run().checks}
    assert results == {
        "database": ("ok", "answers (postgresql)"),
        "queue": ("ok", "0 waiting, none failed"),
        "scheduler": ("ok", "1 task on time"),
    }

    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    queue.push(Greet("Ada"))
    db = queue.database.connect()
    now = int(db.fetch_value(f'SELECT MAX(available_at) FROM "{queue.table}"'))
    db.close()
    assert QueueCheck(queue, 300, clock=lambda: now).check().detail == "1 waiting, none failed"
    late = QueueCheck(queue, 300, clock=lambda: now + 600).check()
    assert late.status == "warn" and "waiting for 10 min" in late.detail
