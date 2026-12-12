"""FakeMailer per i test, e il comando remige mail:test."""

from __future__ import annotations

import asyncio
import re
from datetime import timedelta
from pathlib import Path

import pytest

from remige import Application, Config, EventsProvider, MailProvider, ServiceProvider
from remige.modules.mail import (
    Address,
    Attachment,
    FakeMailer,
    InvalidMessage,
    Mailer,
    MailSending,
    Message,
    QueuedMail,
)

from .smtp_server import FakeSmtpServer


def email(**campi: object) -> Message:
    valori: dict[str, object] = {"to": "ada@example.com", "subject": "Benvenuta!", "text": "Ciao"}
    valori.update(campi)
    return Message(**valori)  # type: ignore[arg-type]


# -- FakeMailer --------------------------------------------------------------------------------------


def test_tiene_le_email_preparate() -> None:
    mailer = FakeMailer(sender="Negozio <noreply@negozio.it>", reply_to="aiuto@negozio.it")
    inviata = mailer.send(email(html="<p>Ciao <b>Ada</b></p>", text=None))
    assert mailer.sent == [inviata]
    assert inviata.sender == Address("noreply@negozio.it", "Negozio")
    assert inviata.reply_to == (Address("aiuto@negozio.it"),)
    assert inviata.text == "Ciao Ada"
    assert str(inviata.message_id).endswith("@negozio.it>")


def test_non_legge_gli_allegati(tmp_path: Path) -> None:
    file = tmp_path / "a.pdf"
    file.write_bytes(b"%PDF")
    mailer = FakeMailer()
    mailer.send(email(attachments=[Attachment.from_storage("x/y.pdf"), Attachment.from_path(file)]))
    assert [a.filename for a in mailer.sent[0].attachments] == ["y.pdf", "a.pdf"]


def test_send_many_async_e_coda() -> None:
    mailer = FakeMailer(to_override="qa@negozio.it")
    mailer.send_many([email(subject="Uno"), email(subject="Due")])
    asyncio.run(mailer.send_async(email(subject="Tre")))
    mailer.queue(email(subject="Dopo"), delay=timedelta(minutes=5), queue="mail")
    asyncio.run(mailer.queue_async(email(subject="Subito")))
    assert [m.subject for m in mailer.sent] == ["Uno", "Due", "Tre"]
    assert all(m.recipients == ["qa@negozio.it"] for m in mailer.sent)  # come il Mailer vero
    assert [(q.message.subject, q.delay, q.queue) for q in mailer.queued] == [
        ("Dopo", 300.0, "mail"),
        ("Subito", 0.0, None),
    ]
    assert mailer.queued[0].message.recipients == [
        "ada@example.com"
    ]  # in coda: l'override si applica all'invio
    assert isinstance(mailer.queued[0], QueuedMail)


def test_sent_to() -> None:
    mailer = FakeMailer()
    mailer.send(email(to="ada@example.com", cc="Bob <BOB@example.com>"))
    mailer.send(email(to="carla@example.com", bcc="ada@example.com"))
    assert len(mailer.sent_to("ada@example.com")) == 2
    assert len(mailer.sent_to(" bob@EXAMPLE.com")) == 1
    assert mailer.sent_to("nessuno@example.com") == []


def test_assert_sent() -> None:
    mailer = FakeMailer()
    mailer.send(email(subject="Benvenuta!", attachments=[Attachment("guida.pdf", b"%PDF")]))
    mailer.send(email(to="bob@example.com", subject="Benvenuto!"))
    assert len(mailer.assert_sent()) == 2
    [ada] = mailer.assert_sent(to="ada@example.com", subject="Benvenuta!")
    assert ada.subject == "Benvenuta!"
    mailer.assert_sent(where=lambda m: "guida.pdf" in [a.filename for a in m.attachments], times=1)
    mailer.assert_sent(times=2)
    mailer.assert_sent(to="nessuno@example.com", times=0)


def test_assert_sent_spiega_cosa_c_e() -> None:
    mailer = FakeMailer()
    mailer.send(email(subject="Benvenuta!"))
    with pytest.raises(
        AssertionError,
        match=re.escape(
            "Un'email inviata a bob@example.com con oggetto 'Ciao': nessuna. "
            "Ci sono: 'Benvenuta!' a ada@example.com."
        ),
    ):
        mailer.assert_sent(to="bob@example.com", subject="Ciao")
    with pytest.raises(
        AssertionError, match=re.escape("2 email inviata che rispetta la condizione: ne ho trovate 1.")
    ):
        mailer.assert_sent(where=lambda m: True, times=2)
    with pytest.raises(AssertionError, match="Ci sono: nessuna email."):
        FakeMailer().assert_sent()


