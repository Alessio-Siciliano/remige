"""Le code: sync, database (con il worker), fake; i job dentro le transazioni."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import (
    Application,
    AsyncResourceError,
    Config,
    ConfigError,
    DatabaseProvider,
    QueueProvider,
    ServiceProvider,
    transactional,
)
from remige.modules.database import AsyncConnection, Connection
from remige.modules.queue import (
    DatabaseQueue,
    FailedJob,
    FakeQueue,
    Queue,
    SyncQueue,
    Worker,
    WorkerOptions,
)

from ...helpers import campi_del_log, righe_del_log
from .sample import (
    LOG,
    ContaUtenti,
    DatoSbagliato,
    FailedRotto,
    Fallisce,
    FallisceAsync,
    Saluta,
    SalutaAsync,
)


@pytest.fixture(autouse=True)
def _log_vuoto() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


def crea_app(tmp_path: Path, driver: str = "database", **extra: str) -> Application:
    tmp_path.mkdir(parents=True, exist_ok=True)
    config = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "QUEUE_DRIVER": driver,
        "MIGRATIONS_PATH": str(tmp_path / "migrations"),
        **extra,
    }
    app = Application(providers=[DatabaseProvider, QueueProvider], config=Config(config))
    with app.scope():
        db = app.resolve(Connection)
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)")
        db.execute("INSERT INTO users (name) VALUES ('Ada'), ('Alan')")
        db.commit()
    return app


@pytest.fixture
def app(tmp_path: Path) -> Application:
    app = crea_app(tmp_path)
    assert app.console.run(["queue:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    return app


def coda(app: Application) -> DatabaseQueue:
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    return queue


class Orologio:
    """Un orologio finto: il worker non aspetta davvero."""

    def __init__(self) -> None:
        self.ora = time.time()  # i job in coda hanno l'ora vera
        self.attese: list[float] = []

    def __call__(self) -> float:
        return self.ora

    def dormi(self, secondi: float) -> None:
        self.attese.append(secondi)
        self.ora += secondi


def worker(app: Application, orologio: Orologio) -> Worker:
    return Worker(app, coda(app), clock=orologio, sleeper=orologio.dormi)


# -- configurazione ----------------------------------------------------------------------------


def test_driver_dalla_configurazione(tmp_path: Path) -> None:
    assert isinstance(crea_app(tmp_path / "a", "sync").resolve(Queue), SyncQueue)
    queue = coda(crea_app(tmp_path / "b", QUEUE_NAME="alta", QUEUE_RETRY_AFTER="30"))
    assert (queue.default_queue, queue.retry_after, queue.table) == ("alta", 30, "jobs")
    with pytest.raises(ConfigError, match="QUEUE_DRIVER 'redis'"):
        Application(providers=[QueueProvider], config=Config({"QUEUE_DRIVER": "redis"}))
    with pytest.raises(ConfigError, match="DatabaseProvider"):
        Application(providers=[QueueProvider], config=Config({"QUEUE_DRIVER": "database"}))


def test_job_non_validi(tmp_path: Path) -> None:
    queue = FakeQueue()
    with pytest.raises(TypeError, match="non è un job"):
        queue.push("non un job")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="negativo"):
        queue.push(Saluta("x"), delay=-1)


# -- sync ------------------------------------------------------------------------------------


def test_sync_esegue_subito_in_uno_scope_suo(tmp_path: Path) -> None:
    app = crea_app(tmp_path, "sync")
    queue = app.resolve(Queue)
    queue.push(Saluta("Ada"))
    with app.scope():
        app.resolve(Queue).push(ContaUtenti("utenti"))
    assert LOG == ["ciao Ada", "utenti: 2"]
    with pytest.raises(AsyncResourceError, match="push_async"):
        queue.push(SalutaAsync("Ada"))


async def test_sync_async(tmp_path: Path) -> None:
    app = crea_app(tmp_path, "sync")
    await app.resolve(Queue).push_async(SalutaAsync("Ada"))
    await app.resolve(Queue).push_async(Saluta("Bob"))
    assert LOG == ["ciao async Ada", "ciao Bob"]


# -- dentro una transazione -----------------------------------------------------------------


class Servizio:
    def __init__(self, db: Connection, queue: Queue) -> None:
        self.db = db
        self.queue = queue

    @transactional(Connection)
    def registra(self, nome: str, fallisci: bool = False) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (nome,))
        self.queue.push(Saluta(nome))
        assert f"ciao {nome}" not in LOG  # dentro la transazione il job aspetta
        if fallisci:
            raise ValueError("rollback")


class ServizioAsync:
    def __init__(self, db: AsyncConnection, queue: Queue) -> None:
        self.db = db
        self.queue = queue

    @transactional(AsyncConnection)
    async def registra(self, nome: str) -> None:
        await self.db.execute("INSERT INTO users (name) VALUES (?)", (nome,))
        await self.queue.push_async(SalutaAsync(nome))
        assert f"ciao async {nome}" not in LOG


def test_nella_transazione_il_job_parte_dopo_il_commit(tmp_path: Path) -> None:
    app = crea_app(tmp_path, "sync")
    with app.scope():
        app.resolve(Servizio).registra("Ada")
    assert LOG == ["ciao Ada"]
    with app.scope(), pytest.raises(ValueError):
        app.resolve(Servizio).registra("Bob", fallisci=True)
    assert LOG == ["ciao Ada"]  # con il rollback il job non è mai partito


async def test_nella_transazione_async(tmp_path: Path) -> None:
    app = crea_app(tmp_path, "sync")
    async with app.scope_async():
        await app.resolve(ServizioAsync).registra("Ada")
    assert LOG == ["ciao async Ada"]


def test_fake_queue_nella_transazione(tmp_path: Path) -> None:
    app = crea_app(tmp_path, "sync")
    with app.override(Queue, FakeQueue()) as fake:
        with app.scope(), pytest.raises(ValueError):
            app.resolve(Servizio).registra("Bob", fallisci=True)
        fake.assert_nothing_pushed()
        with app.scope():
            app.resolve(Servizio).registra("Ada")
    fake.assert_pushed(Saluta, lambda job: job.nome == "Ada", queue="default")
    assert LOG == []


# -- fake ------------------------------------------------------------------------------------


def test_fake_queue_e_le_sue_verifiche() -> None:
    queue = FakeQueue()
    queue.assert_nothing_pushed()
    queue.push(Saluta("Ada"), delay=60)
    queue.push(ContaUtenti("x"))
    assert [item.queue for item in queue.pushed] == ["default", "report"]
    assert queue.pushed[0].delay == 60
    assert queue.jobs(Saluta) == [Saluta("Ada")]
    queue.assert_pushed(Saluta)
    queue.assert_pushed_times(Saluta, 1)
    queue.assert_not_pushed(Fallisce)
    with pytest.raises(AssertionError, match="con la condizione data e sulla coda 'altra'"):
        queue.assert_pushed(Saluta, lambda job: job.nome == "Bob", queue="altra")
    with pytest.raises(AssertionError, match="Nessun job Fallisce in coda."):
        queue.assert_pushed(Fallisce)
    with pytest.raises(AssertionError, match="1 volte invece di 2"):
        queue.assert_pushed_times(Saluta, 2)
    with pytest.raises(AssertionError, match="è stato messo in coda"):
        queue.assert_not_pushed(Saluta)
    with pytest.raises(AssertionError, match="Saluta, ContaUtenti"):
        queue.assert_nothing_pushed()


# -- database e worker ---------------------------------------------------------------------


def test_worker_esegue_i_job_in_ordine_e_per_coda(app: Application) -> None:
    queue = app.resolve(Queue)
    queue.push(Saluta("Ada"))
    queue.push(ContaUtenti("utenti"))  # coda "report"
    queue.push(Saluta("Bob"), queue="report")
    with app.scope():
        assert coda(app).size(app.resolve(Connection)) == 3
        assert coda(app).size(app.resolve(Connection), "report") == 2

    with righe_del_log("remige.queue") as righe:
        eseguiti = worker(app, Orologio()).run(
            WorkerOptions(queues=["report", "default"], stop_when_empty=True)
        )
    assert eseguiti == 3
    assert LOG == ["utenti: 2", "ciao Bob", "ciao Ada"]  # prima la coda "report"
    assert [riga.split(" in 0 ms")[0] for riga in righe] == [
        "DEBUG Job ContaUtenti: in corso",
        "INFO Job ContaUtenti: fatto",
        "DEBUG Job Saluta: in corso",
        "INFO Job Saluta: fatto",
        "DEBUG Job Saluta: in corso",
        "INFO Job Saluta: fatto",
    ]
    with app.scope():
        assert coda(app).size(app.resolve(Connection)) == 0


def test_leggere_e_poi_mettere_in_coda_fuori_da_una_transazione(app: Application) -> None:
    """#44: con SQLite la lettura teneva il file bloccato e il job non si salvava ("database
    is locked" dopo 5 secondi). Succede in un'attività pianificata, un job, un comando."""
    with app.scope():
        assert app.resolve(Connection).table("users").count() == 2  # la connessione dello scope legge
        app.resolve(Queue).push(Saluta("Ada"))  # e la coda scrive con una connessione sua
    with app.scope():  # il job è salvato: lo vede chiunque cominci dopo, come il worker
        assert coda(app).size(app.resolve(Connection)) == 1


