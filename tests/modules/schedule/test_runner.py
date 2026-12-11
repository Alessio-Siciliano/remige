"""Lo scheduler che esegue: attività del minuto, errori, lucchetti nel database, schedule:work."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, DatabaseProvider, ScheduleProvider, ServiceProvider
from remige.exceptions import ConfigError
from remige.modules.database import Database
from remige.modules.schedule import Schedule, ScheduleLocks, Scheduler, ScheduleWorker

from ..queue.sample import LOG

LUNEDI_8 = datetime(2026, 12, 14, 8, 0)


@pytest.fixture(autouse=True)
def _log_vuoto() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


def scrivi(testo: str) -> None:
    LOG.append(testo)


def rompi() -> None:
    raise RuntimeError("servizio giù")


def scheduler(schedule: Schedule, locks: ScheduleLocks | None = None) -> tuple[Scheduler, list[str]]:
    righe: list[str] = []
    return Scheduler(Application(), schedule, locks, output=righe.append, clock=lambda: LUNEDI_8), righe


def test_esegue_le_attivita_del_minuto_e_un_errore_non_ferma_le_altre() -> None:
    schedule = Schedule()
    schedule.call(lambda: scrivi("prima")).daily_at("08:00")
    schedule.call(rompi).every_minute().name("si rompe")
    schedule.call(lambda: scrivi("non è l'ora")).daily_at("09:00")
    schedule.call(lambda: scrivi("ultima")).every_minute()
    runner, righe = scheduler(schedule)

    risultati = runner.run()

    assert LOG == ["prima", "ultima"]
    assert [r.status for r in risultati] == ["fatto", "fallito", "fatto"]
    assert risultati[1].detail == "servizio giù"
    assert righe[0] == f"2026-12-14 08:00:00  {'<lambda>':<40} in corso"
    assert righe[3].startswith(f"2026-12-14 08:00:00  {'si rompe':<40} FALLITA (")
    assert righe[3].endswith("): servizio giù")


def test_il_minuto_e_quello_indicato_senza_secondi() -> None:
    schedule = Schedule()
    schedule.call(lambda: scrivi("alle 9")).daily_at("09:00")
    runner, _ = scheduler(schedule)
    assert runner.run(LUNEDI_8.replace(hour=9, second=59)) and LOG == ["alle 9"]


def test_senza_database_without_overlapping_si_ferma() -> None:
    schedule = Schedule()
    schedule.call(lambda: None).name("backup").without_overlapping()
    runner, _ = scheduler(schedule)
    with pytest.raises(ConfigError, match="'backup' usa without_overlapping\\(\\).*schedule:table"):
        runner.run()


def test_il_provider_lo_dice_all_avvio() -> None:
    class Attivita(ServiceProvider):
        def schedule(self, schedule: Schedule) -> None:
            schedule.call(lambda: None).without_overlapping()

    with pytest.raises(ConfigError, match="vuole il database"):
        Application(providers=[ScheduleProvider, Attivita])


# -- con il database ----------------------------------------------------------------------------


@pytest.fixture
def app(tmp_path: Path) -> Application:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'app.sqlite3'}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "SCHEDULE_TABLE": "lucchetti",
        }
    )
    app = Application(providers=[DatabaseProvider, ScheduleProvider], config=config)
    assert app.console.run(["schedule:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    return app


def locks(app: Application) -> ScheduleLocks:
    return ScheduleLocks(app.resolve(Database), "lucchetti")


def test_i_lucchetti(app: Application) -> None:
    mio, altro = locks(app), locks(app)
    assert mio.owner != altro.owner
    assert mio.acquire("backup", 60, now=1000)
    assert not altro.acquire("backup", 60, now=1030)
    altro.release("backup")  # non è suo: resta
    assert not mio.acquire("backup", 60, now=1030)
    mio.release("backup")
    assert altro.acquire("backup", 60, now=1031)
    assert mio.acquire("backup", 60, now=1091)  # scaduto: chi l'ha preso si è fermato


def test_la_tabella_mancante_si_spiega(tmp_path: Path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'vuoto.sqlite3'}")
    with pytest.raises(Exception, match="La tabella 'schedule_locks' esiste\\? .*remige schedule:table"):
        ScheduleLocks(database).acquire("backup", 60)
    schedule = Schedule()
    schedule.call(lambda: scrivi("mai")).every_minute().without_overlapping()
    runner, righe = scheduler(schedule, ScheduleLocks(database))
    assert [r.status for r in runner.run()] == ["fallito"] and LOG == []
    assert "remige schedule:table" in righe[0]


class Ora:
    """L'orologio dei server di prova: lo si sposta a mano."""

    def __init__(self) -> None:
        self.adesso = LUNEDI_8

    def __call__(self) -> datetime:
        return self.adesso


