"""Le attività dello scheduler: frequenze, condizioni, opzioni e cosa eseguono."""

from __future__ import annotations

import argparse
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from remige import Application, Command, Config, QueueProvider
from remige.modules.queue import FakeQueue, Queue
from remige.modules.schedule import CallTask, CommandTask, JobTask, Schedule

from ..queue.sample import LOG, Saluta

LUNEDI_8 = datetime(2026, 12, 14, 8, 0)  # lunedì 14 dicembre 2026, alle 8:00


@pytest.fixture(autouse=True)
def _log_vuoto() -> Iterator[None]:
    LOG.clear()
    yield
    LOG.clear()


def attivita() -> CallTask:
    return Schedule().call(lambda: None)


# -- frequenze --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("imposta", "espressione"),
    [
        (lambda t: t, "* * * * *"),
        (lambda t: t.every_minute(), "* * * * *"),
        (lambda t: t.every_two_minutes(), "*/2 * * * *"),
        (lambda t: t.every_five_minutes(), "*/5 * * * *"),
        (lambda t: t.every_ten_minutes(), "*/10 * * * *"),
        (lambda t: t.every_fifteen_minutes(), "*/15 * * * *"),
        (lambda t: t.every_thirty_minutes(), "*/30 * * * *"),
        (lambda t: t.hourly(), "0 * * * *"),
        (lambda t: t.hourly_at(15), "15 * * * *"),
        (lambda t: t.every_two_hours(), "0 */2 * * *"),
        (lambda t: t.every_six_hours(), "0 */6 * * *"),
        (lambda t: t.daily(), "0 0 * * *"),
        (lambda t: t.daily_at("02:30"), "30 2 * * *"),
        (lambda t: t.twice_daily(), "0 1,13 * * *"),
        (lambda t: t.twice_daily(8, 20), "0 8,20 * * *"),
        (lambda t: t.weekly(), "0 0 * * 0"),
        (lambda t: t.weekly_on("monday", "08:00"), "0 8 * * 1"),
        (lambda t: t.weekly_on(5), "0 0 * * 5"),
        (lambda t: t.monthly(), "0 0 1 * *"),
        (lambda t: t.monthly_on(15, "03:00"), "0 3 15 * *"),
        (lambda t: t.yearly(), "0 0 1 1 *"),
        (lambda t: t.cron("@hourly"), "0 * * * *"),
        (lambda t: t.weekdays().at("07:30"), "30 7 * * 1-5"),
        (lambda t: t.weekdays().daily_at("07:30"), "30 7 * * 1-5"),
        (lambda t: t.weekends().hourly(), "0 * * * 0,6"),
        (lambda t: t.days("thu", "Monday", 7).at("09:00"), "0 9 * * 0,1,4"),
        (lambda t: t.mondays(), "* * * * 1"),
        (lambda t: t.tuesdays(), "* * * * 2"),
        (lambda t: t.wednesdays(), "* * * * 3"),
        (lambda t: t.thursdays(), "* * * * 4"),
        (lambda t: t.fridays(), "* * * * 5"),
        (lambda t: t.saturdays(), "* * * * 6"),
        (lambda t: t.sundays(), "* * * * 0"),
    ],
)
def test_frequenze(imposta: object, espressione: str) -> None:
    task = attivita()
    assert imposta(task) is task  # type: ignore[operator]
    assert task.expression == espressione


@pytest.mark.parametrize(
    ("sbaglia", "messaggio"),
    [
        (lambda t: t.hourly_at(60), "il minuto va da 0 a 59"),
        (lambda t: t.daily_at("8"), "HH:MM"),
        (lambda t: t.daily_at("8:5"), "HH:MM"),
        (lambda t: t.at("25:00"), "non è un'ora valida"),
        (lambda t: t.twice_daily(1, 24), "l'ora va da 0 a 23"),
        (lambda t: t.monthly_on(32), "il giorno va da 1 a 31"),
        (lambda t: t.days(), "almeno un giorno"),
        (lambda t: t.days(8), "da 0 a 7"),
        (lambda t: t.days("lunedì"), "scrivilo in inglese"),
        (lambda t: t.cron("ogni giorno"), "servono 5 campi"),
        (lambda t: t.between("8", "18:00"), "HH:MM"),
        (lambda t: t.timezone("Europa/Roma"), "Fuso orario 'Europa/Roma' sconosciuto"),
        (lambda t: t.without_overlapping(0), "almeno 1 minuto"),
    ],
)
def test_errori_subito(sbaglia: object, messaggio: str) -> None:
    with pytest.raises(ValueError, match=messaggio):
        sbaglia(attivita())  # type: ignore[operator]


