"""Il Mailer: impostazioni, trasporti, eventi, coda, Storage, invio async e a gruppi."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from remige import (
    Application,
    Config,
    ConfigError,
    DatabaseProvider,
    EventsProvider,
    MailProvider,
    QueueProvider,
    ServiceProvider,
    StorageProvider,
)
from remige.modules.mail import (
    Address,
    Attachment,
    FailoverTransport,
    FileTransport,
    InvalidMessage,
    LogTransport,
    Mailer,
    MailError,
    MailSending,
    MailSent,
    Message,
    SmtpTransport,
    Transport,
    mailer_from_config,
    smtp_transports,
)
from remige.modules.mail.job import SendMail
from remige.modules.queue import Queue, Worker, WorkerOptions
from remige.modules.queue.payload import dumps, loads
from remige.modules.queue.queues import DatabaseQueue
from remige.modules.storage import Storage

from ...helpers import campi_del_log, righe_del_log
from .smtp_server import FakeSmtpServer

PDF = b"%PDF-1.7"
#: quello che hanno visto i listener di questo modulo.
VISTI: list[str] = []


class Registra(Transport):
    """Un trasporto che tiene le email, conta le sessioni e può fallire a comando."""

    def __init__(self, errori: Sequence[Exception] = ()) -> None:
        self.inviate: list[Message] = []
        self.sessioni = 0
        self.errori = list(errori)

    def send(self, message: Message) -> Sequence[str] | None:
        if self.errori:
            raise self.errori.pop(0)
        self.inviate.append(message)
        return ("rifiutato@example.com",) if "rifiutato@example.com" in message.recipients else None

    @contextmanager
    def session(self) -> Iterator[Any]:
        self.sessioni += 1
        yield self.send


def email(**campi: Any) -> Message:
    valori: dict[str, Any] = {"to": "ada@example.com", "subject": "Prova", "text": "Ciao"}
    valori.update(campi)
    return Message(**valori)


def app_con(*providers: type[ServiceProvider], **impostazioni: str) -> Application:
    return Application(providers=[MailProvider, *providers], config=Config(impostazioni))


# -- il provider e le impostazioni -----------------------------------------------------------------


def test_il_default_e_il_log() -> None:
    mailer = app_con().resolve(Mailer)
    assert isinstance(mailer.transport, LogTransport)
    assert mailer.transport.log.name == "app"  # il logger dell'applicazione, sempre acceso
    assert (mailer.sender, mailer.reply_to, mailer.to_override, mailer.queue_name) == (None, (), (), None)


def test_le_impostazioni_generali() -> None:
    mailer = app_con(
        MAIL_FROM="Negozio <noreply@negozio.it>",
        MAIL_REPLY_TO="aiuto@negozio.it",
        MAIL_TO_OVERRIDE="qa@negozio.it, test@negozio.it",
        MAIL_QUEUE="mail",
    ).resolve(Mailer)
    assert mailer.sender == Address("noreply@negozio.it", "Negozio")
    assert mailer.reply_to == (Address("aiuto@negozio.it"),)
    assert mailer.to_override == (Address("qa@negozio.it"), Address("test@negozio.it"))
    assert mailer.queue_name == "mail"


@pytest.mark.parametrize(
    ("impostazioni", "errore"),
    [
        (
            {"MAIL_DRIVER": "sendgrid"},
            "MAIL_DRIVER 'sendgrid' non valido. Ammessi: log, smtp, file, failover.",
        ),
        ({"MAIL_DRIVER": "smtp"}, "MAIL_HOST"),
        ({"MAIL_FROM": "noreply"}, "MAIL_FROM non valido: 'noreply' non è un indirizzo email"),
        ({"MAIL_REPLY_TO": "a@"}, "MAIL_REPLY_TO non valido"),
        ({"MAIL_TO_OVERRIDE": "qa"}, "MAIL_TO_OVERRIDE non valido"),
        ({"MAIL_DRIVER": "failover"}, "almeno due trasporti"),
        ({"MAIL_DRIVER": "failover", "MAIL_FAILOVER": "smtp"}, "almeno due trasporti"),
        ({"MAIL_DRIVER": "failover", "MAIL_FAILOVER": "log,failover"}, "'failover' non va bene"),
        ({"MAIL_DRIVER": "failover", "MAIL_FAILOVER": "log,Riserva-2"}, "'riserva-2' non va bene"),
        ({"MAIL_DRIVER": "failover", "MAIL_FAILOVER": "log,riserva"}, "MAIL_RISERVA_HOST"),
        (
            {"MAIL_DRIVER": "smtp", "MAIL_HOST": "h", "MAIL_USERNAME": "io", "MAIL_STARTTLS": "false"},
            "senza cifratura",
        ),
    ],
)
def test_impostazioni_sbagliate_fermano_l_avvio(impostazioni: dict[str, str], errore: str) -> None:
    with pytest.raises(ConfigError, match=errore):
        app_con(**impostazioni)


def test_smtp_dalle_impostazioni() -> None:
    mailer = app_con(
        MAIL_DRIVER="SMTP",
        MAIL_HOST="smtp.example.com",
        MAIL_PORT="465",
        MAIL_USERNAME="io",
        MAIL_PASSWORD="segreta",
        MAIL_SSL="true",
        MAIL_STARTTLS="false",
        MAIL_TIMEOUT="3.5",
    ).resolve(Mailer)
    smtp = mailer.transport
    assert isinstance(smtp, SmtpTransport)
    assert (smtp.host, smtp.port, smtp.username, smtp.password) == ("smtp.example.com", 465, "io", "segreta")
    assert (smtp.use_ssl, smtp.starttls, smtp.timeout, smtp.name) == (True, False, 3.5, "smtp")
    assert smtp_transports(smtp) == [smtp]
    default = app_con(MAIL_DRIVER="smtp", MAIL_HOST="h", MAIL_USERNAME="").resolve(Mailer).transport
    assert isinstance(default, SmtpTransport)
    assert (default.port, default.username, default.starttls, default.timeout) == (587, None, True, 10.0)


def test_failover_dalle_impostazioni(tmp_path: Path) -> None:
    mailer = app_con(
        MAIL_DRIVER="failover",
        MAIL_FAILOVER="smtp, riserva, file, log",
        MAIL_HOST="a.example.com",
        MAIL_RISERVA_HOST="b.example.com",
        MAIL_RISERVA_PORT="2525",
        MAIL_PATH=str(tmp_path),
    ).resolve(Mailer)
    failover = mailer.transport
    assert isinstance(failover, FailoverTransport)
    primo, riserva, file, log = failover.transports
    assert isinstance(primo, SmtpTransport) and primo.host == "a.example.com"
    assert isinstance(riserva, SmtpTransport) and (riserva.host, riserva.port, riserva.name) == (
        "b.example.com",
        2525,
        "riserva",
    )
    assert isinstance(file, FileTransport) and file.directory == tmp_path
    assert isinstance(log, LogTransport)
    assert smtp_transports(failover) == [primo, riserva]
    assert smtp_transports(log) == []
    assert failover.describe() == (
        "failover: smtp (a.example.com:587) → riserva (b.example.com:2525) "
        f"→ file (in {tmp_path}, non partono) → log (le email finiscono nel log, non partono)"
    )


def test_usa_il_logger_dell_applicazione() -> None:
    mailer = app_con(LOG_NAME="negozio-mail").resolve(Mailer)
    assert isinstance(mailer.transport, LogTransport)
    assert mailer.transport.log.name == "negozio-mail"


def test_mailer_from_config_da_solo() -> None:
    mailer = mailer_from_config(
        Config({"MAIL_DRIVER": "file", "MAIL_PATH": "x"}), Application(config=Config({}))
    )
    assert isinstance(mailer.transport, FileTransport)


def test_il_comando_mail_test_e_registrato() -> None:
    assert "mail:test" in app_con().console.commands


# -- preparare --------------------------------------------------------------------------------------


def test_prepare_mette_mittente_risposta_e_message_id() -> None:
    mailer = Mailer(Registra(), sender="Negozio <noreply@negozio.it>", reply_to="aiuto@negozio.it")
    pronta = mailer.prepare(email())
    assert pronta.sender == Address("noreply@negozio.it", "Negozio")
    assert pronta.reply_to == (Address("aiuto@negozio.it"),)
    assert str(pronta.message_id).endswith("@negozio.it>")
    sua = mailer.prepare(email(sender="altro@x.it", reply_to="r@x.it", message_id="<1@x.it>"))
    assert (sua.sender, sua.reply_to, sua.message_id) == (
        Address("altro@x.it"),
        (Address("r@x.it"),),
        "<1@x.it>",
    )
    assert Mailer(Registra()).prepare(email()).message_id.endswith("@localhost>")  # type: ignore[union-attr]
    with pytest.raises(TypeError, match="invia un Message, non dict"):
        mailer.prepare({"to": "ada@example.com"})  # type: ignore[arg-type]


def test_to_override_manda_tutto_a_un_indirizzo() -> None:
    trasporto = Registra()
    mailer = Mailer(trasporto, to_override="qa@negozio.it")
    mailer.send(email(to="Ada <ada@example.com>", cc="bob@example.com", bcc="segreto@example.com"))
    [inviata] = trasporto.inviate
    assert inviata.recipients == ["qa@negozio.it"]
    assert inviata.headers == {
        "X-Remige-Original-To": "Ada <ada@example.com>",
        "X-Remige-Original-Cc": "bob@example.com",
    }
    mailer.send(email(to=(), bcc="segreto@example.com"))
    assert trasporto.inviate[1].headers == {"X-Remige-Original-To": "(nessuno)"}
    assert mailer.prepare(email(), override=False).recipients == ["ada@example.com"]


# -- inviare ----------------------------------------------------------------------------------------


def test_send_legge_gli_allegati_e_restituisce_l_email(tmp_path: Path) -> None:
    file = tmp_path / "fattura.pdf"
    file.write_bytes(PDF)
    trasporto = Registra()
    inviata = Mailer(trasporto, sender="noreply@negozio.it").send(
        email(attachments=[Attachment.from_path(file)])
    )
    assert inviata is not None and inviata.attachments[0].content is None  # restituita senza i byte
    assert trasporto.inviate[0].attachments[0].content == PDF  # il trasporto li riceve
    assert trasporto.inviate[0].message_id == inviata.message_id


def test_destinatari_rifiutati_un_error_solo() -> None:
    # nessuna eccezione (Ada l'ha avuta): l'unico a dirlo è il log, una volta sola
    with righe_del_log("remige") as righe:
        Mailer(Registra()).send(email(to=["ada@example.com", "rifiutato@example.com"], subject="Fattura"))
    # quanti, non chi: gli indirizzi sono dati personali
    assert [riga for riga in righe if riga.startswith("ERROR")] == [
        'ERROR Email "Fattura": 1 destinatario rifiutato dal server (gli indirizzi sono in MailSent.refused)'
    ]
    assert "rifiutato@example.com" not in "".join(righe)


def test_send_many_una_sessione() -> None:
    trasporto = Registra()
    inviate = Mailer(trasporto).send_many([email(subject=f"N. {numero}") for numero in range(3)])
    assert [m.subject for m in inviate] == ["N. 0", "N. 1", "N. 2"]
    assert trasporto.sessioni == 1
    assert Mailer(trasporto).send_many([]) == []


def test_send_many_dice_quante_sono_partite() -> None:
    class TerzaRotta(Registra):
        def send(self, message: Message) -> Sequence[str] | None:
            if message.subject == "N. 2":
                raise MailError("server giù", temporary=True, refused=["ada@example.com"])
            return super().send(message)

    mailer = Mailer(TerzaRotta())
    with pytest.raises(MailError, match=r"server giù \(inviate 2 di 3 prima dell'errore\)") as errore:
        mailer.send_many([email(subject=f"N. {numero}") for numero in range(3)])
    assert errore.value.temporary is True
    assert errore.value.refused == ("ada@example.com",)  # chi riceve l'errore li trova ancora
    with pytest.raises(MailError, match="^server giù$"):
        mailer.send(email(subject="N. 2"))


def test_send_async() -> None:
    trasporto = Registra()
    inviata = asyncio.run(Mailer(trasporto).send_async(email()))
    assert inviata is not None and trasporto.inviate == [inviata]


# -- gli eventi -------------------------------------------------------------------------------------


class Annota:
    def handle(self, evento: MailSending | MailSent) -> None:
        VISTI.append(f"{type(evento).__name__}: {evento.message.subject}")


class Ferma:
    def handle(self, evento: MailSending) -> None:
        if "segreto" in evento.message.subject:
            evento.cancel()


class Prefisso:
    def handle(self, evento: MailSending) -> None:
        evento.message = replace(evento.message, subject=f"[STAGING] {evento.message.subject}")


class AnnotaAsync:
    async def handle(self, evento: MailSent) -> None:
        VISTI.append(f"async {evento.message.subject} rifiutati={list(evento.refused)}")


class Ascoltatori(ServiceProvider):
    listen = {MailSending: [Ferma, Prefisso, Annota], MailSent: [Annota]}


class AscoltatoriAsync(ServiceProvider):
    listen = {MailSending: [Ferma], MailSent: [AnnotaAsync]}


@pytest.fixture(autouse=True)
def _visti() -> Iterator[None]:
    VISTI.clear()
    yield
    VISTI.clear()


def con_eventi(provider: type[ServiceProvider], trasporto: Transport) -> Mailer:
    app = Application(providers=[EventsProvider, MailProvider, provider], config=Config({}))
    mailer = Mailer(trasporto, app=app)
    app.instance(Mailer, mailer)
    return mailer


def test_mail_sending_cambia_e_mail_sent_vede() -> None:
    trasporto = Registra()
    inviata = con_eventi(Ascoltatori, trasporto).send(email(subject="Fattura"))
    assert inviata is not None and inviata.subject == "[STAGING] Fattura"
    assert trasporto.inviate[0].subject == "[STAGING] Fattura"
    assert VISTI == ["MailSending: [STAGING] Fattura", "MailSent: [STAGING] Fattura"]


def test_mail_sending_ferma(caplog: pytest.LogCaptureFixture) -> None:
    trasporto = Registra()
    mailer = con_eventi(Ascoltatori, trasporto)
    with caplog.at_level(logging.INFO, logger="remige.mail"):
        assert mailer.send(email(subject="Dato segreto")) is None
    assert trasporto.inviate == [] and trasporto.sessioni == 0  # nemmeno una connessione
    assert 'Email "Dato segreto": fermata da un listener di MailSending, non inviata' in caplog.text
    inviate = mailer.send_many([email(subject="segreto 1"), email(subject="ok")])
    assert [m.subject for m in inviate] == ["[STAGING] ok"]


def test_eventi_async() -> None:
    trasporto = Registra()
    mailer = con_eventi(AscoltatoriAsync, trasporto)
    assert asyncio.run(mailer.send_async(email(subject="segreto"))) is None
    asyncio.run(mailer.send_async(email(subject="Ciao", to=["ada@example.com", "rifiutato@example.com"])))
    assert VISTI == ["async Ciao rifiutati=['rifiutato@example.com']"]


def test_senza_events_provider_nessun_evento() -> None:
    app = Application(providers=[MailProvider], config=Config({}))
    mailer = Mailer(Registra(), app=app)
    assert mailer._events() is None
    assert mailer.send(email()) is not None


# -- in coda ----------------------------------------------------------------------------------------


def test_queue_senza_coda_attiva() -> None:
    with pytest.raises(ConfigError, match="vuole il Mailer dell'applicazione"):
        Mailer(Registra()).queue(email())
    mailer = app_con().resolve(Mailer)
    with pytest.raises(
        ConfigError,
        match="(?s)mailer.queue\\(\\) mette l'email in coda, ma il modulo coda non è attivo.*QueueProvider",
    ):
        mailer.queue(email())


def test_queue_con_la_coda_sync_invia_subito() -> None:
    app = app_con(QueueProvider, MAIL_FROM="noreply@negozio.it", QUEUE_DRIVER="sync")
    trasporto = Registra()
    app.instance(Mailer, Mailer(trasporto, sender="noreply@negozio.it", app=app))
    in_coda = app.resolve(Mailer).queue(email(subject="Benvenuto"))
    [inviata] = trasporto.inviate
    assert inviata.subject == "Benvenuto"
    assert inviata.message_id == in_coda.message_id  # deciso alla messa in coda
    asyncio.run(app.resolve(Mailer).queue_async(email(subject="Async")))
    assert trasporto.inviate[-1].subject == "Async"


def test_il_job_passa_da_json_e_ritorno() -> None:
    messaggio = Mailer(Registra(), sender="Négozio <noreply@negozio.it>").prepare(
        email(
            to="Ada <ada@example.com>",
            cc="c@caffè.it",
            html="<p>Ciao</p>",
            attachments=[
                Attachment("a.pdf", PDF),
                Attachment.from_storage("f/1.pdf"),
                Attachment.inline("logo", b"\x89PNG\r\n\x1a\n"),
            ],
            headers={"X-A": "1"},
            unsubscribe="https://x.it/u",
            tags=["fatture"],
        ),
        override=False,
    )
    copia = loads(dumps(SendMail(messaggio)))
    assert isinstance(copia, SendMail) and copia.message == messaggio
    assert copia.description() == 'SendMail "Prova"'


@pytest.fixture
def app_coda(tmp_path: Path) -> Application:
    config = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "QUEUE_DRIVER": "database",
        "MIGRATIONS_PATH": str(tmp_path / "migrations"),
        "MAIL_FROM": "noreply@negozio.it",
        "MAIL_QUEUE": "mail",
    }
    app = Application(providers=[DatabaseProvider, QueueProvider, MailProvider], config=Config(config))
    assert app.console.run(["queue:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    return app


def lavora(app: Application, adesso: list[float]) -> list[str]:
    """Fa girare il worker sulla coda "mail"; restituisce le sue righe di log."""
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    worker = Worker(app, queue, clock=lambda: adesso[0], sleeper=lambda s: None)
    with righe_del_log("remige.queue") as righe:
        worker.run(WorkerOptions(stop_when_empty=True, queues=("mail",)))
    return righe


def test_queue_nel_database_riprova_gli_errori_temporanei(app_coda: Application) -> None:
    trasporto = Registra([MailError("server giù", temporary=True)])
    app_coda.instance(Mailer, Mailer(trasporto, sender="noreply@negozio.it", queue="mail", app=app_coda))
    app_coda.resolve(Mailer).queue(email(subject="Fattura"), delay=0)
    adesso = [time.time()]
    righe = lavora(app_coda, adesso)
    assert righe[-1].startswith('WARNING Job SendMail "Fattura": fallito (tentativo 1 di 3')
    assert righe[-1].endswith("riprovo tra 60 s: server giù")
    adesso[0] += 60
    righe = lavora(app_coda, adesso)
    assert righe[-1].startswith('INFO Job SendMail "Fattura": fatto in ')
    assert [m.subject for m in trasporto.inviate] == ["Fattura"]


@pytest.mark.parametrize(
    "errore",
    [MailError("indirizzo inesistente", temporary=False), InvalidMessage("allegato sparito")],
)
def test_queue_nel_database_non_riprova_gli_errori_definitivi(
    app_coda: Application, errore: Exception
) -> None:
    trasporto = Registra([errore])
    app_coda.instance(Mailer, Mailer(trasporto, sender="noreply@negozio.it", queue="mail", app=app_coda))
    app_coda.resolve(Mailer).queue(email(subject="Fattura"))
    with righe_del_log("remige") as tutte:
        righe = lavora(app_coda, [time.time()])
    assert righe[-1].startswith('ERROR Job SendMail "Fattura": fallito definitivamente (tentativo 1 di 3')
    assert trasporto.inviate == []
    # un errore solo in tutto il log di Remige: quello del worker, non anche quello del mailer
    assert [riga for riga in tutte if riga.startswith("ERROR")] == [righe[-1]]


def test_send_mail_should_retry() -> None:
    job = SendMail(email())
    assert job.should_retry(MailError("x", temporary=True)) is True
    assert job.should_retry(MailError("x", temporary=False)) is False
    assert job.should_retry(InvalidMessage("x")) is False
    assert job.should_retry(RuntimeError("x")) is True
    assert (job.tries, job.backoff) == (3, (60, 300, 900))


# -- allegati dallo Storage -------------------------------------------------------------------------


def test_allegato_dallo_storage() -> None:
    app = app_con(StorageProvider, STORAGE_DRIVER="memory")
    app.resolve(Storage).put("fatture/marzo.pdf", PDF)
    trasporto = Registra()
    Mailer(trasporto, app=app).send(email(attachments=[Attachment.from_storage("fatture/marzo.pdf")]))
    assert trasporto.inviate[0].attachments[0].content == PDF


def test_allegato_dallo_storage_senza_storage_provider() -> None:
    mailer = Mailer(Registra(), app=app_con())
    with pytest.raises(
        ConfigError, match="(?s)Attachment.from_storage\\(\\) legge l'allegato dallo Storage.*StorageProvider"
    ):
        mailer.send(email(attachments=[Attachment.from_storage("fatture/marzo.pdf")]))
    with pytest.raises(InvalidMessage, match="viene dallo Storage"):
        Mailer(Registra()).send(email(attachments=[Attachment.from_storage("fatture/marzo.pdf")]))


# -- log, file e failover ---------------------------------------------------------------------------


def test_log_transport(caplog: pytest.LogCaptureFixture) -> None:
    mailer = Mailer(LogTransport(), sender="Negozio <noreply@negozio.it>", reply_to="aiuto@negozio.it")
    with caplog.at_level(logging.INFO, logger="remige.mail"):
        mailer.send(
            email(
                to="Ada <ada@example.com>",
                cc="c@example.com",
                bcc="d@example.com",
                html="<p>Ciao Ada</p>",
                text=None,
                attachments=[
                    Attachment("fattura.pdf", PDF * 300),
                    Attachment.inline("logo", b"\x89PNG\r\n\x1a\n"),
                ],
                tags=["fatture"],
                message_id="<1@negozio.it>",
            )
        )
    assert caplog.records[-1].getMessage() == (
        "Email (non inviata, MAIL_DRIVER=log)\n"
        "  Da:         Negozio <noreply@negozio.it>\n"
        "  A:          Ada <ada@example.com>\n"
        "  Cc:         c@example.com\n"
        "  Ccn:        d@example.com\n"
        "  Rispondi a: aiuto@negozio.it\n"
        "  Oggetto:    Prova\n"
        "  Allegato:   fattura.pdf (application/pdf, 2 KB)\n"
        "  Allegato:   logo (inline, image/png, 8 B)\n"
        "  HTML:       sì, 15 caratteri\n"
        "  Tag:        fatture\n"
        "  Message-ID: <1@negozio.it>\n"
        "\n"
        "Ciao Ada"
    )
    with caplog.at_level(logging.INFO, logger="remige.mail"):
        Mailer(LogTransport()).send(email(attachments=[Attachment("grande.zip", b"x" * 3 * 1024 * 1024)]))
    assert "(nessun mittente: imposta MAIL_FROM)" in caplog.text
    assert "grande.zip (application/zip, 3.0 MB)" in caplog.text


def test_log_transport_da_solo(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="remige.mail"):
        LogTransport().send(email())  # senza Mailer: niente Message-ID
    assert "Message-ID" not in caplog.text and caplog.text.rstrip().endswith("Ciao")


def test_file_transport(tmp_path: Path) -> None:
    trasporto = FileTransport(tmp_path / "mail")
    Mailer(trasporto, sender="noreply@negozio.it").send(
        email(subject="Fattura è pronta!", bcc="segreto@example.com")
    )
    Mailer(trasporto).send(email(subject="???"))
    [prima, seconda] = sorted((tmp_path / "mail").iterdir())
    assert prima.name.endswith("-fattura-pronta.eml")
    assert seconda.name.endswith("-email.eml")
    contenuto = prima.read_text()
    assert "Bcc: segreto@example.com" in contenuto  # nel file sì, per controllarlo
    assert "From: noreply@negozio.it" in contenuto


def test_ogni_riga_delle_email_ha_i_suoi_campi(tmp_path: Path) -> None:
    with campi_del_log("remige.mail") as campi:
        con_eventi(Ascoltatori, Registra()).send(email(subject="Dato segreto"))  # fermata
        Mailer(LogTransport()).send(email(subject="Nel log"))
        Mailer(FileTransport(tmp_path)).send(email(subject="Nel file"))
        Mailer(FailoverTransport([Registra([MailError("giù", temporary=True)]), Registra()])).send(
            email(subject="Riserva")
        )
        Mailer(Registra()).send(email(to=["ada@example.com", "rifiutato@example.com"], subject="Fattura"))

    [file] = tmp_path.iterdir()
    assert campi == [
        {"event.name": "remige.mail.cancelled", "remige.mail.subject": "Dato segreto"},
        {"event.name": "remige.mail.logged", "remige.mail.subject": "Nel log"},
        {"event.name": "remige.mail.saved", "remige.mail.subject": "Nel file", "remige.mail.file": str(file)},
        {
            "event.name": "remige.mail.failover",
            "remige.mail.subject": "Riserva",
            "remige.mail.transport": "Registra",
        },
        {"event.name": "remige.mail.refused", "remige.mail.subject": "Fattura", "remige.mail.refused": 1},
    ]


def test_failover_passa_al_successivo(caplog: pytest.LogCaptureFixture) -> None:
    rotto, buono = Registra([MailError("giù", temporary=True)]), Registra()
    failover = FailoverTransport([rotto, buono])
    with caplog.at_level(logging.WARNING, logger="remige.mail"):
        Mailer(failover).send(email())
    assert len(buono.inviate) == 1
    assert 'Email "Prova": invio con Registra non riuscito, provo il successivo: giù' in caplog.text
    assert "ERROR" not in caplog.text  # il secondo l'ha inviata: niente da segnalare come errore


def test_un_email_non_partita_non_scrive_error_la_scrive_chi_la_riceve() -> None:
    # il mailer solleva MailError e basta: un ERROR qui sarebbe un doppione di quello di chi la riceve
    failover = FailoverTransport(
        [Registra([MailError("uno", temporary=True)]), Registra([MailError("due", temporary=True)])]
    )
    with righe_del_log("remige") as righe, pytest.raises(MailError):
        Mailer(failover).send(email(subject="Fattura"))
    assert righe == [
        'WARNING Email "Fattura": invio con Registra non riuscito, provo il successivo: uno',
        'WARNING Email "Fattura": invio con Registra non riuscito: due',  # l'ultimo: non c'è un successivo
    ]


def test_failover_tutti_falliti() -> None:
    failover = FailoverTransport([Registra([MailError("uno", temporary=False)]), Registra([OSError("due")])])
    with pytest.raises(
        MailError, match="Nessun trasporto ha inviato l'email. Registra: uno; Registra: due"
    ) as errore:
        failover.send(email())
    assert errore.value.temporary is True  # il secondo si poteva riprovare
    definitivo = FailoverTransport(
        [Registra([MailError("a", temporary=False)]), Registra([MailError("b", temporary=False)])]
    )
    with pytest.raises(MailError) as errore:
        definitivo.send(email())
    assert errore.value.temporary is False
    assert errore.value.refused == ()


def test_failover_tiene_i_rifiutati_dell_ultimo() -> None:
    failover = FailoverTransport(
        [
            Registra([MailError("uno", temporary=False, refused=["bob@example.com"])]),
            Registra([MailError("due", temporary=False, refused=["ada@example.com"])]),
        ]
    )
    with pytest.raises(MailError) as errore:
        failover.send(email())
    assert errore.value.refused == ("ada@example.com",)  # la risposta che ha deciso


def test_failover_non_insiste_con_un_messaggio_sbagliato() -> None:
    secondo = Registra()
    with pytest.raises(InvalidMessage):
        FailoverTransport([Registra([InvalidMessage("rotto")]), secondo]).send(email())
    assert secondo.inviate == []
    with pytest.raises(ValueError, match="almeno due trasporti"):
        FailoverTransport([Registra()])


def test_transport_base() -> None:
    trasporto = Registra()
    assert trasporto.describe() == "Registra"
    with Transport.session(trasporto) as invia:  # la sessione di base: send, una per volta
        invia(email())
    assert len(trasporto.inviate) == 1


def test_failover_con_smtp_vero(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_mail = (421, "occupato")
    riserva = FakeSmtpServer().start()
    try:
        mailer = app_con(
            MAIL_DRIVER="failover",
            MAIL_FAILOVER="smtp,riserva",
            MAIL_FROM="noreply@negozio.it",
            MAIL_HOST=smtp_server.host,
            MAIL_PORT=str(smtp_server.port),
            MAIL_STARTTLS="false",
            MAIL_RISERVA_HOST=riserva.host,
            MAIL_RISERVA_PORT=str(riserva.port),
            MAIL_RISERVA_STARTTLS="false",
        ).resolve(Mailer)
        mailer.send(email(subject="Arriva lo stesso"))
        assert smtp_server.messages == []
        assert [m.email["Subject"] for m in riserva.messages] == ["Arriva lo stesso"]
    finally:
        riserva.stop()


def test_failover_dice_il_nome_del_server_una_volta(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_data = (421, "occupato")
    primo = SmtpTransport(smtp_server.host, smtp_server.port, starttls=False, timeout=5)
    riserva = SmtpTransport(smtp_server.host, smtp_server.port, starttls=False, timeout=5, name="riserva")
    server = f"{smtp_server.host}:{smtp_server.port}"
    with righe_del_log("remige.mail") as righe, pytest.raises(MailError) as errore:
        FailoverTransport([primo, riserva, Registra([OSError("rete giù")])]).send(
            email(subject="Fattura", sender="noreply@negozio.it")
        )
    occupato = "il server ha risposto 421 occupato."
    assert str(errore.value) == (
        f"Nessun trasporto ha inviato l'email. smtp ({server}): {occupato}; "
        f"riserva ({server}): {occupato}; Registra: rete giù"  # senza il nome nell'errore: lo aggiunge
    )
    poi = "non riuscito, provo il successivo"
    assert righe == [
        f'WARNING Email "Fattura": invio con smtp ({server}) {poi}: {occupato}',
        f'WARNING Email "Fattura": invio con riserva ({server}) {poi}: {occupato}',
        'WARNING Email "Fattura": invio con Registra non riuscito: rete giù',
    ]