def server(app: Application, schedule: Schedule, ora: Ora) -> tuple[Scheduler, list[str]]:
    """Una copia dell'applicazione: il suo scheduler, con i suoi lucchetti, sullo stesso database."""
    righe: list[str] = []
    return Scheduler(app, schedule, locks(app), output=righe.append, clock=ora), righe


def test_without_overlapping_un_giro_alla_volta(app: Application) -> None:
    ora = Ora()
    schedule = Schedule()
    task = schedule.call(lambda: scrivi("sincronizza")).every_minute().without_overlapping(10)
    runner, righe = server(app, schedule, ora)
    assert [r.status for r in runner.run(LUNEDI_8)] == ["fatto"]

    ora.adesso = LUNEDI_8.replace(second=30)  # rilanciata nello stesso minuto: già fatta
    risultati = runner.run(LUNEDI_8)
    assert [(r.status, r.detail) for r in risultati] == [
        ("saltato", "già in corso, o già fatta in questo minuto")
    ]
    assert righe[-1].endswith("saltata (già in corso, o già fatta in questo minuto)")

    ora.adesso = LUNEDI_8 + timedelta(minutes=1)  # il minuto dopo riparte
    assert [r.status for r in runner.run(ora.adesso)] == ["fatto"]

    # un altro processo la sta ancora eseguendo
    ora.adesso = LUNEDI_8 + timedelta(minutes=2)
    assert locks(app).acquire(f"{task.key}:in-corso", 600, now=int(ora.adesso.timestamp()))
    assert [r.status for r in runner.run(ora.adesso)] == ["saltato"]
    assert LOG == ["sincronizza", "sincronizza"]


def test_without_overlapping_anche_se_fallisce(app: Application) -> None:
    ora = Ora()
    schedule = Schedule()
    schedule.call(rompi).every_minute().without_overlapping()
    runner, _ = server(app, schedule, ora)
    assert [r.status for r in runner.run(LUNEDI_8)] == ["fallito"]
    ora.adesso = LUNEDI_8 + timedelta(minutes=1)
    assert [r.status for r in runner.run(ora.adesso)] == ["fallito"]  # non "saltato": il lucchetto è libero


def test_without_overlapping_con_tre_server(app: Application) -> None:
    ora = Ora()

    def tre_server() -> list[str]:
        stati = []
        for _ in range(3):  # tre copie dell'applicazione, ognuna con i suoi lucchetti
            schedule = Schedule()
            schedule.call(lambda: scrivi("backup")).every_minute().without_overlapping()
            runner, _ = server(app, schedule, ora)
            stati += [r.status for r in runner.run(ora.adesso)]
            ora.adesso += timedelta(seconds=5)  # gli altri arrivano dopo che la prima ha finito
        return stati

    assert tre_server() == ["fatto", "saltato", "saltato"]
    ora.adesso = LUNEDI_8 + timedelta(minutes=1)  # il minuto dopo si ricomincia
    assert tre_server() == ["fatto", "saltato", "saltato"]
    assert LOG == ["backup", "backup"]


DURANTE: list[tuple[str, str]] = []


def sincronizzazione_lunga() -> None:
    """Mentre gira sul server 1, gli altri server (e lo stesso server) provano a rifarla."""
    if DURANTE:  # se il lucchetto non tenesse, ripartirebbe qui dentro: il test lo vede
        DURANTE.append(("rieseguita!", ""))
        return
    LOG.append("sincronizzo")
    for nome, minuti in (
        ("server 2, stesso minuto", 0),
        ("server 3, minuto dopo", 1),
        ("server 1, minuto dopo", 2),
    ):
        ORA.adesso = LUNEDI_8 + timedelta(minutes=minuti, seconds=30)
        runner, _ = server(APP[0], sincronizza(), ORA)
        DURANTE.extend((nome, r.status) for r in runner.run(ORA.adesso.replace(second=0)))


def sincronizza() -> Schedule:
    """Lo schedule di ogni server: lo stesso codice, quindi la stessa attività."""
    schedule = Schedule()
    schedule.call(sincronizzazione_lunga).every_minute().without_overlapping()
    return schedule


