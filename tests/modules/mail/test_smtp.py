"""SmtpTransport: real sending against the fake SMTP server, and the errors turned into MailError."""

from __future__ import annotations

import re
import smtplib
import socket
import ssl
import traceback
from typing import Any
from unittest import mock

import pytest

from remige import ConfigError
from remige.modules.mail import Attachment, InvalidMessage, MailError, Message, SmtpTransport
from remige.modules.mail.smtp import smtp_error

from ...helpers import log_fields, log_lines
from .smtp_server import FakeSmtpServer


def transport(server: FakeSmtpServer, **options: Any) -> SmtpTransport:
    return SmtpTransport(server.host, server.port, starttls=False, timeout=5, **options)


def email(**fields: Any) -> Message:
    values: dict[str, Any] = {
        "to": "ada@example.com",
        "subject": "Test",
        "text": "Hi",
        "sender": "noreply@shop.com",
    }
    values.update(fields)
    return Message(**values)


def test_delivers_to_the_server(smtp_server: FakeSmtpServer) -> None:
    sent = email(
        to="Ada <ada@example.com>",
        cc="bob@example.com",
        bcc="secret@example.com",
        subject="Your invoice is ready",
        html="<p>Hi <b>Ada</b></p>",
        attachments=[Attachment("invoice.pdf", b"%PDF-1.7")],
        message_id="<1@shop.com>",
    )
    with log_lines("remige.mail") as lines, log_fields("remige.mail") as fields:
        assert transport(smtp_server).send(sent) == ()
    [sent_fields] = fields
    assert isinstance(sent_fields.pop("remige.mail.duration_ms"), int)
    assert sent_fields == {
        "event.name": "remige.mail.sent",
        "remige.mail.subject": "Your invoice is ready",
        "remige.mail.transport": f"smtp ({smtp_server.host}:{smtp_server.port})",
        "remige.mail.recipients": 3,  # how many, never who
    }
    # how many recipients, not who: addresses are personal data
    assert re.fullmatch(
        rf'INFO Email "Your invoice is ready": sent with smtp \({smtp_server.host}:{smtp_server.port}\) '
        r"in \d+ ms, 3 recipients",
        lines[0],
    )
    [arrived] = smtp_server.messages
    assert arrived.sender == "noreply@shop.com"
    assert arrived.recipients == ["ada@example.com", "bob@example.com", "secret@example.com"]  # the envelope
    mime = arrived.email
    assert "Bcc" not in mime and "secret" not in arrived.data.decode()
    assert mime["Subject"] == "Your invoice is ready"
    assert mime["Message-ID"] == "<1@shop.com>"
    assert mime.get_body(("plain",)).get_content().strip() == "Hi"  # type: ignore[union-attr]
    [attachment] = list(mime.iter_attachments())
    assert (attachment.get_content_type(), attachment.get_content()) == ("application/pdf", b"%PDF-1.7")
    assert smtp_server.commands[-1].upper() == "QUIT"


def test_accented_domain_in_punycode_in_the_envelope(smtp_server: FakeSmtpServer) -> None:
    transport(smtp_server).send(email(to="mario@caffè.it", sender="noreply@négozio.it"))
    [arrived] = smtp_server.messages
    assert arrived.recipients == ["mario@xn--caff-8oa.it"]
    assert arrived.sender == "noreply@xn--ngozio-bva.it"


def test_a_single_connection_for_several_emails(smtp_server: FakeSmtpServer) -> None:
    smtp = transport(smtp_server)
    with smtp.session() as send:
        for number in range(3):
            send(email(subject=f"Number {number}"))
    assert smtp_server.connections == 1
    assert [m.email["Subject"] for m in smtp_server.messages] == ["Number 0", "Number 1", "Number 2"]


