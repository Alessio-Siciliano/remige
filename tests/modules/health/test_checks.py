"""I controlli dei moduli di Remige: quando ci sono e cosa dicono."""

from __future__ import annotations

import smtplib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from remige import (
    Application,
    CacheProvider,
    Config,
    DatabaseProvider,
    HealthProvider,
    MailProvider,
    QueueProvider,
    ScheduleProvider,
    ServiceProvider,
    StorageProvider,
)
from remige.modules.cache import MemoryCache
from remige.modules.database import Database
from remige.modules.health import (
    FAIL,
    OK,
    WARN,
    CacheCheck,
    DatabaseCheck,
    Health,
    MailCheck,
    QueueCheck,
    SchedulerCheck,
    StorageCheck,
)
from remige.modules.mail import SmtpTransport
from remige.modules.queue import DatabaseQueue, Queue
from remige.modules.schedule import Schedule, Scheduler, ScheduleStore
from remige.modules.schedule.state import FAILED
from remige.modules.storage import MemoryStorage

from ..queue.sample import Greet

LUNEDI_8 = datetime(2026, 12, 14, 8, 0).astimezone()
ADESSO = int(LUNEDI_8.timestamp())


def niente() -> None:
    pass


class Attivita(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.call(niente).daily_at("08:00").name("backup")
        schedule.call(niente).hourly().name("ogni ora")
        schedule.call(niente).cron("0 0 31 2 *").name("mai")
        schedule.call(niente).every_minute().environments("production").name("solo in produzione")


def crea_app(tmp_path: Path, *providers: type[ServiceProvider], **impostazioni: str) -> Application:
    config = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "MIGRATIONS_PATH": str(tmp_path / "migrazioni"),
        "STORAGE_DRIVER": "memory",
        "QUEUE_DRIVER": "database",
        **impostazioni,
    }
    return Application(providers=[*providers, HealthProvider], config=Config(config))


def tutto(tmp_path: Path, **impostazioni: str) -> Application:
    """Un'app con tutti i moduli, le tabelle e le migrazioni eseguite."""
    app = crea_app(
        tmp_path,
        DatabaseProvider,
        StorageProvider,
        CacheProvider,
        QueueProvider,
        ScheduleProvider,
        MailProvider,
        Attivita,
        **impostazioni,
    )
    app.resolve(Scheduler).clock = lambda: LUNEDI_8
    for comando in (["queue:table"], ["schedule:table"], ["migrate", "--force"]):
        assert app.console.run(comando) == 0
    return app


def esiti(app: Application) -> dict[str, tuple[str, str]]:
    return {check.name: (check.status, check.detail) for check in app.resolve(Health).run().checks}


# -- quali ci sono --------------------------------------------------------------------------------


def test_i_controlli_dei_moduli_presenti(tmp_path: Path) -> None:
    app = tutto(tmp_path)
    controlli = app.resolve(Health).checks
    assert list(controlli) == ["database", "storage", "cache", "queue", "scheduler"]
    assert [nome for nome, c in controlli.items() if c.critical] == ["database", "storage"]


def test_senza_moduli_nessun_controllo(tmp_path: Path) -> None:
    app = crea_app(tmp_path, QueueProvider, ScheduleProvider, Attivita, QUEUE_DRIVER="sync")
    assert app.resolve(Health).checks == {}  # coda sync e scheduler senza database: niente da guardare


def test_lo_scheduler_senza_attivita_non_si_controlla(tmp_path: Path) -> None:
    app = crea_app(tmp_path, DatabaseProvider, ScheduleProvider)
    assert list(app.resolve(Health).checks) == ["database"]


