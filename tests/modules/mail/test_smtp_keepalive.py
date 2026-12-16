"""MAIL_KEEPALIVE: the SMTP connection stays open between sends, and is reopened when needed."""

from __future__ import annotations

import os
import time
from typing import Any

import pytest

from remige import Application, Config, ConfigError, MailProvider
from remige.modules.mail import (
    FailoverTransport,
    LogTransport,
    Mailer,
    MailError,
    Message,
    SmtpTransport,
    Transport,
    smtp_from_config,
)

from .smtp_server import FakeSmtpServer


def transport(server: FakeSmtpServer, **options: Any) -> SmtpTransport:
    options.setdefault("keepalive", 30)
    return SmtpTransport(server.host, server.port, starttls=False, timeout=5, **options)


def email(number: int = 0) -> Message:
    return Message(to="ada@example.com", subject=f"Number {number}", text="Hi", sender="noreply@shop.com")


def quits_received(server: FakeSmtpServer) -> int:
    return sum(1 for command in server.commands if command.upper() == "QUIT")


def wait_for(condition: Any, seconds: float = 3) -> None:
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "the condition did not happen in time"
        time.sleep(0.01)


def test_without_keepalive_one_connection_per_email(smtp_server: FakeSmtpServer) -> None:
    smtp = transport(smtp_server, keepalive=0)
    for number in range(3):
        smtp.send(email(number))
    assert smtp_server.connections == 3
    assert quits_received(smtp_server) == 3


def test_with_keepalive_reuses_the_connection(smtp_server: FakeSmtpServer) -> None:
    smtp = transport(smtp_server)
    for number in range(3):
        smtp.send(email(number))
    assert smtp_server.connections == 1
    assert [m.email["Subject"] for m in smtp_server.messages] == ["Number 0", "Number 1", "Number 2"]
    assert quits_received(smtp_server) == 0  # still open
    assert [c.upper() for c in smtp_server.commands].count("NOOP") == 2  # checked before reusing it
    smtp.close()
    assert quits_received(smtp_server) == 1
    smtp.close()  # already closed: nothing to do
    assert quits_received(smtp_server) == 1


def test_sessions_reuse_the_connection_too(smtp_server: FakeSmtpServer) -> None:
    smtp = transport(smtp_server)
    with smtp.session() as send:
        send(email(1))
        send(email(2))
    smtp.send(email(3))
    assert smtp_server.connections == 1
    smtp.close()


def test_closes_after_keepalive_idle_seconds(smtp_server: FakeSmtpServer) -> None:
    smtp = transport(smtp_server, keepalive=0.05)
    smtp.send(email(1))
    wait_for(lambda: quits_received(smtp_server) == 1)
    smtp.send(email(2))
    assert smtp_server.connections == 2
    smtp.close()


def test_expired_while_the_timer_has_not_fired_yet(smtp_server: FakeSmtpServer) -> None:
    smtp = transport(smtp_server)
    smtp.send(email(1))
    smtp._last_used -= 60  # idle for more than keepalive seconds
    smtp.send(email(2))
    assert smtp_server.connections == 2
    assert quits_received(smtp_server) == 1
    smtp.close()


def test_the_timer_does_not_close_a_connection_just_used(smtp_server: FakeSmtpServer) -> None:
    smtp = transport(smtp_server)
    smtp.send(email(1))
    smtp._close_if_idle()  # a timer that arrived late, after a new send
    assert quits_received(smtp_server) == 0
    smtp.close()
    smtp._close_if_idle()  # and with the connection already closed
    assert quits_received(smtp_server) == 1


def test_a_server_that_closed_is_reopened_without_duplicates(smtp_server: FakeSmtpServer) -> None:
    smtp_server.hang_up = True  # the server closes after each email
    smtp = transport(smtp_server)
    for number in range(3):
        smtp.send(email(number))
    assert smtp_server.connections == 3
    assert [m.email["Subject"] for m in smtp_server.messages] == ["Number 0", "Number 1", "Number 2"]
    smtp.close()


def test_refused_noop_reopens(smtp_server: FakeSmtpServer) -> None:
    smtp_server.noop = (421, "closing")
    smtp = transport(smtp_server)
    smtp.send(email(1))
    smtp.send(email(2))
    assert smtp_server.connections == 2
    assert len(smtp_server.messages) == 2
    smtp.close()


