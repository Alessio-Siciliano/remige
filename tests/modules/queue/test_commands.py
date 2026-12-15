"""I comandi di eventi e code: event:list, make:event, make:listener, make:job, queue:*."""

from __future__ import annotations

import ast
import logging
import signal
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, DatabaseProvider, EventsProvider, QueueProvider, ServiceProvider
from remige.modules.queue import Queue
from remige.modules.queue.commands import _on_stop_signals, _said

from ...helpers import campi_del_log, righe_del_log
from .sample import LOG, FailedRotto, InCoda, MandaMail, Saluta, ScriviStatistica, UtenteRegistrato


@pytest.fixture(autouse=True)
def _log_vuoto() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


@pytest.fixture(autouse=True)
def _nella_cartella_del_progetto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """I comandi make:* scrivono in app/...: come in un progetto, con percorsi relativi."""
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def _niente_segnali(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """queue:work installa i gestori di SIGTERM e SIGINT: nei test non tocchiamo quelli veri."""
    installati: list[Any] = []
    monkeypatch.setattr(signal, "signal", lambda numero, gestore: installati.append((numero, gestore)))
    return installati


class EventiProvider(ServiceProvider):
    listen = {UtenteRegistrato: [ScriviStatistica, MandaMail, InCoda]}


def crea_app(tmp_path: Path, driver: str = "database", *providers: type[ServiceProvider]) -> Application:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
            "QUEUE_DRIVER": driver,
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
        }
    )
    return Application(providers=[DatabaseProvider, EventsProvider, QueueProvider, *providers], config=config)