ORA = Ora()
APP: list[Application] = []


def test_without_overlapping_mai_e_ovunque(app: Application) -> None:
    APP[:] = [app]
    DURANTE.clear()
    ORA.adesso = LUNEDI_8
    assert sincronizza().tasks[0].key == sincronizza().tasks[0].key  # uguale su ogni server

    runner, _ = server(app, sincronizza(), ORA)
    assert [r.status for r in runner.run(LUNEDI_8)] == ["fatto"]

    # mentre durava (fino alle 08:02:30), nessuno l'ha rifatta: né altri server né lo stesso
    assert DURANTE == [
        ("server 2, stesso minuto", "saltato"),
        ("server 3, minuto dopo", "saltato"),
        ("server 1, minuto dopo", "saltato"),
    ]
    assert LOG == ["sincronizzo"]

    # finita dopo la fine del suo minuto: il lucchetto è libero, al minuto dopo riparte
    DURANTE.clear()
    ORA.adesso = LUNEDI_8 + timedelta(minutes=3)
    runner, _ = server(app, sincronizza(), ORA)
    DURANTE.append(("server 2", ""))  # così dentro non prova a rilanciarla
    assert [r.status for r in runner.run(ORA.adesso)] == ["fatto"]


def test_tenuto_fino_alla_fine_del_minuto_o_liberato(app: Application) -> None:
    mio, altro = locks(app), locks(app)
    assert mio.acquire("backup", 600, now=1000)
    mio.release("backup", keep_until=1059, now=1010)  # finita presto: resta fino a fine minuto
    assert not altro.acquire("backup", 600, now=1058)
    assert altro.acquire("backup", 600, now=1059)
    altro.release("backup", keep_until=1059, now=1200)  # finita dopo la fine del minuto: liberato
    assert mio.acquire("backup", 600, now=1200)


def test_lo_scheduler_del_container_usa_i_lucchetti(app: Application) -> None:
    runner = app.resolve(Scheduler)
    assert isinstance(runner.locks, ScheduleLocks) and runner.locks.table == "lucchetti"
    assert app.resolve(Scheduler) is runner
    assert Application(providers=[ScheduleProvider]).resolve(Scheduler).locks is None


# -- schedule:work ------------------------------------------------------------------------------


class Orologio:
    def __init__(self, adesso: datetime) -> None:
        self.adesso = adesso
        self.attese: list[float] = []

    def __call__(self) -> datetime:
        return self.adesso

    def dormi(self, secondi: float) -> None:
        self.attese.append(secondi)
        self.adesso += timedelta(seconds=secondi)


def test_schedule_work_lancia_ogni_minuto_in_un_thread() -> None:
    minuti: list[tuple[datetime, str]] = []
    schedule = Schedule()
    runner, _ = scheduler(schedule)

    def segna(now: datetime | None = None) -> list[Any]:
        assert now is not None
        minuti.append((now, threading.current_thread().name))
        return []

    runner.run = segna  # type: ignore[method-assign]
    orologio = Orologio(LUNEDI_8.replace(second=58, microsecond=500_000))

    assert ScheduleWorker(runner, clock=orologio, sleeper=orologio.dormi).run(max_minutes=2) == 2

    assert minuti == [
        (LUNEDI_8 + timedelta(minutes=1), "remige-schedule"),
        (LUNEDI_8 + timedelta(minutes=2), "remige-schedule"),
    ]
    assert orologio.attese[:2] == [1.0, 0.5] and max(orologio.attese) == 1.0


def test_schedule_work_si_ferma_e_aspetta_le_attivita() -> None:
    schedule = Schedule()
    fermo = threading.Event()
    runner, _ = scheduler(schedule)
    worker = ScheduleWorker(runner, clock=lambda: LUNEDI_8)

    def attivita_lenta(now: datetime | None = None) -> list[object]:
        worker.stop()  # arriva SIGTERM mentre l'attività gira
        fermo.wait(0.05)
        LOG.append("finita")
        return []

    runner.run = attivita_lenta  # type: ignore[assignment,method-assign]
    orologio = Orologio(LUNEDI_8.replace(second=59, microsecond=999_000))
    worker.clock, worker.sleeper = orologio, orologio.dormi
    assert worker.run() == 1
    assert LOG == ["finita"]  # run() è tornato solo dopo la fine dell'attività

    worker.stop()
    assert worker.run() == 0