def test_some_recipients_refused(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_rcpt["nobody@example.com"] = (550, "unknown user")
    with log_lines("remige.mail") as lines:
        refused = transport(smtp_server).send(email(to=["ada@example.com", "nobody@example.com"]))
    assert refused == ("nobody@example.com",)
    assert lines[0].endswith(" ms, 1 recipient")  # only the accepted ones
    assert smtp_server.messages[0].recipients == ["ada@example.com"]


def test_all_recipients_refused(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_rcpt["nobody@example.com"] = (550, "unknown user")
    with pytest.raises(MailError) as error:
        transport(smtp_server).send(email(to="nobody@example.com"))
    assert str(error.value) == (
        f"smtp ({smtp_server.host}:{smtp_server.port}): the recipient was refused "
        "(550 unknown user). The addresses are in MailError.refused."
    )
    assert error.value.refused == ("nobody@example.com",)
    assert error.value.temporary is False
    smtp_server.reject_rcpt["nobody@example.com"] = (452, "mailbox full, try again")
    with pytest.raises(MailError) as error:
        transport(smtp_server).send(email(to="nobody@example.com"))
    assert error.value.temporary is True


def test_the_refused_do_not_end_up_in_the_message(smtp_server: FakeSmtpServer) -> None:
    # the server repeats the address in the reply, like Postfix: the message ends up in the log
    for address in ("ada@example.com", "bob@example.com"):
        smtp_server.reject_rcpt[address] = (550, f"5.1.1 <{address}>: Recipient address rejected")
    with pytest.raises(MailError) as error:
        transport(smtp_server).send(email(to=["ada@example.com", "bob@example.com"]))
    assert str(error.value) == (
        f"smtp ({smtp_server.host}:{smtp_server.port}): all 2 recipients were refused "
        "(550 5.1.1 <recipient>: Recipient address rejected). The addresses are in MailError.refused."
    )
    assert error.value.refused == ("ada@example.com", "bob@example.com")


def test_different_replies_once_each(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_rcpt["ada@example.com"] = (550, "unknown user")
    smtp_server.reject_rcpt["bob@example.com"] = (452, "mailbox full")
    smtp_server.reject_rcpt["eva@example.com"] = (550, "unknown user")
    with pytest.raises(
        MailError, match=r"all 3 recipients were refused \(550 unknown user; 452 mailbox full\)\."
    ) as error:
        transport(smtp_server).send(email(to=["ada@example.com", "bob@example.com", "eva@example.com"]))
    assert error.value.temporary is False  # one is permanent: retrying does not save them all


def test_the_address_is_hidden_even_when_rewritten_by_the_server() -> None:
    # case changed by the server, and a recipient that contains another one's address
    refused = smtplib.SMTPRecipientsRefused(
        {"ada@example.com": (550, b"ADA@EXAMPLE.COM.IT and Ada@Example.com unknown")}
    )
    error = smtp_error(refused, SmtpTransport("smtp.example.com"), ["ada@example.com", "ada@example.com.it"])
    assert str(error) == (
        "smtp (smtp.example.com:587): the recipient was refused "
        "(550 <recipient> and <recipient> unknown). The addresses are in MailError.refused."
    )


def test_accented_domain_hidden_in_both_forms() -> None:
    error = smtp_error(
        smtplib.SMTPDataError(552, b"mario@xn--caff-8oa.it and mario@caff\xc3\xa8.it: mailbox full"),
        SmtpTransport("smtp.example.com"),
        ["mario@caffè.it", "mario@xn--caff-8oa.it"],
    )
    assert str(error) == (
        "smtp (smtp.example.com:587): the server replied 552 <recipient> and <recipient>: mailbox full."
    )


def test_reply_after_the_recipients_without_addresses(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_data = (552, "5.2.2 <ada@example.com>: Mailbox full")
    with pytest.raises(MailError) as error:
        transport(smtp_server).send(email(to="ada@example.com"))
    assert str(error.value) == (
        f"smtp ({smtp_server.host}:{smtp_server.port}): the server replied "
        "552 5.2.2 <recipient>: Mailbox full."
    )
    assert error.value.refused == ()  # it did not refuse them all: nothing to list


def test_sender_refused(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_mail = (553, "sender not allowed")
    with pytest.raises(MailError, match="sender noreply@shop.com refused .*check MAIL_FROM") as error:
        transport(smtp_server).send(email())
    assert error.value.temporary is False


def test_refused_sender_stays_in_the_message(smtp_server: FakeSmtpServer) -> None:
    # it is your MAIL_FROM, not a person's data: you need to see it to fix it
    smtp_server.reject_mail = (553, "<noreply@shop.com>: Sender address rejected")
    with pytest.raises(MailError) as error:
        transport(smtp_server).send(email())
    assert "sender noreply@shop.com refused (553 <noreply@shop.com>: Sender address rejected)" in str(
        error.value
    )


def test_other_smtp_errors_without_addresses() -> None:
    smtp = SmtpTransport("smtp.example.com")
    recipients = ["ada@example.com"]
    cases = {
        smtplib.SMTPServerDisconnected(
            "closed after ada@example.com"
        ): "the connection was closed (closed after <recipient>)",
        smtplib.SMTPException("ada@example.com?"): "smtp (smtp.example.com:587): <recipient>?.",
        smtplib.SMTPNotSupportedError(
            "SMTPUTF8 for ada@example.com"
        ): "does not support what you ask (SMTPUTF8 for <recipient>)",
        smtplib.SMTPAuthenticationError(
            535, b"no for ada@example.com"
        ): "username and password refused (535 no for <recipient>)",
    }
    for exception, expected in cases.items():
        message = str(smtp_error(exception, smtp, recipients))
        assert expected in message
        assert "ada@" not in message


def test_busy_server_is_retried(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_data = (451, "too many emails, try again soon")
    with pytest.raises(MailError, match=r"replied 451 too many emails") as error:
        transport(smtp_server).send(email())
    assert error.value.temporary is True
    smtp_server.reject_data = (554, "content rejected")
    with pytest.raises(MailError) as error:
        transport(smtp_server).send(email())
    assert error.value.temporary is False


def test_without_sender(smtp_server: FakeSmtpServer) -> None:
    with pytest.raises(InvalidMessage, match="The sender is missing: set MAIL_FROM"):
        transport(smtp_server).send(email(sender=None))


def test_ping(smtp_server: FakeSmtpServer) -> None:
    assert transport(smtp_server).ping() == (250, "OK")
    smtp_server.noop = (421, "service not available")
    assert transport(smtp_server).ping() == (421, "service not available")
    assert not smtp_server.messages


def test_server_that_does_not_answer() -> None:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    smtp = SmtpTransport("127.0.0.1", port, starttls=False, timeout=2)
    with pytest.raises(MailError, match="connection refused. Is the port right") as error:
        smtp.send(email())
    assert error.value.temporary is True


def test_describe_and_server() -> None:
    assert SmtpTransport("smtp.example.com").describe() == "smtp (smtp.example.com:587)"
    assert (
        SmtpTransport("b.example.com", 465, use_ssl=True, name="backup").describe()
        == "backup (b.example.com:465)"
    )


def test_clear_text_login_refused() -> None:
    with pytest.raises(ConfigError, match="SMTP login without encryption"):
        SmtpTransport("smtp.example.com", 25, username="me", starttls=False)
    SmtpTransport("localhost", 25, username="me", starttls=False, insecure_login=True)  # if you know


# -- TLS and login, with smtplib replaced -----------------------------------------------------------


@pytest.fixture
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> mock.MagicMock:
    fake = mock.MagicMock()
    fake.return_value.send_message.return_value = {}
    monkeypatch.setattr(smtplib, "SMTP", fake)
    return fake


@pytest.fixture
def fake_smtp_ssl(monkeypatch: pytest.MonkeyPatch) -> mock.MagicMock:
    fake = mock.MagicMock()
    fake.return_value.send_message.return_value = {}
    monkeypatch.setattr(smtplib, "SMTP_SSL", fake)
    return fake


def test_starttls_and_login(fake_smtp: mock.MagicMock) -> None:
    SmtpTransport("smtp.example.com", username="me", password="secret", timeout=7).send(email())
    fake_smtp.assert_called_once_with("smtp.example.com", 587, timeout=7)
    connection = fake_smtp.return_value
    connection.starttls.assert_called_once()
    assert isinstance(connection.starttls.call_args.kwargs["context"], ssl.SSLContext)
    connection.login.assert_called_once_with("me", "secret")
    connection.send_message.assert_called_once()
    assert connection.send_message.call_args.kwargs == {
        "from_addr": "noreply@shop.com",
        "to_addrs": ["ada@example.com"],
    }
    connection.quit.assert_called_once()


def test_direct_ssl_on_465(fake_smtp_ssl: mock.MagicMock, fake_smtp: mock.MagicMock) -> None:
    SmtpTransport("smtp.example.com", 465, username="me", use_ssl=True).send(email())
    assert fake_smtp_ssl.call_args.args == ("smtp.example.com", 465)
    assert isinstance(fake_smtp_ssl.call_args.kwargs["context"], ssl.SSLContext)
    fake_smtp_ssl.return_value.starttls.assert_not_called()  # already encrypted
    fake_smtp_ssl.return_value.login.assert_called_once_with("me", "")
    fake_smtp.assert_not_called()


def test_without_username_no_login(fake_smtp: mock.MagicMock) -> None:
    SmtpTransport("smtp.example.com").send(email())
    fake_smtp.return_value.login.assert_not_called()


def test_a_failed_quit_does_not_count(fake_smtp: mock.MagicMock) -> None:
    fake_smtp.return_value.quit.side_effect = smtplib.SMTPServerDisconnected("already closed")
    SmtpTransport("smtp.example.com").send(email())  # the email has left: no error
    fake_smtp.return_value.close.assert_called_once()


@pytest.mark.parametrize(
    ("where", "exception", "message", "temporary"),
    [
        (
            "login",
            smtplib.SMTPAuthenticationError(535, b"5.7.8 invalid credentials"),
            r"username and password refused \(535 5.7.8 invalid credentials\). Check MAIL_USERNAME",
            False,
        ),
        ("login", smtplib.SMTPAuthenticationError(454, b"try again"), "username and password refused", True),
        (
            "login",
            smtplib.SMTPNotSupportedError("SMTP AUTH extension not supported by server."),
            "the server does not support what you ask",
            False,
        ),
        (
            "starttls",
            smtplib.SMTPNotSupportedError("STARTTLS extension not supported by server."),
            "Port 587: MAIL_STARTTLS=true",
            False,
        ),
        (
            "starttls",
            ssl.SSLCertVerificationError(1, "certificate verify failed"),
            "the server's TLS certificate is not valid",
            False,
        ),
        ("starttls", ssl.SSLError(1, "wrong version number"), "TLS error", False),
        (
            "starttls",
            smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
            "the connection was closed",
            True,
        ),
        (
            "starttls",
            smtplib.SMTPHeloError(501, b"invalid helo"),
            "the server replied 501 invalid helo",
            False,
        ),
        ("starttls", smtplib.SMTPException("odd"), "smtp \\(smtp.example.com:587\\): odd", True),
    ],
)
def test_errors_while_connecting(
    fake_smtp: mock.MagicMock, where: str, exception: Exception, message: str, temporary: bool
) -> None:
    getattr(fake_smtp.return_value, where).side_effect = exception
    with pytest.raises(MailError, match=message) as error:
        SmtpTransport("smtp.example.com", username="me").send(email())
    assert error.value.temporary is temporary
    assert error.value.__cause__ is None and error.value.__suppress_context__  # see below
    fake_smtp.return_value.close.assert_called_once()  # the connection does not stay open


@pytest.mark.parametrize(
    ("exception", "message"),
    [
        (
            socket.gaierror(-2, "Name or service not known"),
            "server smtp.example.com not found .* Check MAIL_HOST",
        ),
        (TimeoutError("timed out"), "no reply within 3 s"),
        (ConnectionRefusedError(111, "Connection refused"), "connection refused"),
        (OSError(101, "Network is unreachable"), "cannot connect"),
    ],
)
def test_network_errors(fake_smtp: mock.MagicMock, exception: Exception, message: str) -> None:
    fake_smtp.side_effect = exception
    with pytest.raises(MailError, match=message) as error:
        SmtpTransport("smtp.example.com", timeout=3).send(email())
    assert error.value.temporary is True


def test_an_error_that_does_not_come_from_smtp_stays_as_it_is(fake_smtp: mock.MagicMock) -> None:
    fake_smtp.return_value.send_message.side_effect = KeyError("bug")
    with pytest.raises(KeyError):
        SmtpTransport("smtp.example.com").send(email())
    fake_smtp.side_effect = KeyError("bug")
    with pytest.raises(KeyError):
        SmtpTransport("smtp.example.com").send(email())
    assert isinstance(smtp_error(KeyError("x"), SmtpTransport("h")), KeyError)


def test_the_traceback_has_no_address(smtp_server: FakeSmtpServer) -> None:
    # smtplib's exception has the addresses ({'ada@example.com': (550, ...)}): it isn't chained,
    # so no traceback prints it (the log, failed_jobs, an error tracker)
    smtp_server.reject_rcpt["ada@example.com"] = (550, "5.1.1 <ada@example.com>: unknown user")
    with pytest.raises(MailError) as error:
        transport(smtp_server).send(email(to="ada@example.com"))
    printed = "".join(
        traceback.format_exception(error.value, limit=0)
    )  # the chain, without the lines of code
    assert "550 5.1.1 <recipient>: unknown user" in printed
    assert "ada@example.com" not in printed
    assert "SMTPRecipientsRefused" not in printed
