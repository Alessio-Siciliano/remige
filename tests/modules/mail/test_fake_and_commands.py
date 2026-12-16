"""FakeMailer for tests, and the remige mail:test command."""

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


def email(**fields: object) -> Message:
    values: dict[str, object] = {"to": "ada@example.com", "subject": "Welcome!", "text": "Hi"}
    values.update(fields)
    return Message(**values)  # type: ignore[arg-type]


# -- FakeMailer --------------------------------------------------------------------------------------


def test_keeps_the_prepared_emails() -> None:
    mailer = FakeMailer(sender="Shop <noreply@shop.com>", reply_to="help@shop.com")
    sent = mailer.send(email(html="<p>Hi <b>Ada</b></p>", text=None))
    assert mailer.sent == [sent]
    assert sent.sender == Address("noreply@shop.com", "Shop")
    assert sent.reply_to == (Address("help@shop.com"),)
    assert sent.text == "Hi Ada"
    assert str(sent.message_id).endswith("@shop.com>")


def test_does_not_read_the_attachments(tmp_path: Path) -> None:
    file = tmp_path / "a.pdf"
    file.write_bytes(b"%PDF")
    mailer = FakeMailer()
    mailer.send(email(attachments=[Attachment.from_storage("x/y.pdf"), Attachment.from_path(file)]))
    assert [a.filename for a in mailer.sent[0].attachments] == ["y.pdf", "a.pdf"]


def test_send_many_async_and_queue() -> None:
    mailer = FakeMailer(to_override="qa@shop.com")
    mailer.send_many([email(subject="One"), email(subject="Two")])
    asyncio.run(mailer.send_async(email(subject="Three")))
    mailer.queue(email(subject="Later"), delay=timedelta(minutes=5), queue="mail")
    asyncio.run(mailer.queue_async(email(subject="Now")))
    assert [m.subject for m in mailer.sent] == ["One", "Two", "Three"]
    assert all(m.recipients == ["qa@shop.com"] for m in mailer.sent)  # like the real Mailer
    assert [(q.message.subject, q.delay, q.queue) for q in mailer.queued] == [
        ("Later", 300.0, "mail"),
        ("Now", 0.0, None),
    ]
    # queued: the override applies when sending
    assert mailer.queued[0].message.recipients == ["ada@example.com"]
    assert isinstance(mailer.queued[0], QueuedMail)


def test_sent_to() -> None:
    mailer = FakeMailer()
    mailer.send(email(to="ada@example.com", cc="Bob <BOB@example.com>"))
    mailer.send(email(to="carla@example.com", bcc="ada@example.com"))
    assert len(mailer.sent_to("ada@example.com")) == 2
    assert len(mailer.sent_to(" bob@EXAMPLE.com")) == 1
    assert mailer.sent_to("nobody@example.com") == []


def test_assert_sent() -> None:
    mailer = FakeMailer()
    mailer.send(email(subject="Welcome!", attachments=[Attachment("guide.pdf", b"%PDF")]))
    mailer.send(email(to="bob@example.com", subject="Welcome, Bob!"))
    assert len(mailer.assert_sent()) == 2
    [ada] = mailer.assert_sent(to="ada@example.com", subject="Welcome!")
    assert ada.subject == "Welcome!"
    mailer.assert_sent(where=lambda m: "guide.pdf" in [a.filename for a in m.attachments], times=1)
    mailer.assert_sent(times=2)
    mailer.assert_sent(to="nobody@example.com", times=0)


def test_assert_sent_explains_what_there_is() -> None:
    mailer = FakeMailer()
    mailer.send(email(subject="Welcome!"))
    with pytest.raises(
        AssertionError,
        match=re.escape(
            "Expected an email sent to bob@example.com with subject 'Hi': found none. "
            "There are: 'Welcome!' to ada@example.com."
        ),
    ):
        mailer.assert_sent(to="bob@example.com", subject="Hi")
    with pytest.raises(
        AssertionError, match=re.escape("Expected 2 email(s) sent matching the condition: found 1.")
    ):
        mailer.assert_sent(where=lambda m: True, times=2)
    with pytest.raises(AssertionError, match="There are: no emails."):
        FakeMailer().assert_sent()


