"""Eventi e listener: dispatch, after_commit, listener in coda, famiglie di eventi, FakeEvents."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from remige import (
    Application,
    AsyncResourceError,
    Config,
    DatabaseProvider,
    EventsProvider,
    QueueProvider,
    ServiceProvider,
    transactional,
)
from remige.modules.database import AsyncConnection, Connection
from remige.modules.events import CallQueuedListener, Events, FakeEvents
from remige.modules.queue import FakeQueue, Queue, Worker, WorkerOptions

from ...helpers import righe_del_log
from ..queue.sample import (
    LOG,
    Audit,
    EventoUtente,
    InCoda,
    InCodaAsync,
    InCodaSemplice,
    MandaMail,
    MandaMailAsync,
    ScriviStatistica,
    UtenteEliminato,
    UtenteRegistrato,
)


@pytest.fixture(autouse=True)
def _log_vuoto() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


class EventiProvider(ServiceProvider):
    listen = {
        UtenteRegistrato: [ScriviStatistica, MandaMail],
        EventoUtente: Audit,  # un listener solo, anche senza lista
    }


def crea_app(tmp_path: Path, *providers: type[ServiceProvider], **config: str) -> Application:
    impostazioni = {"DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}", "QUEUE_DRIVER": "sync", **config}
    app = Application(
        providers=[DatabaseProvider, EventsProvider, QueueProvider, *providers], config=Config(impostazioni)
    )
    with app.scope():
        db = app.resolve(Connection)
        db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, email TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS stats (id INTEGER PRIMARY KEY, nome TEXT)")
        db.commit()
    return app


class Registrazione:
    def __init__(self, db: Connection, events: Events) -> None:
        self.db = db
        self.events = events

    @transactional(Connection)
    def registra(self, email: str, fallisci: bool = False) -> int:
        utente_id = int(self.db.table("users").insert_get_id({"email": email}))
        self.events.dispatch(UtenteRegistrato(utente_id, email))
        assert f"mail a {email}" not in LOG  # after_commit: la mail aspetta il commit
        if fallisci:
            raise ValueError("rollback")
        return utente_id


def test_dispatch_esegue_i_listener_in_ordine(tmp_path: Path) -> None:
    app = crea_app(tmp_path, EventiProvider)
    with app.scope():
        app.resolve(Events).dispatch(UtenteRegistrato(1, "ada@example.com"))
    assert LOG == ["statistica 1", "mail a ada@example.com", "audit UtenteRegistrato"]
    LOG.clear()
    with app.scope():
        app.resolve(Events).dispatch(UtenteEliminato(1))  # solo il listener della famiglia
    assert LOG == ["audit UtenteEliminato"]


def test_after_commit_e_rollback(tmp_path: Path) -> None:
    app = crea_app(tmp_path, EventiProvider)
    with app.scope():
        app.resolve(Registrazione).registra("ada@example.com")
    assert LOG == ["statistica 1", "audit UtenteRegistrato", "mail a ada@example.com"]

    LOG.clear()
    with app.scope(), pytest.raises(ValueError):
        app.resolve(Registrazione).registra("bob@example.com", fallisci=True)
    # la statistica era nella transazione: annullata; la mail non è mai partita
    assert LOG == ["statistica 2", "audit UtenteRegistrato"]
    with app.scope():
        db = app.resolve(Connection)
        assert db.table("users").pluck("email") == ["ada@example.com"]
        assert db.table("stats").pluck("nome") == ["registrato 1"]


def test_listener_a_funzione_e_fuori_da_uno_scope(tmp_path: Path) -> None:
    app = crea_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UtenteEliminato, lambda evento: LOG.append(f"funzione {evento.utente_id}"))
    events.listen(UtenteEliminato, Audit)
    events.listen(UtenteEliminato, Audit)  # due volte: conta una
    events.dispatch(UtenteEliminato(5))  # senza scope: il container crea i listener lo stesso
    assert LOG == ["funzione 5", "audit UtenteEliminato"]
    events.listen(UtenteRegistrato, MandaMail)
    with app.scope():  # after_commit fuori da una transazione: subito
        events.dispatch(UtenteRegistrato(6, "eva@example.com"))
    assert LOG[-1] == "mail a eva@example.com"


def test_listener_async(tmp_path: Path) -> None:
    app = crea_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UtenteRegistrato, MandaMailAsync)
    with pytest.raises(AsyncResourceError, match="dispatch_async"):
        events.dispatch(UtenteRegistrato(1, "ada@example.com"))


class RegistrazioneAsync:
    def __init__(self, db: AsyncConnection, events: Events) -> None:
        self.db = db
        self.events = events

    @transactional(AsyncConnection)
    async def registra(self, email: str) -> None:
        await self.db.execute("INSERT INTO users (email) VALUES (?)", (email,))
        await self.events.dispatch_async(UtenteRegistrato(1, email))
        assert LOG == ["audit UtenteRegistrato"]


async def test_dispatch_async_e_after_commit_async(tmp_path: Path) -> None:
    app = crea_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UtenteRegistrato, Audit)
    events.listen(UtenteRegistrato, MandaMailAsync)
    async with app.scope_async():
        await app.resolve(RegistrazioneAsync).registra("ada@example.com")
    assert LOG == ["audit UtenteRegistrato", "mail async a ada@example.com"]

    LOG.clear()
    await events.dispatch_async(UtenteRegistrato(2, "bob@example.com"))  # fuori da transazioni: subito
    assert LOG == ["audit UtenteRegistrato", "mail async a bob@example.com"]


def test_un_azione_async_dopo_un_commit_sincrono_e_un_errore(tmp_path: Path) -> None:
    app = crea_app(tmp_path)

    async def azione() -> None:  # pragma: no cover - non parte mai
        LOG.append("mai")

    class Servizio:
        def __init__(self, db: Connection) -> None:
            self.db = db

        @transactional(Connection)
        def lavora(self) -> None:
            from remige import get_active_scope

            get_active_scope().after_commit(azione)

    with app.scope(), pytest.raises(AsyncResourceError, match="async def"):
        app.resolve(Servizio).lavora()
    assert LOG == []


def test_listener_in_coda(tmp_path: Path) -> None:
    app = crea_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UtenteRegistrato, InCoda)
    with app.override(Queue, FakeQueue()) as queue:
        events.dispatch(UtenteRegistrato(1, "ada@example.com"))
    job = queue.jobs(CallQueuedListener)[0]
    assert queue.pushed[0].queue == "mail"
    assert job.listener == "tests.modules.queue.sample:InCoda"
    assert job.event == UtenteRegistrato(1, "ada@example.com")
    assert (job.max_tries(), job.retry_delay(1), job.description()) == (2, 7, "InCoda (UtenteRegistrato)")
    assert LOG == []

    # con QUEUE_DRIVER=sync gira subito, passando dalla coda
    events.dispatch(UtenteRegistrato(2, "bob@example.com"))
    assert LOG == ["in coda bob@example.com"]


async def test_listener_in_coda_con_dispatch_async(tmp_path: Path) -> None:
    app = crea_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UtenteRegistrato, InCoda)
    await events.dispatch_async(UtenteRegistrato(3, "eva@example.com"))
    assert LOG == ["in coda eva@example.com"]


def test_listener_in_coda_nel_worker(tmp_path: Path) -> None:
    app = crea_app(tmp_path, QUEUE_DRIVER="database", MIGRATIONS_PATH=str(tmp_path / "migrations"))
    assert app.console.run(["queue:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    events = app.resolve(Events)
    for listener in (InCoda, InCodaAsync, InCodaSemplice):
        events.listen(UtenteRegistrato, listener)
    events.dispatch(UtenteRegistrato(1, "ada@example.com"))

    queue = app.resolve(Queue)
    worker = Worker(app, queue)  # type: ignore[arg-type]
    with righe_del_log("remige.queue") as righe:
        assert worker.run(WorkerOptions(queues=["mail", "default"], stop_when_empty=True)) == 3
    assert LOG == ["in coda ada@example.com", "in coda async fallito: listener async rotto"]
    assert any(riga.startswith("ERROR Job InCodaSemplice (UtenteRegistrato): fallito") for riga in righe)


def test_errori_di_collegamento(tmp_path: Path) -> None:
    app = crea_app(tmp_path)
    events = app.resolve(Events)
    with pytest.raises(TypeError, match="classe dell'evento"):
        events.listen(UtenteRegistrato(1, "x"), Audit)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="metodo handle"):
        events.listen(UtenteRegistrato, int)
    with pytest.raises(TypeError, match="non 42"):
        events.listen(UtenteRegistrato, 42)  # type: ignore[arg-type]

    class ListenSbagliato(ServiceProvider):
        listen = [UtenteRegistrato]

    with pytest.raises(TypeError, match="dizionario"):
        crea_app(tmp_path / "b", ListenSbagliato)


def test_listener_in_coda_senza_coda_o_a_funzione(tmp_path: Path) -> None:
    app = Application(providers=[EventsProvider], config=Config({}))
    events = app.resolve(Events)
    events.listen(UtenteRegistrato, InCoda)
    with pytest.raises(TypeError, match="QueueProvider"):
        events.dispatch(UtenteRegistrato(1, "x"))

    def funzione(evento: object) -> None:  # pragma: no cover - non parte mai
        pass

    funzione.queued = True  # type: ignore[attr-defined]
    with pytest.raises(TypeError, match="Solo un listener a classe"):
        events._queue(funzione, UtenteRegistrato(1, "x"))


def test_provider_registrati_dopo_l_avvio(tmp_path: Path) -> None:
    app = crea_app(tmp_path)
    events = app.resolve(Events)
    assert events.listeners() == {}
    app.register_provider(EventiProvider)
    assert events.listeners()[UtenteRegistrato] == [ScriviStatistica, MandaMail]
    assert events.listeners_for(UtenteEliminato) == [Audit]


def test_fake_events(tmp_path: Path) -> None:
    app = crea_app(tmp_path, EventiProvider)
    with app.override(Events, FakeEvents()) as events:
        with app.scope():
            app.resolve(Registrazione).registra("ada@example.com")
    assert LOG == []  # nessun listener eseguito
    events.assert_dispatched(UtenteRegistrato)
    events.assert_dispatched(UtenteRegistrato, lambda e: e.email == "ada@example.com")
    events.assert_dispatched(EventoUtente)
    events.assert_dispatched_times(UtenteRegistrato, 1)
    events.assert_not_dispatched(UtenteEliminato)
    assert events.listeners() == {} and events.listeners_for(UtenteRegistrato) == []
    with pytest.raises(AssertionError, match="con la condizione data"):
        events.assert_dispatched(UtenteRegistrato, lambda e: e.email == "bob@example.com")
    with pytest.raises(AssertionError, match="Nessun evento UtenteEliminato lanciato."):
        events.assert_dispatched(UtenteEliminato)
    with pytest.raises(AssertionError, match="1 volte invece di 2"):
        events.assert_dispatched_times(UtenteRegistrato, 2)
    with pytest.raises(AssertionError, match="è stato lanciato"):
        events.assert_not_dispatched(UtenteRegistrato)
    with pytest.raises(AssertionError, match="UtenteRegistrato"):
        events.assert_nothing_dispatched()
    FakeEvents().assert_nothing_dispatched()


async def test_fake_events_async() -> None:
    events = FakeEvents()
    await events.dispatch_async(UtenteEliminato(1))
    assert events.events(UtenteEliminato) == [UtenteEliminato(1)]


def test_un_listener_su_evento_e_famiglia_parte_una_volta(tmp_path: Path) -> None:
    app = crea_app(tmp_path)
    events = app.resolve(Events)
    events.listen(UtenteEliminato, Audit)
    events.listen(EventoUtente, Audit)
    assert events.listeners_for(UtenteEliminato) == [Audit]