def test_la_mail_solo_se_chiesta_e_con_smtp(tmp_path: Path) -> None:
    def controlli(**impostazioni: str) -> list[str]:
        return list(crea_app(tmp_path, MailProvider, **impostazioni).resolve(Health).checks)

    smtp = {"MAIL_DRIVER": "smtp", "MAIL_HOST": "smtp.example.com"}
    assert controlli(**smtp) == []
    assert controlli(HEALTH_MAIL="true") == []  # MAIL_DRIVER=log: niente server da guardare
    assert controlli(HEALTH_MAIL="true", **smtp) == ["mail"]
    failover = {"MAIL_DRIVER": "failover", "MAIL_FAILOVER": "log,smtp", **smtp}
    assert controlli(HEALTH_MAIL="true", **failover) == ["mail"]  # i server SMTP del failover
    assert controlli(HEALTH_MAIL="true", MAIL_DRIVER="failover", MAIL_FAILOVER="log,file") == []


def test_tutto_in_ordine(tmp_path: Path) -> None:
    assert esiti(tutto(tmp_path)) == {
        "database": (OK, "risponde (sqlite)"),
        "storage": (OK, "scrive e cancella"),
        "cache": (OK, "salva e rilegge"),
        "queue": (OK, "0 in attesa, nessuno fallito"),
        "scheduler": (OK, "3 attività in orario"),  # le attività appena comparse sono in orario
    }


# -- database -------------------------------------------------------------------------------------


def test_database_con_migrazioni_da_eseguire(tmp_path: Path) -> None:
    app = tutto(tmp_path)
    assert app.console.run(["make:migration", "aggiungi_ordini"]) == 0
    assert esiti(app)["database"] == (WARN, "risponde, ma 1 migrazione da eseguire: remige migrate")
    assert app.console.run(["make:migration", "aggiungi_clienti"]) == 0
    assert esiti(app)["database"][1].endswith("2 migrazioni da eseguire: remige migrate")


def test_database_con_migrazioni_illeggibili(tmp_path: Path) -> None:
    app = crea_app(tmp_path, DatabaseProvider)
    (tmp_path / "migrazioni").mkdir()
    (tmp_path / "migrazioni" / "nome con spazi.py").write_text("")
    stato, dettaglio = esiti(app)["database"]
    assert stato == WARN and dettaglio.startswith("risponde, ma non riesco a leggere le migrazioni (")


def test_database_che_non_risponde(tmp_path: Path) -> None:
    app = crea_app(tmp_path, DatabaseProvider, DATABASE_URL=f"sqlite:///{tmp_path / 'manca' / 'db.sqlite3'}")
    stato, dettaglio = esiti(app)["database"]
    assert stato == FAIL and dettaglio.startswith("OperationalError: ")


# -- storage e cache ------------------------------------------------------------------------------


class StorageSbadato(MemoryStorage):
    def get(self, path: str) -> bytes:
        return b"altro"


class CacheSmemorata(MemoryCache):
    def get(self, key: str, default: Any = None) -> Any:
        return default


def test_storage_e_cache_che_sbagliano() -> None:
    storage = StorageSbadato()
    assert StorageCheck(storage).check().status == FAIL
    assert storage.files() == []  # il file di prova si cancella comunque
    assert StorageCheck(MemoryStorage()).check().status == OK
    assert CacheCheck(CacheSmemorata()).check().detail == "non restituisce il valore appena salvato"


# -- coda -----------------------------------------------------------------------------------------


def coda(app: Application) -> DatabaseQueue:
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    return queue


def messo_in_coda(queue: DatabaseQueue, nome: str) -> int:
    """Mette in coda un job e restituisce quando è diventato disponibile (secondi Unix)."""
    queue.push(Greet(nome))
    db = queue.database.connect()
    try:
        return int(db.fetch_value("SELECT MAX(available_at) FROM jobs"))
    finally:
        db.close()