def test_maximum_emails_per_connection(smtp_server: FakeSmtpServer) -> None:
    smtp = transport(smtp_server, max_per_connection=2)
    for number in range(5):
        smtp.send(email(number))
    assert smtp_server.connections == 3
    smtp.close()


def test_after_an_error_starts_over_with_a_new_connection(smtp_server: FakeSmtpServer) -> None:
    smtp = transport(smtp_server)
    smtp_server.reject_data = (451, "try again")
    with pytest.raises(MailError) as error:
        smtp.send(email(1))
    assert error.value.temporary
    smtp_server.reject_data = None
    smtp.send(email(2))
    assert smtp_server.connections == 2
    smtp.close()


def test_a_child_process_does_not_use_the_parent_connection(
    smtp_server: FakeSmtpServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    smtp = transport(smtp_server)
    smtp.send(email(1))
    monkeypatch.setattr(os, "getpid", lambda: -1)
    smtp.send(email(2))
    assert smtp_server.connections == 2
    smtp.close()


def test_unreachable_server_with_keepalive() -> None:
    smtp = SmtpTransport("127.0.0.1", 1, starttls=False, timeout=1, keepalive=30)
    with pytest.raises(MailError, match="connection refused|cannot connect"):
        smtp.send(email())


def test_invalid_values() -> None:
    with pytest.raises(ConfigError, match="MAIL_KEEPALIVE cannot be negative"):
        SmtpTransport("localhost", keepalive=-1)
    with pytest.raises(ConfigError, match="max_per_connection"):
        SmtpTransport("localhost", max_per_connection=0)


def test_from_the_settings() -> None:
    assert smtp_from_config(Config({"MAIL_HOST": "smtp.example.com"})).keepalive == 0
    configured = smtp_from_config(Config({"MAIL_HOST": "smtp.example.com", "MAIL_KEEPALIVE": "30"}))
    assert configured.keepalive == 30
    backup = smtp_from_config(
        Config({"MAIL_BACKUP_HOST": "b.example.com", "MAIL_BACKUP_KEEPALIVE": "5"}),
        "MAIL_BACKUP_",
        "backup",
    )
    assert backup.keepalive == 5


def test_app_shutdown_closes_the_connection(smtp_server: FakeSmtpServer) -> None:
    config = Config(
        {
            "MAIL_DRIVER": "smtp",
            "MAIL_HOST": smtp_server.host,
            "MAIL_PORT": str(smtp_server.port),
            "MAIL_STARTTLS": "false",
            "MAIL_KEEPALIVE": "30",
            "MAIL_FROM": "noreply@shop.com",
        }
    )
    app = Application(providers=[MailProvider], config=config)
    mailer = app.resolve(Mailer)
    mailer.send(Message(to="ada@example.com", subject="One", text="Hi"))
    mailer.send(Message(to="ada@example.com", subject="Two", text="Hi"))
    assert smtp_server.connections == 1
    app.shutdown()
    assert quits_received(smtp_server) == 1


def test_failover_one_connection_per_server_in_send_many(smtp_server: FakeSmtpServer) -> None:
    backup = FakeSmtpServer().start()
    try:
        failover = FailoverTransport([transport(smtp_server, keepalive=0), transport(backup, keepalive=0)])
        Mailer(failover).send_many([email(number) for number in range(3)])
        assert smtp_server.connections == 1
        assert backup.connections == 0
    finally:
        backup.stop()


def test_failover_moves_to_the_backup_and_stays_there_in_the_session(smtp_server: FakeSmtpServer) -> None:
    down = SmtpTransport("127.0.0.1", 1, starttls=False, timeout=1)
    failover = FailoverTransport([down, transport(smtp_server, keepalive=0)])
    Mailer(failover).send_many([email(number) for number in range(3)])
    assert smtp_server.connections == 1  # the backup opens a single session
    assert len(smtp_server.messages) == 3


def test_close_reaches_all_transports() -> None:
    closed: list[str] = []

    class Recorder(Transport):
        def __init__(self, name: str) -> None:
            self.name = name

        def send(self, message: Message) -> None:
            pass

        def close(self) -> None:
            closed.append(self.name)

    Mailer(FailoverTransport([Recorder("a"), Recorder("b")])).close()
    assert closed == ["a", "b"]
    LogTransport().close()  # the base one does nothing
