"""Mail against a real SMTP server: Mailpit, which receives the emails and shows them through an API.

They need ``REMIGE_TEST_MAILPIT_SMTP`` (the SMTP ``host:port``) and ``REMIGE_TEST_MAILPIT_API``
(the address of the web API)::

    docker run -d --name remige-mailpit -p 51025:1025 -p 58025:8025 \\
        -e MP_SMTP_AUTH_ACCEPT_ANY=1 -e MP_SMTP_AUTH_ALLOW_INSECURE=1 \\
        -e MP_SMTP_TLS_CERT=sans:localhost -e MP_SMTP_TLS_KEY=sans:localhost axllent/mailpit
    REMIGE_TEST_MAILPIT_SMTP=localhost:51025 REMIGE_TEST_MAILPIT_API=http://localhost:58025 \\
        pytest -m integration tests/integration/test_smtp_mailpit.py

They check what the fake server of the unit tests cannot: that a real server accepts Remige's
emails and reads them the way a mail program will.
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

    def mailer(self, **settings: str) -> Mailer:
        config = {
            "MAIL_DRIVER": "smtp",
            "MAIL_HOST": self.host,
            "MAIL_PORT": str(self.port),
            "MAIL_STARTTLS": "false",
            "MAIL_FROM": "Shöp <noreply@shop.com>",
            **settings,
        }
        return Application(providers=[MailProvider], config=Config(config)).resolve(Mailer)


@pytest.fixture
def mailpit() -> Mailpit:
    smtp, api = os.environ.get("REMIGE_TEST_MAILPIT_SMTP"), os.environ.get("REMIGE_TEST_MAILPIT_API")
    if not smtp or not api:
        pytest.skip("REMIGE_TEST_MAILPIT_SMTP and REMIGE_TEST_MAILPIT_API are not set")
    server = Mailpit(smtp, api)
    server.clear()
    return server


def test_a_complete_email_arrives_whole(mailpit: Mailpit) -> None:
    sent = mailpit.mailer().send(
        Message(
            to=["Ada Lovelace <ada@example.com>", "mario@caffè.it"],
            cc='"Rossi, Mario" <m@example.com>',
            bcc="secret@example.com",
            reply_to="help@shop.com",
            subject="Your invoice is ready – 100 €",
            html=(
                '<h1>Hi Ada</h1><p>Here is your <a href="https://shop.com/i/7">invoice</a>.</p>'
                '<img src="cid:logo" alt="Shop">'
            ),
            attachments=[
                Attachment("invoice march.pdf", b"%PDF-1.7 fake"),
                Attachment.inline("logo", PNG),
                Attachment("invite.ics", ICS),
                Attachment("notes.txt", "already paid – 100 €".encode()),
            ],
            headers={"X-Campaign": "invoices"},
            unsubscribe=["https://shop.com/unsubscribe?t=1", "mailto:unsubscribe@shop.com"],
        )
    )
    assert sent is not None
    [received] = mailpit.messages()
    summary = mailpit.summary(received["ID"])
    assert summary["MessageID"] == str(sent.message_id).strip("<>")
    assert [a["Address"] for a in summary["To"]] == ["ada@example.com", "mario@xn--caff-8oa.it"]
    assert [a["Address"] for a in summary["Bcc"]] == ["secret@example.com"]  # only in the envelope
    assert summary["From"] == {"Name": "Shöp", "Address": "noreply@shop.com"}
    assert summary["Subject"] == "Your invoice is ready – 100 €"
    assert (
        summary["Text"].replace("\r\n", "\n").strip()
        == "Hi Ada\n\nHere is your invoice (https://shop.com/i/7).\n\nShop"
    )
    assert [(a["FileName"], a["ContentType"]) for a in summary["Inline"]] == [("logo", "image/png")]
    assert [(a["FileName"], a["ContentType"]) for a in summary["Attachments"]] == [
        ("invoice march.pdf", "application/pdf"),
        ("invite.ics", "text/calendar"),
        ("notes.txt", "text/plain"),
    ]

    mime = mailpit.raw(received["ID"])  # (at the top Mailpit adds a Bcc of its own, to show it)
    assert mime["Cc"] == '"Rossi, Mario" <m@example.com>'
    assert mime["Reply-To"] == "help@shop.com"
    assert mime["X-Campaign"] == "invoices"
    assert mime["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert mime["Date"]
    parts = {part.get_filename(): part for part in mime.walk() if part.get_filename()}
    assert parts["invite.ics"].get_param("method") == "REQUEST"
    assert parts["notes.txt"].get_content() == "already paid – 100 €"


def test_send_many_and_login(mailpit: Mailpit) -> None:
    mailer = mailpit.mailer(MAIL_USERNAME="me", MAIL_PASSWORD="secret", MAIL_INSECURE_LOGIN="true")
    mailer.send_many([Message(to="ada@example.com", subject=f"N. {n}", text="hi") for n in range(3)])
    assert sorted(m["Subject"] for m in mailpit.messages()) == ["N. 0", "N. 1", "N. 2"]


def test_starttls_with_an_invalid_certificate(mailpit: Mailpit) -> None:
    mailer = mailpit.mailer(MAIL_STARTTLS="true")  # Mailpit's certificate is self-signed
    with pytest.raises(MailError, match="the server's TLS certificate is not valid") as error:
        mailer.send(Message(to="ada@example.com", subject="x", text="x"))
    assert error.value.temporary is False
    assert mailpit.messages() == []


def test_keepalive_with_a_real_server(mailpit: Mailpit) -> None:
    mailer = mailpit.mailer(MAIL_KEEPALIVE="30")
    for number in range(3):
        mailer.send(Message(to="ada@example.com", subject=f"Keepalive {number}", text="Hi"))
    smtp = mailer.transport
    assert isinstance(smtp, SmtpTransport)
    assert smtp._kept is not None  # still open, ready for the next one
    mailer.close()
    assert smtp._kept is None
    assert sorted(m["Subject"] for m in mailpit.messages()) == ["Keepalive 0", "Keepalive 1", "Keepalive 2"]
