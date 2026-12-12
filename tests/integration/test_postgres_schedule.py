"""Lo stato e i lucchetti dello scheduler su un PostgreSQL vero: più server nello stesso minuto."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path

import pytest

from remige import Application, Config, DatabaseProvider, ScheduleProvider
from remige.modules.database import Connection, Database
from remige.modules.schedule import Schedule, Scheduler, ScheduleStore

MINUTO = datetime(2026, 12, 14, 8, 0)


@pytest.fixture
def app(postgres_url: str, tmp_path: Path) -> Iterator[Application]:
    suffisso = uuid.uuid4().hex[:8]
    config = Config(
        {
            "DATABASE_URL": postgres_url,
            "SCHEDULE_TABLE": f"scheduled_tasks_{suffisso}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "MIGRATIONS_TABLE": f"migrations_{suffisso}",
        }
    )
    app = Application(providers=[DatabaseProvider, ScheduleProvider], config=config)
    assert app.console.run(["schedule:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    yield app
    assert app.console.run(["migrate:reset", "--force"]) == 0
    with app.scope():
        db = app.resolve(Connection)
        db.execute(f'DROP TABLE IF EXISTS "migrations_{suffisso}"')
        db.commit()


def test_dieci_server_insieme_la_fa_uno_solo(app: Application) -> None:
    eseguite: list[int] = []
    pronti = threading.Barrier(10)
    tabella = app.resolve(Scheduler).store.table  # type: ignore[union-attr]

    def server(numero: int) -> None:
        schedule = Schedule()
        schedule.call(lambda: eseguite.append(numero)).every_minute().without_overlapping().name("backup")
        store = ScheduleStore(app.resolve(Database), tabella)
        scheduler = Scheduler(app, schedule, store, output=lambda riga: None, clock=lambda: MINUTO)
        pronti.wait()  # partono tutti nello stesso istante
        scheduler.run(MINUTO)

    threads = [threading.Thread(target=server, args=(numero,)) for numero in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(eseguite) == 1
    (stato,) = ScheduleStore(app.resolve(Database), tabella).states().values()
    assert (stato.title, stato.last_status, stato.last_due_at) == ("backup", "fatta", int(MINUTO.timestamp()))


def test_without_overlapping_tra_due_processi(app: Application) -> None:
    tabella = app.resolve(Scheduler).store.table  # type: ignore[union-attr]
    dentro = threading.Event()
    via = threading.Event()
    stati: list[str] = []

    def lenta() -> None:
        dentro.set()
        via.wait(5)

    def server(attivita: Callable[[], None]) -> None:
        schedule = Schedule()
        schedule.call(attivita).every_minute().without_overlapping().name("sincronizza")
        store = ScheduleStore(app.resolve(Database), tabella)
        scheduler = Scheduler(app, schedule, store, output=lambda riga: None, clock=lambda: MINUTO)
        stati.extend(r.status for r in scheduler.run(MINUTO))

    primo = threading.Thread(target=server, args=(lenta,))
    primo.start()
    assert dentro.wait(5)
    server(lenta)  # il secondo processo, mentre il primo è ancora al lavoro
    via.set()
    primo.join()
    server(lenta)  # finito il primo, nello stesso minuto: già fatta
    assert stati == ["saltato", "fatto", "saltato"]