# -- quando parte -----------------------------------------------------------------------------


def test_is_due() -> None:
    task = attivita().daily_at("08:00")
    assert task.is_due(LUNEDI_8)
    assert task.is_due(LUNEDI_8.replace(second=40))
    assert not task.is_due(LUNEDI_8.replace(minute=1))


def test_between_anche_a_cavallo_della_mezzanotte() -> None:
    giorno = attivita().hourly().between("08:00", "18:00")
    assert giorno.is_due(LUNEDI_8) and giorno.is_due(LUNEDI_8.replace(hour=18))
    assert not giorno.is_due(LUNEDI_8.replace(hour=7)) and not giorno.is_due(LUNEDI_8.replace(hour=19))
    notte = attivita().hourly().between("22:00", "06:00")
    assert notte.is_due(LUNEDI_8.replace(hour=23)) and notte.is_due(LUNEDI_8.replace(hour=3))
    assert not notte.is_due(LUNEDI_8)


def test_when_chiamata_solo_quando_e_l_ora() -> None:
    chiamate: list[int] = []

    def condizione() -> bool:
        chiamate.append(1)
        return len(chiamate) > 1

    task = attivita().daily_at("08:00").when(condizione)
    assert not task.is_due(LUNEDI_8.replace(hour=9)) and chiamate == []
    assert not task.is_due(LUNEDI_8)
    assert task.is_due(LUNEDI_8)


def test_environments() -> None:
    task = attivita().environments("production", "staging")
    assert task.is_due(LUNEDI_8, "production") and task.is_due(LUNEDI_8, "staging")
    assert not task.is_due(LUNEDI_8, "local")