def test_assert_nothing_sent_and_queued() -> None:
    mailer = FakeMailer()
    mailer.assert_nothing_sent()
    mailer.assert_nothing_queued()
    mailer.queue(email(subject="Invoice"))
    [invoice] = mailer.assert_queued(subject="Invoice", to="ada@example.com")
    assert invoice.subject == "Invoice"
    with pytest.raises(AssertionError, match="Expected an email queued with subject 'Other': found none"):
        mailer.assert_queued(subject="Other")
    with pytest.raises(
        AssertionError,
        match="No email should have been queued, but 1 were: 'Invoice' to ada@example.com.",
    ):
        mailer.assert_nothing_queued()
    mailer.send(email())
    with pytest.raises(AssertionError, match="No email should have been sent, but 1 were: 'Welcome!'"):
        mailer.assert_nothing_sent()


def test_in_place_of_the_real_mailer() -> None:
    app = Application(providers=[MailProvider], config=Config({}))
    mailer = FakeMailer()
    app.instance(Mailer, mailer)
    app.resolve(Mailer).send(email())
    mailer.assert_sent(to="ada@example.com")


# -- remige mail:test ---------------------------------------------------------------------------------


def test_mail_test_with_the_log(capsys: pytest.CaptureFixture[str]) -> None:
    app = Application(providers=[MailProvider], config=Config({"APP_NAME": "Shop <&>"}))
    assert app.console.run(["mail:test", "ada@example.com"]) == 0
    out = capsys.readouterr().out
    assert "Sending to ada@example.com with log (emails go to the log, they do not leave)..." in out
    assert "Done, but it did not really leave: to send it, set MAIL_DRIVER=smtp." in out
    assert re.search(r"Message-ID: <[0-9a-f]{32}@localhost>", out)


def test_mail_test_with_smtp(smtp_server: FakeSmtpServer, capsys: pytest.CaptureFixture[str]) -> None:
    config = {
        "APP_NAME": "Shop <&>",
        "APP_ENV": "staging",
        "MAIL_DRIVER": "smtp",
        "MAIL_HOST": smtp_server.host,
        "MAIL_PORT": str(smtp_server.port),
        "MAIL_STARTTLS": "false",
        "MAIL_FROM": "noreply@shop.com",
        "MAIL_TO_OVERRIDE": "qa@shop.com",
    }
    app = Application(providers=[MailProvider], config=Config(config))
    assert app.console.run(["mail:test", "ada@example.com", "--subject", "Does it work?"]) == 0
    out = capsys.readouterr().out
    assert "Sent. If it does not arrive, check the spam folder too." in out
    assert "MAIL_TO_OVERRIDE is on: it went to qa@shop.com." in out
    [received] = smtp_server.messages
    assert received.recipients == ["qa@shop.com"]
    mime = received.email
    assert mime["Subject"] == "Does it work?"
    html = mime.get_body(("html",)).get_content()  # type: ignore[union-attr]
    assert "<strong>Shop &lt;&amp;&gt;</strong>" in html and "Environment: staging." in html


def test_mail_test_without_from_with_smtp(smtp_server: FakeSmtpServer) -> None:
    config = {
        "MAIL_DRIVER": "smtp",
        "MAIL_HOST": smtp_server.host,
        "MAIL_PORT": str(smtp_server.port),
        "MAIL_STARTTLS": "false",
    }
    app = Application(providers=[MailProvider], config=Config(config))
    # remige prints "Error: ..."
    with pytest.raises(InvalidMessage, match="The sender is missing: set MAIL_FROM"):
        app.console.run(["mail:test", "ada@example.com"])
    assert smtp_server.messages == []


class StopEverything:
    def handle(self, event: MailSending) -> None:
        event.cancel()


class WithStopEverything(ServiceProvider):
    listen = {MailSending: [StopEverything]}


def test_mail_test_stopped_by_a_listener(capsys: pytest.CaptureFixture[str]) -> None:
    app = Application(providers=[EventsProvider, MailProvider, WithStopEverything], config=Config({}))
    assert app.console.run(["mail:test", "ada@example.com"]) == 1
    assert "Not sent: a MailSending listener stopped it." in capsys.readouterr().out
