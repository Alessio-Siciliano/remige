"""Test del modulo mail: scelta del driver, messaggi, invio SMTP (simulato) e FakeMailer."""

from __future__ import annotations

import logging
import smtplib
from unittest import mock

import pytest

from remige import Application, Config, ConfigError, LogProvider, MailProvider
from remige.modules.mail import (
    Attachment,
    FakeMailer,
    LogMailer,
    Mailer,
    Message,
    SmtpMailer,
    mailer_from_config,
)


class Benvenuto:
    """Un servizio che dipende dall'interfaccia, non da un'implementazione."""

    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def invia(self, email: str) -> None:
        self.mailer.send(Message(to=email, subject="Benvenuto!", text="Ciao!"))


@pytest.fixture
def smtp_finto(monkeypatch: pytest.MonkeyPatch) -> mock.MagicMock:
    """Sostituisce ``smtplib.SMTP``: nessuna connessione vera."""
    finto = mock.MagicMock()
    monkeypatch.setattr(smtplib, "SMTP", finto)
    return finto


@pytest.fixture
def smtp_ssl_finto(monkeypatch: pytest.MonkeyPatch) -> mock.MagicMock:
    """Sostituisce ``smtplib.SMTP_SSL``: nessuna connessione vera."""
    finto = mock.MagicMock()
    monkeypatch.setattr(smtplib, "SMTP_SSL", finto)
    return finto


def test_driver_predefinito_e_log(caplog: pytest.LogCaptureFixture) -> None:
    app = Application(providers=[MailProvider], config=Config({}))
    assert isinstance(app.resolve(Mailer), LogMailer)
    with caplog.at_level(logging.INFO, logger="remige.mail"):
        app.resolve(Benvenuto).invia("ada@example.com")
    record = [r for r in caplog.records if r.name == "remige.mail" and r.levelno >= logging.INFO]
    assert record
    assert "ada@example.com" in record[0].getMessage()


def test_log_mailer_usa_il_logger_dell_applicazione() -> None:
    app = Application(providers=[LogProvider, MailProvider], config=Config({"LOG_NAME": "remige-test-mail"}))
    mailer = app.resolve(Mailer)
    assert isinstance(mailer, LogMailer)
    assert mailer.log is app.resolve(logging.Logger)


def test_driver_smtp_dalle_impostazioni() -> None:
    config = Config({"MAIL_DRIVER": "smtp", "MAIL_HOST": "smtp.example.com", "MAIL_PORT": "2525"})
    mailer = mailer_from_config(config)
    assert isinstance(mailer, SmtpMailer)
    assert (mailer.host, mailer.port, mailer.starttls) == ("smtp.example.com", 2525, True)


@pytest.mark.parametrize(
    ("impostazioni", "messaggio"),
    [
        ({"MAIL_DRIVER": "smtp"}, "MAIL_HOST"),
        ({"MAIL_DRIVER": "piccione"}, "piccione"),
    ],
    ids=["smtp-senza-host", "driver-sconosciuto"],
)
def test_driver_smtp_senza_host_e_driver_sconosciuto(impostazioni: dict[str, str], messaggio: str) -> None:
    with pytest.raises(ConfigError, match=messaggio):
        mailer_from_config(Config(impostazioni))


@pytest.mark.parametrize(
    "impostazioni",
    [{"MAIL_DRIVER": "smtp"}, {"MAIL_DRIVER": "piccione"}],
    ids=["smtp-senza-host", "driver-sconosciuto"],
)
def test_errori_di_configurazione_fermano_l_avvio(impostazioni: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        Application(providers=[MailProvider], config=Config(impostazioni))


def test_fake_mailer_nei_test() -> None:
    app = Application(providers=[MailProvider], config=Config({}))
    fake = FakeMailer()
    app.instance(Mailer, fake)  # sostituisce il mailer vero

    app.resolve(Benvenuto).invia("ada@example.com")

    assert [m.subject for m in fake.sent_to("ada@example.com")] == ["Benvenuto!"]


def test_messaggio_completo() -> None:
    message = Message(
        to=["ada@example.com", "bob@example.com"],
        subject="Report",
        text="In allegato",
        html="<p>In allegato</p>",
        cc=["capo@example.com"],
        bcc=["archivio@example.com"],
        attachments=[Attachment("report.zip", b"PK...", "application/zip")],
    )
    email = message.to_email(default_sender="noreply@example.com")

    assert email["From"] == "noreply@example.com"
    assert email["To"] == "ada@example.com, bob@example.com"
    assert email["Bcc"] is None  # i destinatari nascosti non compaiono nelle intestazioni
    assert len(message.recipients) == 4
    assert [a.get_filename() for a in email.iter_attachments()] == ["report.zip"]


def test_smtp_invia_con_starttls_e_login(smtp_finto: mock.MagicMock) -> None:
    mailer = SmtpMailer("smtp.example.com", 587, username="utente", password="segreta", sender="app@x.it")
    mailer.send(Message(to="ada@example.com", subject="Ciao", text="Testo", bcc=["b@x.it"]))

    smtp = smtp_finto.return_value.__enter__.return_value
    smtp_finto.assert_called_once_with("smtp.example.com", 587, timeout=10.0)
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with("utente", "segreta")
    email = smtp.send_message.call_args.args[0]
    assert email["From"] == "app@x.it"
    assert smtp.send_message.call_args.kwargs["to_addrs"] == ["ada@example.com", "b@x.it"]


def test_smtp_con_ssl_diretto_senza_starttls_ne_login(smtp_ssl_finto: mock.MagicMock) -> None:
    mailer = SmtpMailer("smtp.example.com", port=465, use_ssl=True)
    mailer.send(Message(to="ada@example.com", subject="Ciao", text="Testo", reply_to="r@x.it"))

    connessione = smtp_ssl_finto.return_value.__enter__.return_value
    connessione.starttls.assert_not_called()
    connessione.login.assert_not_called()
    email = connessione.send_message.call_args.args[0]
    assert email["Reply-To"] == "r@x.it"
    assert email["From"] is None


def test_login_smtp_in_chiaro_rifiutato() -> None:
    in_chiaro = {
        "MAIL_DRIVER": "smtp",
        "MAIL_HOST": "smtp.example.com",
        "MAIL_USERNAME": "ada",
        "MAIL_PASSWORD": "segreta",
        "MAIL_STARTTLS": "false",
    }
    with pytest.raises(ConfigError, match="in chiaro"):
        mailer_from_config(Config(in_chiaro))
    # cifrato con SSL diretto, o in chiaro ma per scelta esplicita: ammesso
    assert isinstance(mailer_from_config(Config({**in_chiaro, "MAIL_SSL": "true"})), SmtpMailer)
    permesso = mailer_from_config(Config({**in_chiaro, "MAIL_INSECURE_LOGIN": "true"}))
    assert isinstance(permesso, SmtpMailer)
    # senza utente non c'è password da proteggere
    assert isinstance(SmtpMailer("localhost", port=1025, starttls=False), SmtpMailer)