@pytest.fixture
def server_in_utc(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Il server con l'ora UTC (la variabile TZ del sistema), come nei container."""
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.setenv("TZ", "Europe/Rome")
    time.tzset()


@pytest.mark.usefixtures("server_in_utc")
def test_fuso_dell_attivita_e_quello_predefinito() -> None:
    otto_a_roma = datetime(2026, 12, 14, 7, 0, tzinfo=UTC)  # d'inverno Roma è UTC+1
    task = attivita().daily_at("08:00")
    assert not task.is_due(otto_a_roma)  # senza fuso: l'ora del server, qui UTC
    assert task.is_due(otto_a_roma.replace(hour=8))
    assert task.is_due(otto_a_roma, default_zone=ZoneInfo("Europe/Rome"))
    assert attivita().daily_at("08:00").timezone("Europe/Rome").is_due(otto_a_roma)
    fisso = timezone(timedelta(hours=1))
    assert attivita().daily_at("08:00").timezone(fisso).zone is fisso


def test_next_run() -> None:
    task = attivita().weekly_on("monday", "08:00")
    assert task.next_run(datetime(2026, 12, 11, 10, 0)) == LUNEDI_8
    adesso = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    prossima = attivita().daily_at("08:00").next_run(adesso, ZoneInfo("Europe/Rome"))
    assert prossima == datetime(2026, 12, 12, 8, 0, tzinfo=ZoneInfo("Europe/Rome"))


def test_last_scheduled() -> None:
    assert attivita().daily_at("08:00").last_scheduled(LUNEDI_8 + timedelta(hours=3)) == LUNEDI_8
    adesso = datetime(2026, 12, 14, 7, 30, tzinfo=UTC)  # le 8:30 a Roma
    ultima = attivita().daily_at("08:00").timezone("Europe/Rome").last_scheduled(adesso)
    assert ultima == datetime(2026, 12, 14, 8, 0, tzinfo=ZoneInfo("Europe/Rome"))


def test_nome_opzioni_e_chiave() -> None:
    task = Schedule().command("db:export backup.sql").daily_at("02:00")
    assert task.title == task.description == "db:export backup.sql"
    assert task.options() == [] and not task.needs_locks
    chiave = task.key
    task.name("backup notturno").timezone("Europe/Rome").between("01:00", "03:00")
    task.environments("production").when(lambda: True).without_overlapping()
    assert task.title == "backup notturno"
    assert task.key == chiave  # il nome non cambia la chiave dei lucchetti
    assert task.options() == [
        "Europe/Rome",
        "tra le 01:00 e le 03:00",
        "solo production",
        "con condizione",
        "without_overlapping",
    ]
    assert task.needs_locks and task.overlap_minutes == 1440
    assert Schedule().command("db:export backup.sql").hourly().key != chiave  # orario diverso


def test_schedule_due_nell_ordine_e_con_ambiente_e_fuso() -> None:
    schedule = Schedule(environment="production", timezone="Europe/Rome")
    primo = schedule.call(lambda: None).daily_at("08:00")
    schedule.call(lambda: None).daily_at("09:00")
    terzo = schedule.call(lambda: None).every_minute().environments("production")
    schedule.call(lambda: None).every_minute().environments("local")
    assert schedule.due(datetime(2026, 12, 14, 7, 0, tzinfo=UTC)) == [primo, terzo]
    assert isinstance(schedule.timezone, ZoneInfo)
    assert Schedule().timezone is None and Schedule().environment == "local"


# -- cosa esegue ------------------------------------------------------------------------------


class Esci(Command):
    name = "prova:esci"

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("codice", type=int)

    def handle(self, args: argparse.Namespace) -> int:
        LOG.append(f"esco con {args.codice}")
        return int(args.codice)


def test_comando() -> None:
    app = Application()
    app.console.add(Esci)
    task = Schedule().command("prova:esci  0")
    assert task.argv == ["prova:esci", "0"] and task.description == "prova:esci 0"
    task.run(app)
    with pytest.raises(RuntimeError, match="uscito con codice 3"):
        Schedule().command("prova:esci 3").run(app)
    with pytest.raises(LookupError, match="'non:esiste' non esiste"):
        Schedule().command("non:esiste").run(app)
    assert LOG == ["esco con 0", "esco con 3"]
    with pytest.raises(ValueError, match="indica il comando"):
        Schedule().command("  ")


class Contatore:
    def __init__(self) -> None:
        self.volte = 0


class PulisciSessioni:
    def __init__(self, contatore: Contatore) -> None:
        self.contatore = contatore

    def handle(self, config: Config) -> None:
        self.contatore.volte += 1
        LOG.append(f"pulite ({config.get('APP_NAME')})")


class PulisciAsync:
    async def handle(self, contatore: Contatore) -> None:
        contatore.volte += 10
        LOG.append("pulite async")


def funzione(contatore: Contatore) -> None:
    contatore.volte += 100


async def funzione_async() -> None:
    LOG.append("funzione async")


def test_call_con_classi_e_funzioni() -> None:
    app = Application(config=Config({"APP_NAME": "prova"}))
    app.singleton(Contatore)
    schedule = Schedule()
    for target in (PulisciSessioni, PulisciAsync, funzione, funzione_async):
        schedule.call(target).run(app)
    assert app.resolve(Contatore).volte == 111
    assert LOG == ["pulite (prova)", "pulite async", "funzione async"]
    assert [task.description for task in schedule.tasks] == [
        "PulisciSessioni",
        "PulisciAsync",
        "funzione",
        "funzione_async",
    ]


def test_call_sbagliate() -> None:
    with pytest.raises(TypeError, match="deve avere un metodo handle"):
        Schedule().call(Contatore)
    with pytest.raises(TypeError, match="classe con handle\\(\\) o una funzione"):
        Schedule().call(42)  # type: ignore[arg-type]


def test_job_in_coda() -> None:
    app = Application(providers=[QueueProvider])
    task = Schedule().job(Saluta("Ada"), queue="mail")
    assert isinstance(task, JobTask) and task.description == "Saluta"
    with app.override(Queue, FakeQueue()) as coda:
        task.run(app)
        task.run(app)
    coda.assert_pushed_times(Saluta, 2)
    coda.assert_pushed(Saluta, lambda job: job.nome == "Ada", queue="mail")


def test_job_senza_coda_o_che_non_e_un_job() -> None:
    with pytest.raises(LookupError, match="aggiungi QueueProvider"):
        Schedule().job(Saluta("Ada")).run(Application())
    with pytest.raises(TypeError, match="non è un job"):
        Schedule().job(object())  # type: ignore[arg-type]


def test_i_tipi_delle_attivita() -> None:
    schedule = Schedule()
    assert isinstance(schedule.command("prova:esci 0"), CommandTask)
    assert isinstance(schedule.call(funzione), CallTask)