def test_coda_in_ritardo_bloccata_e_con_falliti(tmp_path: Path) -> None:
    app = tutto(tmp_path)
    queue = coda(app)
    adesso = messo_in_coda(queue, "Ada")
    queue.push(Greet("Alan"), delay=3600)  # non ancora disponibile: non è in ritardo
    # letto dal database: Alan può essere messo in coda un secondo dopo Ada
    db = queue.database.connect()
    alan = int(db.fetch_value("SELECT MAX(available_at) FROM jobs"))
    db.close()
    assert alan >= adesso + 3600
    assert QueueCheck(queue, 300, clock=lambda: adesso).check().detail == "1 in attesa, nessuno fallito"
    assert QueueCheck(queue, 300, clock=lambda: adesso + 301).check().status == WARN

    db = queue.database.connect()
    preso = queue.reserve(db, ["default"], now=adesso)
    assert preso is not None
    queue.fail(db, preso, "giù", now=adesso)  # Ada fallisce
    preso = queue.reserve(db, ["default"], now=alan)  # Alan, preso e mai finito
    assert preso is not None
    db.close()
    risultato = QueueCheck(queue, 300, clock=lambda: alan + 91).check()
    assert risultato.status == WARN
    assert risultato.detail.split("; ") == [
        "1 job preso da un worker e non finito da più di 90 s: un worker si è fermato a metà?",
        "1 job fallito: remige queue:failed",
    ]


def test_coda_piu_job_bloccati_e_falliti(tmp_path: Path) -> None:
    app = tutto(tmp_path)
    queue = coda(app)
    adesso = max(messo_in_coda(queue, nome) for nome in ("Ada", "Alan", "Grace", "Linus"))
    db = queue.database.connect()
    for _ in range(2):
        preso = queue.reserve(db, ["default"], now=adesso)
        assert preso is not None
        queue.fail(db, preso, "giù")
    for _ in range(2):
        queue.reserve(db, ["default"], now=adesso)
    db.close()
    dettaglio = QueueCheck(queue, 300, clock=lambda: adesso + 100).check().detail
    assert dettaglio.split("; ") == [
        "2 job presi da un worker e non finiti da più di 90 s: un worker si è fermato a metà?",
        "2 job falliti: remige queue:failed",
    ]


@pytest.mark.parametrize(
    ("secondi", "testo"),
    [(101, "101 s"), (600, "10 min"), (3 * 3600, "3 h")],
)
def test_coda_quanto_aspetta(tmp_path: Path, secondi: int, testo: str) -> None:
    app = tutto(tmp_path)
    queue = coda(app)
    adesso = messo_in_coda(queue, "Ada")
    risultato = QueueCheck(queue, max_wait=100, clock=lambda: adesso + secondi).check()
    assert risultato.detail == f"il job più vecchio aspetta da {testo} (soglia 100 s): i worker girano?"


def test_coda_senza_tabelle_avvisa(tmp_path: Path) -> None:
    app = crea_app(tmp_path, DatabaseProvider, QueueProvider, HEALTH_QUEUE_MAX_WAIT="60")
    stato, dettaglio = esiti(app)["queue"]
    assert stato == WARN and dettaglio.endswith("Le tabelle: remige queue:table")


# -- scheduler ------------------------------------------------------------------------------------


def scheduler_check(app: Application, adesso: datetime, ritardo: int = 180) -> SchedulerCheck:
    runner = app.resolve(Scheduler)
    assert runner.store is not None
    return SchedulerCheck(runner.schedule, runner.store, ritardo, lambda: adesso)


