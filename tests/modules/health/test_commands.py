"""remige health, e --health-port di queue:work e schedule:work."""

from __future__ import annotations

import json
import re
import signal
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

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
from remige.modules.health import Health, Result
from remige.modules.queue import DatabaseQueue, Queue, Worker
from remige.modules.queue import commands as queue_commands
from remige.modules.schedule import Schedule, Scheduler, ScheduleWorker
from remige.modules.schedule import commands as schedule_commands

from ...helpers import campi_del_log, righe_del_log


def va() -> Result:
    return Result.ok("risponde")


def lento() -> Result:
    return Result.warn("3 job falliti: remige queue:failed")


def rotto() -> Result:
    raise ConnectionError("connessione rifiutata")


class Sani(ServiceProvider):
    def health(self, health: Health) -> None:
        health.check("database", va, critical=True)
        health.check("queue", lento)


class CacheRotta(ServiceProvider):
    def health(self, health: Health) -> None:
        health.check("cache", rotto)


class DatabaseRotto(ServiceProvider):
    def health(self, health: Health) -> None:
        health.check("db", rotto, critical=True)


def esegui(
    capsys: pytest.CaptureFixture[str], *providers: type[ServiceProvider], args: list[str]
) -> tuple[int, str]:
    app = Application(providers=[HealthProvider, *providers], config=Config({}))
    codice = app.console.run(["health", *args])
    return codice, capsys.readouterr().out


def senza_tempi(testo: str) -> str:
    """I millisecondi cambiano a ogni giro: li toglie, con gli spazi di allineamento."""
    return "\n".join(" ".join(re.sub(r"\s+\d+ ms\s+", " ", riga).split()) for riga in testo.splitlines())


def test_remige_health(capsys: pytest.CaptureFixture[str]) -> None:
    codice, out = esegui(capsys, Sani, args=[])
    assert codice == 0
    righe = out.splitlines()
    assert righe[0].startswith("database  ok          ") and righe[0].endswith(" ms  risponde")
    assert senza_tempi(out) == (
        "database ok risponde\nqueue attenzione 3 job falliti: remige queue:failed\n\n"
        "Stato: pronta, con avvisi: queue"
    )


def test_un_controllo_non_critico_che_fallisce(capsys: pytest.CaptureFixture[str]) -> None:
    codice, out = esegui(capsys, Sani, CacheRotta, args=[])
    assert codice == 0  # pronta lo stesso: la cache non è critica
    assert "cache FALLITO ConnectionError: connessione rifiutata" in senza_tempi(out)
    assert out.endswith("Stato: pronta, ma non funziona: cache\n")


def test_un_controllo_critico_che_fallisce(capsys: pytest.CaptureFixture[str]) -> None:
    codice, out = esegui(capsys, Sani, DatabaseRotto, args=[])
    assert codice == 1
    assert out.endswith("Stato: NON PRONTA, non funziona: db\n")


def test_ready_only_e_json(capsys: pytest.CaptureFixture[str]) -> None:
    codice, out = esegui(capsys, Sani, CacheRotta, args=["--ready"])
    assert codice == 0 and senza_tempi(out) == "database ok risponde\n\nStato: tutto ok"
    codice, out = esegui(capsys, Sani, CacheRotta, args=["--only", "queue, cache", "--json"])
    report = json.loads(out)
    assert codice == 0 and report["status"] == "fail" and list(report["checks"]) == ["queue", "cache"]
    assert report["checks"]["cache"]["critical"] is False


def test_nomi_sconosciuti_e_nessun_controllo(capsys: pytest.CaptureFixture[str]) -> None:
    codice, out = esegui(capsys, Sani, args=["--only", "disco"])
    assert (codice, out) == (2, "Controlli sconosciuti: disco. Ci sono: database, queue.\n")
    codice, out = esegui(capsys, args=[])
    assert (codice, out) == (0, "Nessun controllo da eseguire.\nStato: tutto ok\n")


# -- --health-port dei worker ---------------------------------------------------------------------


