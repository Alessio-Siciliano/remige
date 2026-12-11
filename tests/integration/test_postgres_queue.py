"""La coda nel database su un PostgreSQL vero: migrazione, worker, job falliti, due worker insieme."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, EventsProvider, QueueProvider
from remige.modules.database import Connection
from remige.modules.events import Events
from remige.modules.queue import DatabaseQueue, Queue, Worker, WorkerOptions

from ..modules.queue.sample import LOG, FailedRotto, InCoda, Saluta, UtenteRegistrato


@pytest.fixture
def app(postgres_url: str, tmp_path: Path) -> Iterator[Application]:
    suffisso = uuid.uuid4().hex[:8]
    config = Config(
        {
            "DATABASE_URL": postgres_url,
            "QUEUE_DRIVER": "database",
            "QUEUE_TABLE": f"jobs_{suffisso}",
            "QUEUE_FAILED_TABLE": f"failed_jobs_{suffisso}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "MIGRATIONS_TABLE": f"migrations_{suffisso}",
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
        db.execute(f'DROP TABLE IF EXISTS "migrations_{suffisso}"')
        db.commit()


def test_worker_e_job_falliti(app: Application) -> None:
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    queue.push(Saluta("Ada"))
    queue.push(FailedRotto())
    events = app.resolve(Events)
    events.listen(UtenteRegistrato, InCoda)
    events.dispatch(UtenteRegistrato(1, "ada@example.com"))

    worker = Worker(app, queue, output=lambda riga: None)
    assert worker.run(WorkerOptions(queues=["mail", "default"], stop_when_empty=True)) == 3
    assert LOG == ["in coda ada@example.com", "ciao Ada"]
    with app.scope():
        db = app.resolve(Connection)
        falliti = queue.failed(db)
        assert [job.name for job in falliti] == ["FailedRotto"]
        assert queue.retry(db) == 1
        assert queue.size(db) == 1


def test_due_worker_non_prendono_mai_lo_stesso_job(app: Application) -> None:
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    for numero in range(40):
        queue.push(Saluta(str(numero)))

    contati: list[int] = []

    def lavora() -> None:
        worker = Worker(app, queue, output=lambda riga: None)
        contati.append(worker.run(WorkerOptions(stop_when_empty=True)))

    threads = [threading.Thread(target=lavora) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(contati) == 40
    assert sorted(LOG) == sorted(f"ciao {numero}" for numero in range(40))  # ognuno una volta sola
