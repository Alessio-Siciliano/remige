"""Lo scheduler che esegue: attività del minuto, errori, stato e lucchetti nel database, schedule:work."""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, DatabaseProvider, ScheduleProvider, ServiceProvider
from remige.exceptions import ConfigError
from remige.modules.database import Database
from remige.modules.schedule import Schedule, Scheduler, ScheduleStore, ScheduleTableError, ScheduleWorker

from ...helpers import campi_del_log, righe_del_log
from ..queue.sample import LOG

LUNEDI_8 = datetime(2026, 12, 14, 8, 0)


@pytest.fixture(autouse=True)
def _log_vuoto() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


@pytest.fixture
def log() -> Iterator[list[str]]:
    """Le righe che lo scheduler scrive nel log ``remige.schedule``."""
    with righe_del_log("remige.schedule") as righe:
        yield righe


def scrivi(testo: str) -> None:
    LOG.append(testo)


def rompi() -> None:
    raise RuntimeError("servizio giù")


def scheduler(schedule: Schedule, store: ScheduleStore | None = None) -> Scheduler:
    return Scheduler(Application(), schedule, store, clock=lambda: LUNEDI_8)


def test_esegue_le_attivita_del_minuto_e_un_errore_non_ferma_le_altre(log: list[str]) -> None:
    schedule = Schedule()
    schedule.call(lambda: scrivi("prima")).daily_at("08:00")
    schedule.call(rompi).every_minute().name("si rompe")
    schedule.call(lambda: scrivi("non è l'ora")).daily_at("09:00")
    schedule.call(lambda: scrivi("ultima")).every_minute()
    runner = scheduler(schedule)

    risultati = runner.run()

    assert LOG == ["prima", "ultima"]
    assert [r.status for r in risultati] == ["fatto", "fallito", "fatto"]
    assert risultati[1].detail == "servizio giù"
    assert log[:3] == ["DEBUG Attività <lambda>: in corso", log[1], "DEBUG Attività si rompe: in corso"]
    assert re.fullmatch(r"INFO Attività <lambda>: fatta in \d+ ms", log[1])
    assert re.fullmatch(r"ERROR Attività si rompe: fallita \(\d+ ms\): servizio giù", log[3])


def test_ogni_riga_dello_scheduler_ha_i_suoi_campi() -> None:
    schedule = Schedule()
    schedule.call(lambda: scrivi("fatta")).daily_at("08:00").name("report")
    schedule.call(rompi).every_minute().name("si rompe")
    with campi_del_log("remige.schedule") as campi, righe_del_log("remige.schedule") as righe:
        scheduler(schedule).run()
    # una misura sola: il testo e il campo dicono lo stesso tempo
    assert righe[1] == f"INFO Attività report: fatta in {campi[1]['remige.task.duration_ms']} ms"
    assert righe[3].startswith(f"ERROR Attività si rompe: fallita ({campi[3]['remige.task.duration_ms']} ms)")
    report = {"remige.task.name": "report", "remige.task.schedule": "0 8 * * *"}
    rompe = {"remige.task.name": "si rompe", "remige.task.schedule": "* * * * *"}
    assert campi == [
        {"event.name": "remige.task.started", **report},
        {
            "event.name": "remige.task.done",
            **report,
            "remige.task.duration_ms": campi[1]["remige.task.duration_ms"],
        },
        {"event.name": "remige.task.started", **rompe},
        {
            "event.name": "remige.task.failed",
            **rompe,
            "remige.task.duration_ms": campi[3]["remige.task.duration_ms"],
        },
    ]
    assert isinstance(campi[1]["remige.task.duration_ms"], int)


def test_un_attivita_fallita_ha_il_traceback(caplog: pytest.LogCaptureFixture) -> None:
    schedule = Schedule()
    schedule.call(rompi).every_minute().name("si rompe")
    scheduler(schedule).run()
    (record,) = [record for record in caplog.records if record.levelname == "ERROR"]
    assert record.exc_info and str(record.exc_info[1]) == "servizio giù"


def test_il_minuto_e_quello_indicato_senza_secondi() -> None:
    schedule = Schedule()
    schedule.call(lambda: scrivi("alle 9")).daily_at("09:00")
    runner = scheduler(schedule)
    assert runner.run(LUNEDI_8.replace(hour=9, second=59)) and LOG == ["alle 9"]


def test_senza_database_without_overlapping_si_ferma() -> None:
    schedule = Schedule()
    schedule.call(lambda: None).name("backup").without_overlapping()
    runner = scheduler(schedule)
    with pytest.raises(ConfigError, match="(?s)'backup' usa without_overlapping\\(\\).*schedule:table"):
        runner.run()


