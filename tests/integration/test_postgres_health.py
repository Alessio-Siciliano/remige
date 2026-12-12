"""I controlli di salute su un PostgreSQL vero: database, coda e scheduler, con il loro SQL."""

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
from remige.modules.health import Health, QueueCheck
from remige.modules.queue import DatabaseQueue, Queue
from remige.modules.schedule import Schedule, Scheduler

from ..modules.queue.sample import Saluta


def niente() -> None:
    pass


class Attivita(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(niente).every_minute().name("ogni minuto")


@pytest.fixture
def app(postgres_url: str, tmp_path: Path) -> Iterator[Application]:
    suffisso = uuid.uuid4().hex[:8]
    config = Config(
        {
            "DATABASE_URL": postgres_url,
            "QUEUE_DRIVER": "database",
            "QUEUE_TABLE": f"jobs_{suffisso}",
            "QUEUE_FAILED_TABLE": f"failed_jobs_{suffisso}",
            "SCHEDULE_TABLE": f"scheduled_tasks_{suffisso}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "MIGRATIONS_TABLE": f"migrations_{suffisso}",
        }
    )
    providers = [DatabaseProvider, QueueProvider, ScheduleProvider, HealthProvider, Attivita]
    app = Application(providers=providers, config=config)
    for comando in (["queue:table"], ["schedule:table"], ["migrate"]):
        assert app.console.run(comando) == 0
    yield app
    assert app.console.run(["migrate:reset", "--force"]) == 0
    with app.scope():
        db = app.resolve(Connection)
        db.execute(f'DROP TABLE IF EXISTS "migrations_{suffisso}"')
        db.commit()


def test_database_coda_e_scheduler(app: Application) -> None:
    app.resolve(Scheduler).run()
    esiti = {c.name: (c.status, c.detail) for c in app.resolve(Health).run().checks}
    assert esiti == {
        "database": ("ok", "risponde (postgresql)"),
        "queue": ("ok", "0 in attesa, nessuno fallito"),
        "scheduler": ("ok", "1 attività in orario"),
    }

    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    queue.push(Saluta("Ada"))
    db = queue.database.connect()
    adesso = int(db.fetch_value(f'SELECT MAX(available_at) FROM "{queue.table}"'))
    db.close()
    assert QueueCheck(queue, 300, clock=lambda: adesso).check().detail == "1 in attesa, nessuno fallito"
    ritardo = QueueCheck(queue, 300, clock=lambda: adesso + 600).check()
    assert ritardo.status == "warn" and "aspetta da 10 min" in ritardo.detail