def test_job_con_attesa(app: Application) -> None:
    orologio = Orologio()
    app.resolve(Queue).push(Saluta("dopo"), delay=60)
    w = worker(app, orologio)
    assert w.run(WorkerOptions(stop_when_empty=True)) == 0  # non ancora disponibile
    orologio.ora += 61
    assert w.run(WorkerOptions(stop_when_empty=True)) == 1
    assert LOG == ["ciao dopo"]


def test_job_async_nel_worker(app: Application) -> None:
    app.resolve(Queue).push(SalutaAsync("Ada"))
    assert worker(app, Orologio()).run(WorkerOptions(stop_when_empty=True)) == 1
    assert LOG == ["ciao async Ada"]


def test_tentativi_backoff_e_job_falliti(app: Application) -> None:
    orologio = Orologio()
    app.resolve(Queue).push(Fallisce("rotto"))
    w = worker(app, orologio)

    with righe_del_log("remige.queue") as righe:
        assert w.run(WorkerOptions(stop_when_empty=True)) == 1  # tentativo 1: torna in coda tra 5 s
        assert w.run(WorkerOptions(stop_when_empty=True)) == 0
        orologio.ora += 5
        assert w.run(WorkerOptions(stop_when_empty=True)) == 1  # tentativo 2: tra 30 s
        orologio.ora += 30
        assert w.run(WorkerOptions(stop_when_empty=True)) == 1  # tentativo 3: fallito
    problemi = [riga for riga in righe if not riga.startswith("DEBUG")]
    assert problemi == [
        "WARNING Job Fallisce: fallito (tentativo 1 di 3, 0 ms), riprovo tra 5 s: rotto",
        "WARNING Job Fallisce: fallito (tentativo 2 di 3, 0 ms), riprovo tra 30 s: rotto",
        "ERROR Job Fallisce: fallito definitivamente (tentativo 3 di 3, 0 ms): rotto",
    ]
    assert LOG == ["fallito: rotto"]

    with app.scope():
        db = app.resolve(Connection)
        falliti = coda(app).failed(db)
        assert coda(app).size(db) == 0
    assert len(falliti) == 1
    assert falliti[0].name == "Fallisce"
    assert falliti[0].queue == "default"
    assert "RuntimeError: rotto" in falliti[0].exception


