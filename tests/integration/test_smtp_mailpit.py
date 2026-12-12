"""La mail contro un server SMTP vero: Mailpit, che riceve le email e le mostra con un'API.

Servono ``REMIGE_TEST_MAILPIT_SMTP`` (``host:porta`` dell'SMTP) e ``REMIGE_TEST_MAILPIT_API``
(l'indirizzo dell'API web)::

    docker run -d --name remige-mailpit -p 51025:1025 -p 58025:8025 \\
        -e MP_SMTP_AUTH_ACCEPT_ANY=1 -e MP_SMTP_AUTH_ALLOW_INSECURE=1 \\
        -e MP_SMTP_TLS_CERT=sans:localhost -e MP_SMTP_TLS_KEY=sans:localhost axllent/mailpit
    REMIGE_TEST_MAILPIT_SMTP=localhost:51025 REMIGE_TEST_MAILPIT_API=http://localhost:58025 \\
        pytest -m integration tests/integration/test_smtp_mailpit.py

Verificano quello che il server finto dei test unitari non può: che un server vero accetti le
email di Remige e le legga come le leggerà un programma di posta.
"""

from __future__ import annotations

import json
import os
import urllib.request
from email import message_from_bytes, policy
from email.message import EmailMessage
from typing import Any

import pytest

from remige import Application, Config, MailProvider
from remige.modules.mail import Attachment, Mailer, MailError, Message, SmtpTransport

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
ICS = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nMETHOD:REQUEST\r\nBEGIN:VEVENT\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"


class Mailpit:
    def __init__(self, smtp: str, api: str) -> None:
        self.host, _, port = smtp.rpartition(":")
        self.port = int(port)
        self.api = api.rstrip("/")

    def get(self, path: str) -> Any:
        with urllib.request.urlopen(f"{self.api}/api/v1/{path}", timeout=10) as response:
            return json.loads(response.read())

    def clear(self) -> None:
        request = urllib.request.Request(f"{self.api}/api/v1/messages", method="DELETE")
        urllib.request.urlopen(request, timeout=10).close()

    def messages(self) -> list[dict[str, Any]]:
        return list(self.get("messages")["messages"])

    def raw(self, message_id: str) -> EmailMessage:
        with urllib.request.urlopen(f"{self.api}/api/v1/message/{message_id}/raw", timeout=10) as response:
            parsed = message_from_bytes(response.read(), policy=policy.default)
        assert isinstance(parsed, EmailMessage)
        return parsed

    def summary(self, message_id: str) -> dict[str, Any]:
        result: dict[str, Any] = self.get(f"message/{message_id}")
        return result

    def mailer(self, **impostazioni: str) -> Mailer:
        config = {
            "MAIL_DRIVER": "smtp",
            "MAIL_HOST": self.host,
            "MAIL_PORT": str(self.port),
            "MAIL_STARTTLS": "false",
            "MAIL_FROM": "Négozio <noreply@negozio.it>",
            **impostazioni,
        }
        return Application(providers=[MailProvider], config=Config(config)).resolve(Mailer)


@pytest.fixture
def mailpit() -> Mailpit:
    smtp, api = os.environ.get("REMIGE_TEST_MAILPIT_SMTP"), os.environ.get("REMIGE_TEST_MAILPIT_API")
    if not smtp or not api:
        pytest.skip("REMIGE_TEST_MAILPIT_SMTP e REMIGE_TEST_MAILPIT_API non impostate")
    server = Mailpit(smtp, api)
    server.clear()
    return server