def test_scheduler_che_non_passa(tmp_path: Path) -> None:
    app = tutto(tmp_path)
    runner = app.resolve(Scheduler)
    ieri = LUNEDI_8 - timedelta(days=1)
    runner.run(ieri)  # le attività compaiono ieri alle 8, e il backup parte
    assert scheduler_check(app, ieri + timedelta(minutes=5)).check().status == OK

    # poi lo scheduler si ferma: alle 9:05 di ieri "ogni ora" non è passata
    risultato = scheduler_check(app, ieri + timedelta(hours=1, minutes=5)).check()
    ore_9 = (ieri + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    assert risultato.status == WARN
    assert risultato.detail == (
        f"'ogni ora' doveva partire alle {ore_9} e lo scheduler non è passato: "
        "schedule:run o schedule:work girano?"
    )
    # entro la tolleranza no: alle 9:02 è ancora presto per dirlo
    assert scheduler_check(app, ieri + timedelta(hours=1, minutes=2)).check().status == OK
    # oggi alle 8:05 mancano tutte e due
    assert scheduler_check(app, LUNEDI_8 + timedelta(minutes=5)).check().detail.count("non è passato") == 2


def test_scheduler_con_un_attivita_fallita(tmp_path: Path) -> None:
    app = tutto(tmp_path)
    runner = app.resolve(Scheduler)
    runner.run(LUNEDI_8)
    assert runner.store is not None
    chiave = next(task.key for task in runner.schedule.tasks if task.title == "backup")
    runner.store.finished(chiave, FAILED, 12, "disco pieno")
    risultato = scheduler_check(app, LUNEDI_8 + timedelta(minutes=5)).check()
    assert (risultato.status, risultato.detail) == (WARN, "'backup' è fallita l'ultima volta: disco pieno")


def test_scheduler_senza_tabella(tmp_path: Path) -> None:
    app = crea_app(tmp_path, DatabaseProvider, ScheduleProvider, Attivita)
    stato, dettaglio = esiti(app)["scheduler"]
    assert stato == WARN and "Create it with: remige schedule:table" in dettaglio


def test_scheduler_con_l_orologio_vero(tmp_path: Path) -> None:
    app = tutto(tmp_path)
    runner = app.resolve(Scheduler)
    assert runner.store is not None
    risultato = SchedulerCheck(runner.schedule, runner.store, 180).check()
    assert risultato.status == OK


# -- mail -----------------------------------------------------------------------------------------


class SmtpFinto:
    """Al posto di smtplib.SMTP: risponde al NOOP con il codice scelto."""

    codice = 250
    aperti: list[tuple[Any, ...]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        SmtpFinto.aperti.append((type(self).__name__, *args))

    def __enter__(self) -> SmtpFinto:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def noop(self) -> tuple[int, bytes]:
        return self.codice, b"servizio non disponibile"


class SmtpSslFinto(SmtpFinto):
    pass


def test_mail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smtplib, "SMTP", SmtpFinto)
    monkeypatch.setattr(smtplib, "SMTP_SSL", SmtpSslFinto)
    SmtpFinto.aperti = []
    server = SmtpTransport("smtp.example.com", 587)
    assert MailCheck(server).check().detail == "smtp.example.com:587 risponde"
    assert MailCheck(SmtpTransport("smtp.example.com", 465, use_ssl=True)).check().status == OK
    assert SmtpFinto.aperti == [
        ("SmtpFinto", "smtp.example.com", 587),
        ("SmtpSslFinto", "smtp.example.com", 465),
    ]
    monkeypatch.setattr(SmtpFinto, "codice", 421)
    risultato = MailCheck(server).check()
    assert (risultato.status, risultato.detail) == (
        FAIL,
        "smtp.example.com:587 risponde 421 servizio non disponibile",
    )


def test_mail_con_piu_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smtplib, "SMTP", SmtpFinto)
    primo, riserva = SmtpTransport("a.example.com"), SmtpTransport("b.example.com")
    assert (
        MailCheck([primo, riserva]).check().detail == "a.example.com:587 risponde, b.example.com:587 risponde"
    )

    def giu(self: SmtpTransport) -> tuple[int, str]:
        if self.host == "a.example.com":
            raise ConnectionRefusedError("rifiutata")
        return 250, "OK"

    monkeypatch.setattr(SmtpTransport, "ping", giu)
    risultato = MailCheck([primo, riserva]).check()  # la riserva funziona: solo un avviso
    assert (risultato.status, risultato.detail) == (
        WARN,
        "a.example.com:587 non risponde (rifiutata); b.example.com:587 risponde",
    )
    risultato = MailCheck([primo, primo]).check()
    assert risultato.status == FAIL
    with pytest.raises(ConnectionRefusedError):  # con un server solo, l'errore lo racconta Health
        MailCheck(primo).check()


def test_database_check_da_solo(tmp_path: Path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'db.sqlite3'}")
    config = Config({"MIGRATIONS_PATH": str(tmp_path / "nessuna")})
    assert DatabaseCheck(database, config).check().detail == "risponde (sqlite)"


def test_store_vuoto(tmp_path: Path) -> None:
    app = tutto(tmp_path)
    store = app.resolve(Scheduler).store
    assert isinstance(store, ScheduleStore) and store.states() == {}
