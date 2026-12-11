"""I comandi dello scheduler e il provider che raccoglie le attività dai metodi schedule()."""

from __future__ import annotations

import signal
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from remige import Application, Config, DatabaseProvider, ScheduleProvider, ServiceProvider
from remige.modules.schedule import Schedule, Scheduler
from remige.modules.schedule import commands as schedule_commands

from ..queue.sample import LOG

LUNEDI_8 = datetime(2026, 12, 14, 8, 0)


@pytest.fixture(autouse=True)
def _log_vuoto() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


@pytest.fixture(autouse=True)
def _segnali(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    installati: list[Any] = []
    monkeypatch.setattr(signal, "signal", lambda numero, gestore: installati.append((numero, gestore)))
    return installati


def saluta() -> None:
    LOG.append("ciao")


def rompi() -> None:
    raise RuntimeError("giù")


class Attivita(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(saluta).daily_at("08:00")
        schedule.command("schedule:list").weekly_on("monday", "09:00").timezone("Europe/Rome")
        schedule.call(saluta).cron("0 0 31 2 *").name("il 31 febbraio")


class AltreAttivita(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(rompi).daily_at("08:00").environments("production")


class SenzaAttivita(ServiceProvider):
    pass


def app_con(*providers: type[ServiceProvider], **impostazioni: str) -> Application:
    app = Application(providers=[ScheduleProvider, *providers], config=Config(impostazioni))
    app.resolve(Scheduler).clock = lambda: LUNEDI_8
    return app


def test_il_provider_raccoglie_le_attivita_con_ambiente_e_fuso() -> None:
    app = app_con(
        Attivita, SenzaAttivita, AltreAttivita, APP_ENV="production", SCHEDULE_TIMEZONE="Europe/Rome"
    )
    schedule = app.resolve(Schedule)
    assert [task.title for task in schedule.tasks] == ["saluta", "schedule:list", "il 31 febbraio", "rompi"]
    assert schedule.environment == "production" and schedule.timezone == ZoneInfo("Europe/Rome")
    predefinito = app_con().resolve(Schedule)
    assert predefinito.environment == "local" and predefinito.timezone is None and predefinito.tasks == []


def test_schedule_run(capsys: pytest.CaptureFixture[str]) -> None:
    app = app_con(Attivita)
    assert app.console.run(["schedule:run"]) == 0
    assert LOG == ["ciao"]
    assert "saluta" in capsys.readouterr().out


def test_schedule_run_con_un_errore_esce_con_1() -> None:
    assert app_con(Attivita, AltreAttivita, APP_ENV="production").console.run(["schedule:run"]) == 1
    assert LOG == ["ciao"]


def test_schedule_run_senza_niente_da_fare(capsys: pytest.CaptureFixture[str]) -> None:
    app = app_con(Attivita)
    app.resolve(Scheduler).clock = lambda: LUNEDI_8.replace(hour=10, minute=7)
    assert app.console.run(["schedule:run"]) == 0
    assert capsys.readouterr().out == "Nessuna attività da eseguire alle 10:07.\n"


def test_schedule_run_e_work_senza_database_per_i_lucchetti(capsys: pytest.CaptureFixture[str]) -> None:
    app = app_con()
    app.resolve(Schedule).call(saluta).without_overlapping()  # aggiunta dopo l'avvio
    assert app.console.run(["schedule:run"]) == 1
    assert app.console.run(["schedule:work"]) == 1
    assert capsys.readouterr().out.count("vuole il database") == 2


def test_schedule_work(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], _segnali: list[Any]
) -> None:
    avviati: list[Any] = []

    class FintoWorker:
        def __init__(self, scheduler: Scheduler) -> None:
            avviati.append(scheduler)

        def stop(self) -> None:
            avviati.append("stop")

        def run(self) -> int:
            gestore = _segnali[0][1]
            gestore(signal.SIGTERM, None)  # come se arrivasse SIGTERM
            return 3

    monkeypatch.setattr(schedule_commands, "ScheduleWorker", FintoWorker)
    app = app_con(Attivita)
    assert app.console.run(["schedule:work"]) == 0
    assert avviati == [app.resolve(Scheduler), "stop"]
    assert [numero for numero, _ in _segnali] == [signal.SIGTERM, signal.SIGINT]
    assert capsys.readouterr().out.splitlines() == [
        "Scheduler avviato: controllo le attività all'inizio di ogni minuto. Ctrl+C per fermarlo.",
        "Arresto richiesto: aspetto le attività in corso.",
        "Scheduler fermato.",
    ]


def test_schedule_list(capsys: pytest.CaptureFixture[str]) -> None:
    app = app_con(Attivita)
    assert app.console.run(["schedule:list"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Quando      Prossima          Attività",
        "0 8 * * *   2026-12-15 08:00  saluta",
        "0 9 * * 1   2026-12-14 09:00  schedule:list   (Europe/Rome)",
        "0 0 31 2 *  mai               il 31 febbraio",
    ]


def test_schedule_list_vuoto(capsys: pytest.CaptureFixture[str]) -> None:
    assert app_con().console.run(["schedule:list"]) == 0
    assert "aggiungi il metodo `schedule(self, schedule)`" in capsys.readouterr().out


def test_schedule_table(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = app_con(MIGRATIONS_PATH=str(tmp_path / "migrazioni"), SCHEDULE_TABLE="lucchetti")
    assert app.console.run(["schedule:table"]) == 0
    (file,) = (tmp_path / "migrazioni").glob("*_create_schedule_locks_table.py")
    assert 'self.schema.create("lucchetti")' in file.read_text()
    assert capsys.readouterr().out.endswith("Ora: remige migrate\n")

    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "schedule.table.stub").write_text("# la mia: {{ table }}\n")
    app = app_con(STUBS_PATH=str(stubs), SCHEDULE_TABLE="lucchetti")
    assert app.console.run(["schedule:table", "--path", str(tmp_path / "altre")]) == 0
    (mio,) = (tmp_path / "altre").glob("*.py")
    assert mio.read_text() == "# la mia: lucchetti\n"


def test_con_il_database_i_lucchetti_ci_sono(tmp_path: Path) -> None:
    app = Application(
        providers=[DatabaseProvider, ScheduleProvider],
        config=Config({"DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}"}),
    )
    locks = app.resolve(Scheduler).locks
    assert locks is not None and locks.table == "schedule_locks"