def test_ogni_riga_del_worker_ha_i_suoi_campi(app: Application) -> None:
    orologio = Orologio()
    app.resolve(Queue).push(Saluta("Ada"))
    app.resolve(Queue).push(Fallisce("rotto"))
    w = worker(app, orologio)
    with campi_del_log("remige.queue") as campi:
        w.run(WorkerOptions(stop_when_empty=True))
        orologio.ora += 5
        w.run(WorkerOptions(stop_when_empty=True))
        orologio.ora += 30
        w.run(WorkerOptions(stop_when_empty=True))

    saluta = {"remige.job.name": "Saluta", "remige.job.id": 1, "remige.job.queue": "default"}
    fallisce = {"remige.job.name": "Fallisce", "remige.job.id": 2, "remige.job.queue": "default"}
    durata = {"remige.job.duration_ms": 0}
    assert campi == [
        {"event.name": "remige.job.started", **saluta, "remige.job.attempt": 1},
        {"event.name": "remige.job.done", **saluta, "remige.job.attempt": 1, **durata},
        {"event.name": "remige.job.started", **fallisce, "remige.job.attempt": 1},
        {
            "event.name": "remige.job.retry",
            **fallisce,
            "remige.job.attempt": 1,
            "remige.job.max_tries": 3,
            **durata,
            "remige.job.retry_in_s": 5,
        },
        {"event.name": "remige.job.started", **fallisce, "remige.job.attempt": 2},
        {
            "event.name": "remige.job.retry",
            **fallisce,
            "remige.job.attempt": 2,
            "remige.job.max_tries": 3,
            **durata,
            "remige.job.retry_in_s": 30,
        },
        {"event.name": "remige.job.started", **fallisce, "remige.job.attempt": 3},
        {
            "event.name": "remige.job.failed",
            **fallisce,
            "remige.job.attempt": 3,
            "remige.job.max_tries": 3,
            **durata,
        },
    ]