def test_assert_nothing_sent_e_queued() -> None:
    mailer = FakeMailer()
    mailer.assert_nothing_sent()
    mailer.assert_nothing_queued()
    mailer.queue(email(subject="Fattura"))
    [fattura] = mailer.assert_queued(subject="Fattura", to="ada@example.com")
    assert fattura.subject == "Fattura"
    with pytest.raises(AssertionError, match="Un'email messa in coda con oggetto 'Altro': nessuna"):
        mailer.assert_queued(subject="Altro")
    with pytest.raises(
        AssertionError,
        match="Nessuna email doveva andare in coda, ce ne sono 1: 'Fattura' a ada@example.com.",
    ):
        mailer.assert_nothing_queued()
    mailer.send(email())
    with pytest.raises(AssertionError, match="Nessuna email doveva partire, ne sono partite 1: 'Benvenuta!'"):
        mailer.assert_nothing_sent()


def test_al_posto_del_mailer_vero() -> None:
    app = Application(providers=[MailProvider], config=Config({}))
    mailer = FakeMailer()
    app.instance(Mailer, mailer)
    app.resolve(Mailer).send(email())
    mailer.assert_sent(to="ada@example.com")


# -- remige mail:test ---------------------------------------------------------------------------------


def test_mail_test_con_il_log(capsys: pytest.CaptureFixture[str]) -> None:
    app = Application(providers=[MailProvider], config=Config({"APP_NAME": "Negozio <&>"}))
    assert app.console.run(["mail:test", "ada@example.com"]) == 0
    out = capsys.readouterr().out
    assert "Invio a ada@example.com con log (le email finiscono nel log, non partono)..." in out
    assert "Fatto, ma non è partita davvero: per inviarla, MAIL_DRIVER=smtp." in out
    assert re.search(r"Message-ID: <[0-9a-f]{32}@localhost>", out)


def test_mail_test_con_smtp(smtp_server: FakeSmtpServer, capsys: pytest.CaptureFixture[str]) -> None:
    config = {
        "APP_NAME": "Negozio <&>",
        "APP_ENV": "staging",
        "MAIL_DRIVER": "smtp",
        "MAIL_HOST": smtp_server.host,
        "MAIL_PORT": str(smtp_server.port),
        "MAIL_STARTTLS": "false",
        "MAIL_FROM": "noreply@negozio.it",
        "MAIL_TO_OVERRIDE": "qa@negozio.it",
    }
    app = Application(providers=[MailProvider], config=Config(config))
    assert app.console.run(["mail:test", "ada@example.com", "--subject", "Funziona?"]) == 0
    out = capsys.readouterr().out
    assert "Inviata. Se non arriva, guarda anche nello spam." in out
    assert "MAIL_TO_OVERRIDE è attivo: è andata a qa@negozio.it." in out
    [arrivata] = smtp_server.messages
    assert arrivata.recipients == ["qa@negozio.it"]
    mime = arrivata.email
    assert mime["Subject"] == "Funziona?"
    html = mime.get_body(("html",)).get_content()  # type: ignore[union-attr]
    assert "<strong>Negozio &lt;&amp;&gt;</strong>" in html and "Ambiente: staging." in html


def test_mail_test_senza_from_con_smtp(smtp_server: FakeSmtpServer) -> None:
    config = {
        "MAIL_DRIVER": "smtp",
        "MAIL_HOST": smtp_server.host,
        "MAIL_PORT": str(smtp_server.port),
        "MAIL_STARTTLS": "false",
    }
    app = Application(providers=[MailProvider], config=Config(config))
    with pytest.raises(
        InvalidMessage, match="Manca il mittente: imposta MAIL_FROM"
    ):  # remige stampa "Errore: ..."
        app.console.run(["mail:test", "ada@example.com"])
    assert smtp_server.messages == []


class FermaTutto:
    def handle(self, evento: MailSending) -> None:
        evento.cancel()


class ConFermaTutto(ServiceProvider):
    listen = {MailSending: [FermaTutto]}


def test_mail_test_fermata_da_un_listener(capsys: pytest.CaptureFixture[str]) -> None:
    app = Application(providers=[EventsProvider, MailProvider, ConFermaTutto], config=Config({}))
    assert app.console.run(["mail:test", "ada@example.com"]) == 1
    assert "Non inviata: un listener di MailSending l'ha fermata." in capsys.readouterr().out