def esegui(app: Application, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    code = app.console.run(list(argv))
    return code, capsys.readouterr().out


# -- eventi ------------------------------------------------------------------------------------


def test_event_list(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = esegui(crea_app(tmp_path, "sync"), capsys, "event:list")
    assert code == 0
    assert out.strip() == "Nessun evento collegato: aggiungi il dizionario `listen` a un provider."
    code, out = esegui(crea_app(tmp_path, "sync", EventiProvider), capsys, "event:list")
    assert out.splitlines() == [
        "UtenteRegistrato",
        "  → ScriviStatistica",
        "  → MandaMail   (after_commit)",
        "  → InCoda   (queued)",
    ]


def test_make_event_e_make_listener(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = crea_app(tmp_path, "sync")
    code, out = esegui(app, capsys, "make:event", "OrdinePagato")
    evento = Path("app/events/ordine_pagato.py")
    assert (code, out.strip()) == (0, f"Creato: {evento}")
    assert "class OrdinePagato:" in evento.read_text()
    assert Path("app/events/__init__.py").exists()

    code, out = esegui(app, capsys, "make:listener", "EmettiFattura", "--event", "OrdinePagato")
    listener = Path("app/listeners/emetti_fattura.py")
    assert code == 0
    assert "Collegalo nel `listen` di un provider: OrdinePagato: [EmettiFattura]" in out
    testo = listener.read_text()
    assert "from app.events.ordine_pagato import OrdinePagato" in testo
    assert "def handle(self, event: OrdinePagato) -> None:" in testo

    code, out = esegui(app, capsys, "make:listener", "ScriviLog", "--path", "altri")
    testo = Path("altri/scrivi_log.py").read_text()
    assert "def handle(self, event: object) -> None:" in testo
    assert "import" not in testo.split('"""', 2)[2].split("class")[0]

    for file in (evento, listener, Path("altri/scrivi_log.py")):
        ast.parse(file.read_text())  # codice Python valido

    code, out = esegui(app, capsys, "make:event", "OrdinePagato")
    assert (code, "esiste già" in out) == (1, True)
    code, out = esegui(app, capsys, "make:event", "ordine_pagato")
    assert (code, "UtenteRegistrato" in out) == (1, True)
    code, out = esegui(app, capsys, "make:listener", "x")
    assert (code, "InviaMailDiBenvenuto" in out) == (1, True)


def test_make_job_e_modelli_del_progetto(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = crea_app(tmp_path, "sync")
    code, out = esegui(app, capsys, "make:job", "InviaReport")
    job = Path("app/jobs/invia_report.py")
    assert (code, out.strip()) == (0, f"Creato: {job}")
    ast.parse(job.read_text())
    assert "class InviaReport(Job):" in job.read_text()
    code, out = esegui(app, capsys, "make:job", "minuscolo")
    assert (code, "InviaReport" in out) == (1, True)

    Path("stubs").mkdir()
    Path("stubs/job.stub").write_text("# mio modello: {{ class }}\n")
    esegui(app, capsys, "make:job", "Personalizzato")
    assert Path("app/jobs/personalizzato.py").read_text() == "# mio modello: Personalizzato\n"


# -- coda ----------------------------------------------------------------------------------------


COMANDI_DELLA_CODA = (
    ["queue:work"],
    ["queue:failed"],
    ["queue:retry", "all"],
    ["queue:forget", "1"],
    ["queue:flush"],
)


def test_i_comandi_della_coda_vogliono_il_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = crea_app(tmp_path, "sync")
    for comando in COMANDI_DELLA_CODA:
        code, out = esegui(app, capsys, *comando)
        assert code == 1
        assert "QUEUE_DRIVER=database" in out and "SyncQueue" in out


@pytest.fixture
def app(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Application:
    app = crea_app(tmp_path)
    code, out = esegui(app, capsys, "queue:table")
    assert code == 0 and "create_jobs_table" in out and "remige migrate" in out
    assert app.console.run(["migrate"]) == 0
    capsys.readouterr()
    return app


def test_queue_table_con_modello_e_cartella(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = crea_app(tmp_path)
    Path("stubs").mkdir()
    Path("stubs/queue.tables.stub").write_text("# tabelle {{ table }} e {{ failed_table }}\n")
    code, out = esegui(app, capsys, "queue:table", "--path", str(tmp_path / "altrove"))
    file = next((tmp_path / "altrove").glob("*_create_jobs_table.py"))
    assert code == 0
    assert file.read_text() == "# tabelle jobs e failed_jobs\n"


def test_queue_work(app: Application, capsys: pytest.CaptureFixture[str], _niente_segnali: list[Any]) -> None:
    queue = app.resolve(Queue)
    queue.push(Saluta("Ada"))
    queue.push(Saluta("Bob"), queue="alta")
    with righe_del_log("remige.queue") as righe, campi_del_log("remige.queue") as campi:
        code, _ = esegui(app, capsys, "queue:work", "--queue", "alta,default", "--stop-when-empty")
    assert code == 0
    assert campi[0] == {"event.name": "remige.worker.started", "remige.worker.queues": ["alta", "default"]}
    assert campi[-1] == {"event.name": "remige.worker.stopped", "remige.worker.processed": 2}
    assert LOG == ["ciao Bob", "ciao Ada"]
    assert righe[0] == "INFO Worker avviato sulle code: alta, default. Ctrl+C per fermarlo."
    assert righe[-1] == "INFO Worker fermato: 2 job eseguiti."
    assert [numero for numero, _ in _niente_segnali] == [signal.SIGTERM, signal.SIGINT]

    queue.push(Saluta("Eva"))
    queue.push(Saluta("Ivo"))
    with righe_del_log("remige.queue") as righe:
        code, _ = esegui(app, capsys, "queue:work", "--once")
    assert LOG[-1] == "ciao Eva" and righe[-1] == "INFO Worker fermato: 1 job eseguito."
    code, out = esegui(app, capsys, "queue:work", "--max-jobs", "5", "--max-time", "0.01", "--sleep", "0.02")
    assert LOG[-1] == "ciao Ivo"


def test_segnali(capsys: pytest.CaptureFixture[str], _niente_segnali: list[Any]) -> None:
    fermato: list[bool] = []
    _on_stop_signals(lambda: fermato.append(True))
    _, gestore = _niente_segnali[0]
    gestore(signal.SIGTERM, None)
    assert fermato == [True]
    assert "finisco il job in corso" in capsys.readouterr().out


def test_il_worker_scrive_l_arresto_nel_log(_niente_segnali: list[Any]) -> None:
    fermato: list[bool] = []
    _on_stop_signals(lambda: fermato.append(True), say=_said(logging.getLogger("remige.queue"), "remige.x"))
    _, gestore = _niente_segnali[0]
    with righe_del_log("remige.queue") as righe, campi_del_log("remige.queue") as campi:
        gestore(signal.SIGINT, None)
    assert fermato == [True]
    assert righe == ["INFO Arresto richiesto: finisco il job in corso."]
    assert campi == [{"event.name": "remige.x"}]


def test_segnali_fuori_dal_thread_principale(monkeypatch: pytest.MonkeyPatch) -> None:
    def rifiuta(numero: int, gestore: object) -> None:
        raise ValueError("signal only works in main thread")

    monkeypatch.setattr(signal, "signal", rifiuta)
    _on_stop_signals(lambda: None)  # nessun errore: semplicemente nessun gestore


def test_queue_failed_retry_forget_flush(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = esegui(app, capsys, "queue:failed")
    assert out.strip() == "Nessun job fallito."
    queue = app.resolve(Queue)
    for _ in range(3):
        queue.push(FailedRotto())
    esegui(app, capsys, "queue:work", "--stop-when-empty")

    code, out = esegui(app, capsys, "queue:failed")
    assert code == 0
    assert out.count("FailedRotto") == 3
    assert "RuntimeError: primo errore" in out
    assert "3 job falliti. Per riprovarli: remige queue:retry <id> (o: all)" in out

    code, out = esegui(app, capsys, "queue:retry", "1")
    assert out.strip() == "Rimessi in coda: 1."
    code, out = esegui(app, capsys, "queue:retry", "uno")
    assert code == 2 and "oppure 'all'" in out
    code, out = esegui(app, capsys, "queue:forget", "2")
    assert (code, out.strip()) == (0, "Eliminato il job fallito #2.")
    code, out = esegui(app, capsys, "queue:forget", "99")
    assert (code, out.strip()) == (1, "Nessun job fallito #99.")
    code, out = esegui(app, capsys, "queue:failed")
    assert "1 job fallito." in out
    code, out = esegui(app, capsys, "queue:flush")
    assert out.strip() == "Eliminati 1 job falliti."
    esegui(app, capsys, "queue:work", "--stop-when-empty")  # quello rimesso in coda fallisce di nuovo
    code, out = esegui(app, capsys, "queue:retry", "all")
    assert out.strip() == "Rimessi in coda: 1."


def test_queue_failed_senza_eccezione(app: Application, capsys: pytest.CaptureFixture[str]) -> None:
    from remige.modules.database import Connection

    with app.scope():
        db = app.resolve(Connection)
        db.table("failed_jobs").insert({"queue": "default", "payload": "{}", "exception": "", "failed_at": 0})
        db.commit()
    code, out = esegui(app, capsys, "queue:failed")
    assert "#1" in out and "?" in out