@pytest.fixture
def segnali(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    installati: list[Any] = []
    monkeypatch.setattr(signal, "signal", lambda numero, gestore: installati.append((numero, gestore)))
    return installati


def chiedi(porta: int, percorso: str) -> int:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{porta}{percorso}", timeout=5) as risposta:  # noqa: S310
            return int(risposta.status)
    except urllib.error.HTTPError as errore:
        with errore:  # chiuderla: da Python 3.14 una risposta lasciata aperta dà un ResourceWarning
            return errore.code


def test_queue_work_con_health_port(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], segnali: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
            "QUEUE_DRIVER": "database",
            "MIGRATIONS_PATH": str(tmp_path / "migrazioni"),
        }
    )
    app = Application(providers=[DatabaseProvider, QueueProvider, HealthProvider], config=config)
    for comando in (["queue:table"], ["migrate"]):
        assert app.console.run(comando) == 0
    visto: dict[str, int] = {}

    def gira(worker: Worker, options: Any) -> int:
        porta = int(righe[-1].split("Controlli di salute su :")[1].split(" ")[0])
        visto["livez"], visto["readyz"] = chiedi(porta, "/livez"), chiedi(porta, "/readyz")
        segnali[0][1](signal.SIGTERM, None)  # arriva SIGTERM: si ferma, e non è più pronto
        visto["dopo"] = chiedi(porta, "/readyz")
        return 0

    monkeypatch.setattr(Worker, "run", gira)
    porta_libera = 0
    with righe_del_log("remige.health") as righe, campi_del_log("remige.health") as campi:
        assert app.console.run(["queue:work", "--health-port", str(porta_libera)]) == 0
    assert righe[0].startswith("INFO Controlli di salute su :")
    porta = int(righe[0].split(":")[1].split(" ")[0])
    assert campi == [{"event.name": "remige.health.listening", "remige.health.port": porta}]
    assert visto == {"livez": 200, "readyz": 200, "dopo": 503}
    assert app.resolve(Health).draining


def test_il_battito_del_worker(tmp_path: Path) -> None:
    config = Config({"DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}", "QUEUE_DRIVER": "database"})
    app = Application(providers=[DatabaseProvider, QueueProvider], config=config)
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    adesso = [1000.0]
    worker = Worker(app, queue, clock=lambda: adesso[0])
    assert worker.alive()
    adesso[0] += queue.retry_after + 60
    assert worker.alive()
    adesso[0] += 1
    assert not worker.alive()  # il ciclo non passa da più di retry_after + 60 secondi


def test_il_battito_di_schedule_work() -> None:
    app = Application(providers=[ScheduleProvider])
    adesso = [datetime(2026, 12, 14, 8, 0, 30)]

    def dormi(secondi: float) -> None:
        adesso[0] += timedelta(seconds=secondi)

    worker = ScheduleWorker(app.resolve(Scheduler), clock=lambda: adesso[0], sleeper=dormi)
    adesso[0] += timedelta(seconds=90)
    assert worker.alive()
    adesso[0] += timedelta(seconds=1)
    assert not worker.alive()  # il ciclo non passa da più di 90 secondi
    assert worker.run(max_minutes=1) == 1  # il ciclo gira e aggiorna il battito
    assert worker.alive()


class Attivita(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(va).daily_at("08:00")


def test_schedule_work_con_health_port(segnali: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    app = Application(providers=[ScheduleProvider, HealthProvider, Attivita], config=Config({}))
    visto: list[int] = []

    def gira(worker: ScheduleWorker, max_minutes: int | None = None) -> int:
        porta = int(righe[-1].split("Controlli di salute su :")[1].split(" ")[0])
        visto.append(chiedi(porta, "/livez"))
        segnali[0][1](signal.SIGTERM, None)
        visto.append(chiedi(porta, "/readyz"))
        return 0

    monkeypatch.setattr(ScheduleWorker, "run", gira)
    with righe_del_log("remige.health") as righe, righe_del_log("remige.schedule") as scheduler:
        assert app.console.run(["schedule:work", "--health-port", "0"]) == 0
    assert visto == [200, 503]
    assert scheduler[-1] == "INFO Scheduler fermato."


def test_senza_health_provider_lo_dice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from remige.exceptions import ConfigError

    app = Application(providers=[ScheduleProvider, Attivita], config=Config({}))
    with pytest.raises(
        ConfigError, match="ma il modulo salute non è attivo.\nPer attivarlo aggiungi HealthProvider"
    ):
        app.console.run(["schedule:work", "--health-port", "0"])


assert queue_commands and schedule_commands  # i moduli dei comandi, per chi legge i test