def test_un_email_completa_arriva_intera(mailpit: Mailpit) -> None:
    inviata = mailpit.mailer().send(
        Message(
            to=["Ada Lovelace <ada@example.com>", "mario@caffè.it"],
            cc='"Rossi, Mario" <m@example.com>',
            bcc="segreto@example.com",
            reply_to="aiuto@negozio.it",
            subject="La tua fattura è pronta",
            html=(
                '<h1>Ciao Ada</h1><p>Ecco la <a href="https://negozio.it/f/7">fattura</a>.</p>'
                '<img src="cid:logo" alt="Negozio">'
            ),
            attachments=[
                Attachment("fattura marzo.pdf", b"%PDF-1.7 finto"),
                Attachment.inline("logo", PNG),
                Attachment("invito.ics", ICS),
                Attachment("note.txt", "già pagata".encode()),
            ],
            headers={"X-Campagna": "fatture"},
            unsubscribe=["https://negozio.it/disiscriviti?t=1", "mailto:disiscrivi@negozio.it"],
        )
    )
    assert inviata is not None
    [ricevuta] = mailpit.messages()
    riassunto = mailpit.summary(ricevuta["ID"])
    assert riassunto["MessageID"] == str(inviata.message_id).strip("<>")
    assert [a["Address"] for a in riassunto["To"]] == ["ada@example.com", "mario@xn--caff-8oa.it"]
    assert [a["Address"] for a in riassunto["Bcc"]] == ["segreto@example.com"]  # solo nella busta
    assert riassunto["From"] == {"Name": "Négozio", "Address": "noreply@negozio.it"}
    assert riassunto["Subject"] == "La tua fattura è pronta"
    assert (
        riassunto["Text"].replace("\r\n", "\n").strip()
        == "Ciao Ada\n\nEcco la fattura (https://negozio.it/f/7).\n\nNegozio"
    )
    assert [(a["FileName"], a["ContentType"]) for a in riassunto["Inline"]] == [("logo", "image/png")]
    assert [(a["FileName"], a["ContentType"]) for a in riassunto["Attachments"]] == [
        ("fattura marzo.pdf", "application/pdf"),
        ("invito.ics", "text/calendar"),
        ("note.txt", "text/plain"),
    ]

    mime = mailpit.raw(ricevuta["ID"])  # (in cima Mailpit aggiunge un Bcc suo, per mostrarlo)
    assert mime["Cc"] == '"Rossi, Mario" <m@example.com>'
    assert mime["Reply-To"] == "aiuto@negozio.it"
    assert mime["X-Campagna"] == "fatture"
    assert mime["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert mime["Date"]
    parti = {part.get_filename(): part for part in mime.walk() if part.get_filename()}
    assert parti["invito.ics"].get_param("method") == "REQUEST"
    assert parti["note.txt"].get_content() == "già pagata"


def test_send_many_e_login(mailpit: Mailpit) -> None:
    mailer = mailpit.mailer(MAIL_USERNAME="io", MAIL_PASSWORD="segreta", MAIL_INSECURE_LOGIN="true")
    mailer.send_many([Message(to="ada@example.com", subject=f"N. {n}", text="ciao") for n in range(3)])
    assert sorted(m["Subject"] for m in mailpit.messages()) == ["N. 0", "N. 1", "N. 2"]


def test_starttls_con_un_certificato_non_valido(mailpit: Mailpit) -> None:
    mailer = mailpit.mailer(MAIL_STARTTLS="true")  # il certificato di Mailpit è autofirmato
    with pytest.raises(MailError, match="il certificato TLS del server non è valido") as errore:
        mailer.send(Message(to="ada@example.com", subject="x", text="x"))
    assert errore.value.temporary is False
    assert mailpit.messages() == []


def test_keepalive_con_un_server_vero(mailpit: Mailpit) -> None:
    mailer = mailpit.mailer(MAIL_KEEPALIVE="30")
    for numero in range(3):
        mailer.send(Message(to="ada@example.com", subject=f"Keepalive {numero}", text="Ciao"))
    smtp = mailer.transport
    assert isinstance(smtp, SmtpTransport)
    assert smtp._kept is not None  # ancora aperta, pronta per la prossima
    mailer.close()
    assert smtp._kept is None
    assert sorted(m["Subject"] for m in mailpit.messages()) == ["Keepalive 0", "Keepalive 1", "Keepalive 2"]
