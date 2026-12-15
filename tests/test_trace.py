"""Trace id e span id: le righe dello stesso lavoro, legate nel log (W3C Trace Context)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, DatabaseProvider, QueueProvider, _trace, current_trace_id
from remige.asgi import ASGIScope, Message, Receive, RemigeMiddleware, Send
from remige.console import main
from remige.modules.log import configure_logging
from remige.modules.queue import DatabaseQueue, Job, Queue, Worker, WorkerOptions
from remige.modules.schedule import Schedule, Scheduler

from .helpers import senza_configurazione
from .modules.queue.sample import Fallisce, Saluta

TRACEPARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


@pytest.fixture(autouse=True)
def log_come_prima() -> Iterator[None]:
    yield
    configure_logging(Config({}))


class Tracce(list[tuple[str, str, str]]):
    """Le righe del log con il loro trace: ``(messaggio, trace_id, span_id)``."""


@pytest.fixture
def tracce() -> Iterator[Tracce]:
    """Le righe di ``remige`` e dell'applicazione, con il trace che aveva chi le ha scritte."""
    import logging

    righe = Tracce()

    class Raccogli(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            trace = _trace.current()
            righe.append(
                (record.getMessage(), trace.trace_id if trace else "", trace.span_id if trace else "")
            )

    gestore = Raccogli()
    loggers = [logging.getLogger("remige"), logging.getLogger("app")]
    livelli = [logger.level for logger in loggers]
    for logger in loggers:
        logger.addHandler(gestore)
        logger.setLevel(logging.DEBUG)
    yield righe
    for logger, livello in zip(loggers, livelli, strict=True):
        logger.removeHandler(gestore)
        logger.setLevel(livello)


# -- gli id ------------------------------------------------------------------------------------


def test_fuori_da_un_unita_di_lavoro_non_c_e_trace() -> None:
    assert _trace.current() is None


def test_traced_crea_gli_id_e_li_toglie_alla_fine() -> None:
    with _trace.traced() as fuori:
        assert re.fullmatch(r"[0-9a-f]{32}", fuori.trace_id)
        assert re.fullmatch(r"[0-9a-f]{16}", fuori.span_id)
        with _trace.traced(fuori.trace_id) as dentro:  # un pezzo nuovo della stessa storia
            assert _trace.current() == dentro
            assert dentro.trace_id == fuori.trace_id and dentro.span_id != fuori.span_id
        assert _trace.current() == fuori
    assert _trace.current() is None


def test_current_trace_id() -> None:
    assert current_trace_id() is None
    with _trace.traced() as trace:
        assert current_trace_id() == trace.trace_id
    assert current_trace_id() is None


def test_gli_id_non_sono_mai_tutti_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    uscite = iter(["00000000", "0000000a"])
    monkeypatch.setattr("remige._trace.secrets.token_hex", lambda size: next(uscite))
    assert _trace._random_id(4) == "0000000a"


@pytest.mark.parametrize(
    ("intestazione", "trace_id"),
    [
        (TRACEPARENT, "4bf92f3577b34da6a3ce929d0e0e4736"),
        (f" {TRACEPARENT} ", "4bf92f3577b34da6a3ce929d0e0e4736"),
        ("01-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01-altro", "4bf92f3577b34da6a3ce929d0e0e4736"),
        (None, None),
        ("", None),
        ("non è un traceparent", None),
        ("00-4BF92F3577B34DA6A3CE929D0E0E4736-00f067aa0ba902b7-01", None),  # maiuscole: non valido
        ("ff-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01", None),  # versione vietata
        (f"{TRACEPARENT}-altro", None),  # la versione 00 ha quattro parti
        ("00-00000000000000000000000000000000-00f067aa0ba902b7-01", None),
        ("00-4bf92f3577b34da6a3ce929d0e0e4736-0000000000000000-01", None),
    ],
)
def test_traceparent(intestazione: str | None, trace_id: str | None) -> None:
    assert _trace.from_traceparent(intestazione) == trace_id


@pytest.mark.parametrize(
    ("payload", "trace_id"),
    [
        (
            '{"class": "x", "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736"}',
            "4bf92f3577b34da6a3ce929d0e0e4736",
        ),
        ('{"class": "x"}', None),  # un job messo in coda prima di questa versione
        ('{"trace_id": "corto"}', None),
        ('{"trace_id": 42}', None),
        ("[1, 2]", None),
        ('{"rotto"', None),
    ],
)
def test_il_trace_nel_payload_di_un_job(payload: str, trace_id: str | None) -> None:
    assert _trace.from_payload(payload) == trace_id


# -- nel log -----------------------------------------------------------------------------------


def test_in_json_la_riga_ha_trace_id_e_span_id(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        app = Application(config=Config({"LOG_FORMAT": "json"}))
        app.resolve(__import__("logging").Logger).info("fuori")
        with _trace.traced() as trace:
            app.resolve(__import__("logging").Logger).info("dentro", extra={"ordine": 1})

    fuori, dentro = (json.loads(riga) for riga in capsys.readouterr().out.splitlines())
    assert "trace_id" not in fuori and "span_id" not in fuori  # uno script, l'avvio: niente trace
    assert (dentro["trace_id"], dentro["span_id"]) == (trace.trace_id, trace.span_id)
    assert "trace_id" not in dentro["attributes"]  # in cima alla riga, non tra gli attributi
    assert dentro["attributes"]["ordine"] == 1


def test_un_formato_tuo_puo_mostrare_il_trace(capsys: pytest.CaptureFixture[str]) -> None:
    with senza_configurazione():
        app = Application(config=Config({"LOG_FORMAT": "[%(trace_id)s] %(message)s"}))
        app.resolve(__import__("logging").Logger).info("fuori")
        with _trace.traced() as trace:
            app.resolve(__import__("logging").Logger).info("dentro")
    assert capsys.readouterr().out == f"[] fuori\n[{trace.trace_id}] dentro\n"


# -- le unità di lavoro ------------------------------------------------------------------------


def app_con_coda(tmp_path: Path) -> Application:
    config = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "QUEUE_DRIVER": "database",
        "MIGRATIONS_PATH": str(tmp_path / "migrations"),
    }
    app = Application(providers=[DatabaseProvider, QueueProvider], config=Config(config))
    assert app.console.run(["queue:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    return app


ADESSO = [10**10]  # l'orologio del worker: lontano nel futuro, così ogni job è pronto


def lavora(app: Application) -> None:
    """Un giro del worker; poi l'orologio va avanti di un minuto, e un job da riprovare è pronto."""
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    Worker(app, queue, clock=lambda: ADESSO[0], sleeper=lambda secondi: None).run(
        WorkerOptions(stop_when_empty=True)
    )
    ADESSO[0] += 60


def test_un_job_continua_la_storia_di_chi_l_ha_messo_in_coda(tmp_path: Path, tracce: Tracce) -> None:
    app = app_con_coda(tmp_path)
    with _trace.traced() as richiesta:
        app.resolve(Queue).push(Saluta("Ada"))
    app.resolve(Queue).push(Saluta("Bob"))  # fuori da un'unità di lavoro
    lavora(app)

    ada = [t for m, *t in tracce if m.startswith("Job Saluta")][:2]
    bob = [t for m, *t in tracce if m.startswith("Job Saluta")][2:]
    assert {trace_id for trace_id, _ in ada} == {richiesta.trace_id}  # la storia della richiesta
    assert {span_id for _, span_id in ada} - {richiesta.span_id} == {ada[0][1]}  # un pezzo suo
    assert bob[0][0] not in ("", richiesta.trace_id)  # una storia nuova


def test_ogni_tentativo_e_un_pezzo_nuovo_della_stessa_storia(tmp_path: Path, tracce: Tracce) -> None:
    app = app_con_coda(tmp_path)
    with _trace.traced() as richiesta:
        app.resolve(Queue).push(Fallisce("rotto"))
    lavora(app)
    lavora(app)
    lavora(app)

    tentativi = [t for m, *t in tracce if m.startswith("Job Fallisce: in corso")]
    assert len(tentativi) == 3
    assert {trace_id for trace_id, _ in tentativi} == {richiesta.trace_id}
    assert len({span_id for _, span_id in tentativi}) == 3


VISTI: list[_trace.Trace | None] = []


@dataclass
class GuardaTrace(Job):
    def handle(self) -> None:
        VISTI.append(_trace.current())


@dataclass
class GuardaTraceAsync(Job):
    async def handle(self) -> None:
        VISTI.append(_trace.current())


@pytest.mark.parametrize("asincrono", [False, True])
async def test_con_la_coda_sync_il_job_ha_un_pezzo_suo(asincrono: bool) -> None:
    VISTI.clear()
    app = Application(providers=[QueueProvider], config=Config({"QUEUE_DRIVER": "sync"}))
    with _trace.traced() as richiesta:
        if asincrono:
            await app.resolve(Queue).push_async(GuardaTraceAsync())
        else:
            app.resolve(Queue).push(GuardaTrace())
        assert _trace.current() == richiesta  # finito il job, chi chiama ha il suo trace
    [nel_job] = VISTI
    assert nel_job is not None
    assert nel_job.trace_id == richiesta.trace_id and nel_job.span_id != richiesta.span_id


def test_ogni_attivita_e_una_storia_nuova(tracce: Tracce) -> None:
    from datetime import datetime

    schedule = Schedule()
    schedule.call(lambda: None).every_minute().name("prima")
    schedule.call(lambda: None).every_minute().name("seconda")
    Scheduler(Application(), schedule, None, clock=lambda: datetime(2026, 12, 14, 8, 0)).run()

    prima = {tuple(t) for m, *t in tracce if m.startswith("Attività prima")}
    seconda = {tuple(t) for m, *t in tracce if m.startswith("Attività seconda")}
    assert len(prima) == 1 and len(seconda) == 1  # in corso e fatta: stesso pezzo
    assert prima != seconda and "" not in next(iter(prima))


APP_CHE_FALLISCE = """
from remige import Application, Command, Config


class Rompe(Command):
    name = "rompe"

    def handle(self, args):
        raise RuntimeError("rotto")


app = Application(config=Config({}))
app.console.add(Rompe)
"""


def test_un_comando_remige_e_una_storia(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tracce: Tracce
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "app.py").write_text(APP_CHE_FALLISCE)
    assert main(["rompe"]) == 1
    [(_, trace_id, span_id)] = [riga for riga in tracce if riga[0].startswith("Comando rompe fallito")]
    assert trace_id and span_id


# -- le richieste web --------------------------------------------------------------------------


async def _receive() -> Message:
    return {"type": "http.request", "body": b"", "more_body": False}


async def _send(message: Message) -> None:
    pass


def _richiesta(**intestazioni: str) -> ASGIScope:
    headers = [(nome.encode(), valore.encode("latin-1")) for nome, valore in intestazioni.items()]
    return {"type": "http", "method": "GET", "path": "/", "headers": [(b"accept", b"*/*"), *headers]}


async def _richiedi(app: Application, asgi_scope: ASGIScope) -> _trace.Trace | None:
    visto: list[_trace.Trace | None] = []

    async def endpoint(asgi_scope: ASGIScope, receive: Receive, send: Send) -> None:
        visto.append(_trace.current())

    await RemigeMiddleware(endpoint, application=app)(asgi_scope, _receive, _send)
    return visto[0]


async def test_una_richiesta_continua_la_storia_di_traceparent() -> None:
    trace = await _richiedi(Application(), _richiesta(traceparent=TRACEPARENT))
    assert trace is not None
    assert trace.trace_id == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert trace.span_id != "00f067aa0ba902b7"  # la richiesta è un pezzo suo
    assert _trace.current() is None  # finita la richiesta, niente trace


@pytest.mark.parametrize("asgi_scope", [_richiesta(), _richiesta(traceparent="rotto"), {"type": "http"}])
async def test_senza_traceparent_valido_una_storia_nuova(asgi_scope: dict[str, Any]) -> None:
    trace = await _richiedi(Application(), asgi_scope)
    assert trace is not None and trace.trace_id != "4bf92f3577b34da6a3ce929d0e0e4736"