def test_il_provider_lo_dice_all_avvio() -> None:
    class Attivita(ServiceProvider):
        def schedule(self, schedule: Schedule) -> None:
            schedule.call(lambda: None).without_overlapping()

    with pytest.raises(
        ConfigError, match="tiene il lucchetto nel database, ma il modulo database non è attivo"
    ):
        Application(providers=[ScheduleProvider, Attivita])


# -- con il database ----------------------------------------------------------------------------


@pytest.fixture
def app(tmp_path: Path) -> Application:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'app.sqlite3'}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "SCHEDULE_TABLE": "attivita",
        }
    )
    app = Application(providers=[DatabaseProvider, ScheduleProvider], config=config)
    assert app.console.run(["schedule:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    return app


def store(app: Application) -> ScheduleStore:
    return ScheduleStore(app.resolve(Database), "attivita")


def test_ricorda_lo_stato_di_ogni_attivita(app: Application) -> None:
    schedule = Schedule()
    schedule.call(lambda: scrivi("ok")).every_minute().name("va")
    schedule.call(rompi).every_minute().name("rotta")
    schedule.call(lambda: scrivi("mai")).daily_at("03:00").name("di notte")
    runner = server(app, schedule, Ora())
    assert [r.status for r in runner.run(LUNEDI_8)] == ["fatto", "fallito"]

    minuto = int(LUNEDI_8.timestamp())
    stati = {stato.title: stato for stato in store(app).states().values()}
    assert set(stati) == {"va", "rotta", "di notte"}  # anche quella che non toccava
    va, rotta, notte = stati["va"], stati["rotta"], stati["di notte"]
    assert (va.created_at, va.last_due_at, va.last_run_at) == (minuto, minuto, minuto)
    assert (va.last_status, va.last_error, va.expression) == ("fatta", None, "* * * * *")
    assert va.last_duration_ms is not None and va.last_duration_ms >= 0
    assert (rotta.last_status, rotta.last_error) == ("fallita", "servizio giù")
    assert (notte.created_at, notte.last_due_at, notte.last_run_at, notte.last_status) == (
        minuto,
        None,
        None,
        None,
    )
    assert va.locked_by is None and not va.locked(minuto)  # senza without_overlapping: niente lucchetto


def test_toccava_ma_le_condizioni_no(app: Application) -> None:
    schedule = Schedule()
    schedule.call(lambda: scrivi("mai")).every_minute().when(lambda: False)
    runner = server(app, schedule, Ora())
    assert runner.run(LUNEDI_8) == []
    (stato,) = store(app).states().values()  # è passato di qui: lo scheduler gira
    assert stato.last_due_at == int(LUNEDI_8.timestamp()) and stato.last_run_at is None


def test_la_tabella_mancante(tmp_path: Path, log: list[str], caplog: pytest.LogCaptureFixture) -> None:
    database = Database(f"sqlite:///{tmp_path / 'vuoto.sqlite3'}")
    spiegazione = "La tabella delle attività 'scheduled_tasks' non risponde .*remige schedule:table"
    with pytest.raises(ScheduleTableError, match=spiegazione):
        ScheduleStore(database).acquire("backup", 60, now=1000)

    # senza without_overlapping parte lo stesso: lo stato semplicemente non si salva
    schedule = Schedule()
    schedule.call(lambda: scrivi("parte")).every_minute()
    schedule.call(lambda: scrivi("mai")).every_minute().without_overlapping()
    runner = scheduler(schedule, ScheduleStore(database))
    assert [r.status for r in runner.run()] == ["fatto", "fallito"] and LOG == ["parte"]
    assert log[-1].startswith("ERROR Attività <lambda>: fallita (") and "remige schedule:table" in log[-1]
    assert not caplog.records[-1].exc_info  # una tabella mancante si spiega da sola: niente traceback


def test_un_interruzione_passa_cosi_com_e(tmp_path: Path) -> None:
    tabella = ScheduleStore(Database(f"sqlite:///{tmp_path / 'db.sqlite3'}"))
    with pytest.raises(KeyboardInterrupt), tabella._connection():
        raise KeyboardInterrupt


def test_la_tabella_della_versione_vecchia(tmp_path: Path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'vecchio.sqlite3'}")
    db = database.connect()
    db.execute("CREATE TABLE scheduled_tasks (key VARCHAR(255) PRIMARY KEY, owner VARCHAR(255))")
    db.commit()
    db.close()
    with pytest.raises(ScheduleTableError, match="ed è quella di questa versione\\?"):
        ScheduleStore(database).acquire("backup", 60, now=1000)


class Ora:
    """L'orologio dei server di prova: lo si sposta a mano."""

    def __init__(self) -> None:
        self.adesso = LUNEDI_8

    def __call__(self) -> datetime:
        return self.adesso


def server(app: Application, schedule: Schedule, ora: Ora) -> Scheduler:
    """Una copia dell'applicazione: il suo scheduler, con i suoi lucchetti, sullo stesso database."""
    return Scheduler(app, schedule, store(app), clock=ora)


def test_without_overlapping_un_giro_alla_volta(app: Application, log: list[str]) -> None:
    ora = Ora()
    schedule = Schedule()
    task = schedule.call(lambda: scrivi("sincronizza")).every_minute().without_overlapping(10)
    runner = server(app, schedule, ora)
    assert [r.status for r in runner.run(LUNEDI_8)] == ["fatto"]

    ora.adesso = LUNEDI_8.replace(second=30)  # rilanciata nello stesso minuto: già fatta
    with campi_del_log("remige.schedule") as campi:
        risultati = runner.run(LUNEDI_8)
    assert campi == [
        {
            "event.name": "remige.task.skipped",
            "remige.task.name": "<lambda>",
            "remige.task.schedule": "* * * * *",
            "remige.task.skip_reason": "già in corso, o già fatta in questo minuto",
        }
    ]
    assert [(r.status, r.detail) for r in risultati] == [
        ("saltato", "già in corso, o già fatta in questo minuto")
    ]
    assert log[-1] == "DEBUG Attività <lambda>: saltata: già in corso, o già fatta in questo minuto"

    ora.adesso = LUNEDI_8 + timedelta(minutes=1)  # il minuto dopo riparte
    assert [r.status for r in runner.run(ora.adesso)] == ["fatto"]

    # un altro processo la sta ancora eseguendo
    ora.adesso = LUNEDI_8 + timedelta(minutes=2)
    assert store(app).acquire(task.key, 600, now=int(ora.adesso.timestamp()))
    assert [r.status for r in runner.run(ora.adesso)] == ["saltato"]
    assert LOG == ["sincronizza", "sincronizza"]


def test_without_overlapping_anche_se_fallisce(app: Application) -> None:
    ora = Ora()
    schedule = Schedule()
    schedule.call(rompi).every_minute().without_overlapping()
    runner = server(app, schedule, ora)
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
            runner = server(app, schedule, ora)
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
        runner = server(APP[0], sincronizza(), ORA)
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

    runner = server(app, sincronizza(), ORA)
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
    runner = server(app, sincronizza(), ORA)
    DURANTE.append(("server 2", ""))  # così dentro non prova a rilanciarla
    assert [r.status for r in runner.run(ORA.adesso)] == ["fatto"]


def test_tenuto_fino_alla_fine_del_minuto_o_liberato(app: Application) -> None:
    mio, altro = store(app), store(app)
    assert mio.acquire("backup", 600, now=1000)
    mio.release("backup", keep_until=1059, now=1010)  # finita presto: resta fino a fine minuto
    assert not altro.acquire("backup", 600, now=1058)
    assert altro.acquire("backup", 600, now=1059)
    altro.release("backup", keep_until=1059, now=1200)  # finita dopo la fine del minuto: liberato
    assert mio.acquire("backup", 600, now=1200)


def test_i_lucchetti(app: Application) -> None:
    mio, altro = store(app), store(app)
    assert mio.owner != altro.owner
    assert mio.acquire("backup", 60, now=1000)
    assert not altro.acquire("backup", 60, now=1030)
    altro.release("backup", keep_until=0, now=1030)  # non è suo: resta
    assert not mio.acquire("backup", 60, now=1030)
    mio.release("backup", keep_until=0, now=1030)
    assert altro.acquire("backup", 60, now=1031)
    assert mio.acquire("backup", 60, now=1091)  # scaduto: chi l'ha preso si è fermato
    (stato,) = mio.states().values()
    assert (stato.locked_by, stato.locked_until, stato.locked(1150)) == (mio.owner, 1151, True)


def test_le_righe_delle_attivita_tolte(app: Application) -> None:
    tabella = store(app)
    for chiave in ("resta", "tolta", "tolta-in-corso"):
        tabella.acquire(chiave, 0, now=1000, title=chiave, expression="* * * * *")
    tabella.acquire("tolta-in-corso", 600, now=1000)
    assert [s.key for s in tabella.stale(["resta"], now=1010)] == ["tolta"]  # quella in corso no
    assert [s.key for s in tabella.prune(["resta"], now=1010)] == ["tolta"]
    assert sorted(tabella.states()) == ["resta", "tolta-in-corso"]
    assert tabella.prune(["resta"], now=1010) == []


def test_lo_scheduler_del_container_usa_la_tabella(app: Application) -> None:
    runner = app.resolve(Scheduler)
    assert isinstance(runner.store, ScheduleStore) and runner.store.table == "attivita"
    assert app.resolve(Scheduler) is runner
    assert Application(providers=[ScheduleProvider]).resolve(Scheduler).store is None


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
    runner = scheduler(schedule)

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
    runner = scheduler(schedule)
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