def test_should_retry_false_fallisce_subito(app: Application) -> None:
    app.resolve(Queue).push(DatoSbagliato("x"))
    with righe_del_log("remige.queue") as righe:
        assert worker(app, Orologio()).run(WorkerOptions(stop_when_empty=True)) == 1
    # al primo di 3 tentativi, senza riprovare
    assert righe[-1] == (
        "ERROR Job DatoSbagliato: fallito definitivamente (tentativo 1 di 3, 0 ms): valore non valido: x"
    )
    assert LOG == ["fallito subito: valore non valido: x"]
    with app.scope():
        assert len(coda(app).failed(app.resolve(Connection))) == 1


def test_failed_async_e_failed_che_fallisce(app: Application, caplog: pytest.LogCaptureFixture) -> None:
    app.resolve(Queue).push(FallisceAsync())
    app.resolve(Queue).push(FailedRotto())
    assert worker(app, Orologio()).run(WorkerOptions(stop_when_empty=True)) == 2
    assert LOG == ["fallito async: async rotto"]
    assert "Job FailedRotto: errore in failed()" in caplog.text
    [record] = [r for r in caplog.records if r.getMessage() == "Job FailedRotto: errore in failed()"]
    assert record.__dict__["event.name"] == "remige.job.failed_hook_error"
    assert record.__dict__["remige.job.name"] == "FailedRotto"


def test_job_illeggibile_va_tra_i_falliti(app: Application) -> None:
    with app.scope():
        db = app.resolve(Connection)
        for payload in [
            '{"rotto"',
            '{"__remige__":"dataclass","class":"tests.modules.queue.sample:Indirizzo",'
            '"fields":{"citta":"Roma","cap":"00100"}}',
        ]:
            db.table("jobs").insert(
                {"queue": "default", "payload": payload, "attempts": 0, "available_at": 0, "created_at": 0}
            )
        db.commit()
    with righe_del_log("remige.queue") as righe, campi_del_log("remige.queue") as campi:
        assert worker(app, Orologio()).run(WorkerOptions(stop_when_empty=True)) == 2
    assert campi == [
        {"event.name": "remige.job.unreadable", "remige.job.id": 1, "remige.job.queue": "default"},
        {"event.name": "remige.job.unreadable", "remige.job.id": 2, "remige.job.queue": "default"},
    ]
    assert [riga.split(": ")[:2] for riga in righe] == [
        ["ERROR Job #1", "illeggibile"],
        ["ERROR Job #2", "illeggibile"],
    ]
    with app.scope():
        falliti = coda(app).failed(app.resolve(Connection))
    assert [job.name for job in falliti] == ["?", "Indirizzo"]
    assert "non è un Job" in falliti[1].exception


