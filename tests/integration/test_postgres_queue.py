"""The queue in the database on a real PostgreSQL: migration, worker, failed jobs, two workers together."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, EventsProvider, QueueProvider
from remige.modules.database import Connection
from remige.modules.events import Events
from remige.modules.queue import Queue
from remige.modules.queue.queues import DatabaseQueue
from remige.modules.queue.worker import Worker, WorkerOptions

from ..helpers import TEST_APP_KEY
from ..modules.queue.sample import LOG, BrokenFailed, Greet, Queued, UserRegistered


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
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "MIGRATIONS_TABLE": f"migrations_{suffix}",
        }
    )
    app = Application(providers=[DatabaseProvider, EventsProvider, QueueProvider], config=config)
    assert app.console.run(["queue:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    LOG.clear()
    yield app
    LOG.clear()
    assert app.console.run(["migrate:reset", "--force"]) == 0
    with app.scope():
        db = app.resolve(Connection)
        db.execute(f'DROP TABLE IF EXISTS "migrations_{suffix}"')
        db.commit()


def test_worker_and_failed_jobs(app: Application) -> None:
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    queue.push(Greet("Ada"))
    queue.push(BrokenFailed())
    events = app.resolve(Events)
    events.listen(UserRegistered, Queued)
    events.dispatch(UserRegistered(1, "ada@example.com"))

    worker = Worker(app, queue)
    assert worker.run(WorkerOptions(queues=["mail", "default"], stop_when_empty=True)) == 3
    assert LOG == ["queued ada@example.com", "hello Ada"]
    with app.scope():
        db = app.resolve(Connection)
        failed = queue.failed(db)
        assert [job.name for job in failed] == ["BrokenFailed"]
        assert queue.retry(db) == 1
        assert queue.size(db) == 1


def test_two_workers_never_take_the_same_job(app: Application) -> None:
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    for number in range(40):
        queue.push(Greet(str(number)))

    counted: list[int] = []

    def work() -> None:
        worker = Worker(app, queue)
        counted.append(worker.run(WorkerOptions(stop_when_empty=True)))

    threads = [threading.Thread(target=work) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(counted) == 40
    assert sorted(LOG) == sorted(f"hello {number}" for number in range(40))  # each one only once