def test_un_job_preso_da_un_worker_caduto_torna_disponibile(app: Application) -> None:
    adesso = int(time.time())
    app.resolve(Queue).push(Saluta("Ada"))
    with app.scope():
        db = app.resolve(Connection)
        preso = coda(app).reserve(db, ["default"], adesso)
        assert preso is not None and preso.attempts == 1
        assert coda(app).reserve(db, ["default"], adesso + 10) is None  # ancora "in lavorazione"
        di_nuovo = coda(app).reserve(db, ["default"], adesso + 90)  # retry_after passato
        assert di_nuovo is not None and di_nuovo.attempts == 2


def test_opzioni_del_worker(app: Application) -> None:
    queue = app.resolve(Queue)
    for nome in ("a", "b", "c"):
        queue.push(Saluta(nome))
    orologio = Orologio()
    assert worker(app, orologio).run(WorkerOptions(max_jobs=2)) == 2

    w = worker(app, orologio)
    w.stop()
    assert w.run(WorkerOptions()) == 0  # fermato prima di iniziare

    assert worker(app, orologio).run(WorkerOptions(max_time=0.5, sleep=1)) == 1  # poi il tempo scade
    assert LOG == ["ciao a", "ciao b", "ciao c"]
    assert orologio.attese == [1]


def test_retry_forget_flush(app: Application) -> None:
    queue = app.resolve(Queue)
    for _ in range(3):
        queue.push(FailedRotto())
    worker(app, Orologio()).run(WorkerOptions(stop_when_empty=True))
    with app.scope():
        db = app.resolve(Connection)
        dbq = coda(app)
        ids = [job.id for job in dbq.failed(db)]
        assert dbq.retry(db, [ids[0]]) == 1
        assert dbq.size(db) == 1
        assert dbq.forget(db, ids[1]) is True
        assert dbq.forget(db, 999) is False
        assert dbq.flush(db) == 1
        assert dbq.failed(db) == []
        assert dbq.retry(db) == 0


def test_nome_di_un_job_fallito() -> None:
    assert FailedJob(1, "q", "non json", "", 0).name == "?"
    assert FailedJob(1, "q", "[1, 2]", "", 0).name == "?"
    assert FailedJob(1, "q", '{"class": "a.b:Job"}', "", 0).name == "Job"


def test_la_coda_si_chiede_in_un_provider(tmp_path: Path) -> None:
    class AppProvider(ServiceProvider):
        def boot(self) -> None:
            self.app.resolve(Queue).push(Saluta("dal provider"))

    Application(providers=[QueueProvider, AppProvider], config=Config({"QUEUE_DRIVER": "sync"}))
    assert LOG == ["ciao dal provider"]


async def test_push_async_sulle_code_che_salvano(app: Application) -> None:
    await app.resolve(Queue).push_async(Saluta("Ada"))
    fake = FakeQueue()
    await fake.push_async(Saluta("Bob"))
    assert fake.jobs(Saluta) == [Saluta("Bob")]
    with app.scope():
        assert coda(app).size(app.resolve(Connection)) == 1


def test_un_comando_della_coda_deve_implementare_run(app: Application) -> None:
    import argparse

    from remige.modules.queue.commands import _DatabaseQueueCommand

    with pytest.raises(NotImplementedError, match="run"):
        _DatabaseQueueCommand(app.resolve(Queue)).run(coda(app), argparse.Namespace())
