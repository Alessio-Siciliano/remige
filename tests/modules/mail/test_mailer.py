"""The Mailer: settings, transports, events, queue, Storage, async and batch sending."""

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
    _mailer_from_config,
)
from remige.modules.mail.job import SendMail
from remige.modules.mail.smtp import smtp_transports
from remige.modules.queue import Queue
from remige.modules.queue.payload import dumps, loads
from remige.modules.queue.queues import DatabaseQueue
from remige.modules.queue.worker import Worker, WorkerOptions
from remige.modules.storage import Storage

from ...helpers import TEST_APP_KEY, log_fields, log_lines
from .smtp_server import FakeSmtpServer

PDF = b"%PDF-1.7"
#: what the listeners of this module have seen.
SEEN: list[str] = []


class Recorder(Transport):
    """A transport that keeps the emails, counts the sessions and can fail on demand."""

    def __init__(self, errors: Sequence[Exception] = ()) -> None:
        self.sent: list[Message] = []
        self.sessions = 0
        self.errors = list(errors)

    def send(self, message: Message) -> Sequence[str] | None:
        if self.errors:
            raise self.errors.pop(0)
        self.sent.append(message)
        return ("refused@example.com",) if "refused@example.com" in message.recipients else None

    @contextmanager
    def session(self) -> Iterator[Any]:
        self.sessions += 1
        yield self.send


def email(**fields: Any) -> Message:
    values: dict[str, Any] = {"to": "ada@example.com", "subject": "Test", "text": "Hi"}
    values.update(fields)
    return Message(**values)


def app_with(*providers: type[ServiceProvider], **settings: str) -> Application:
    return Application(providers=[MailProvider, *providers], config=Config(settings))


# -- the provider and the settings ---------------------------------------------------------------------


def test_the_default_is_the_log() -> None:
    mailer = app_with().resolve(Mailer)
    assert isinstance(mailer.transport, LogTransport)
    assert mailer.transport.log.name == "app"  # the application's logger, always on
    assert (mailer.sender, mailer.reply_to, mailer.to_override, mailer.queue_name) == (None, (), (), None)


def test_the_general_settings() -> None:
    mailer = app_with(
        MAIL_FROM="Shop <noreply@shop.com>",
        MAIL_REPLY_TO="help@shop.com",
        MAIL_TO_OVERRIDE="qa@shop.com, test@shop.com",
        MAIL_QUEUE="mail",
    ).resolve(Mailer)
    assert mailer.sender == Address("noreply@shop.com", "Shop")
    assert mailer.reply_to == (Address("help@shop.com"),)
    assert mailer.to_override == (Address("qa@shop.com"), Address("test@shop.com"))
    assert mailer.queue_name == "mail"


@pytest.mark.parametrize(
    ("settings", "error"),
    [
        (
            {"MAIL_DRIVER": "sendgrid"},
            "Invalid MAIL_DRIVER 'sendgrid'. Allowed: log, smtp, file, failover.",
        ),
        ({"MAIL_DRIVER": "smtp"}, "MAIL_HOST"),
        ({"MAIL_FROM": "noreply"}, "Invalid MAIL_FROM: 'noreply' is not an email address"),
        ({"MAIL_REPLY_TO": "a@"}, "Invalid MAIL_REPLY_TO"),
        ({"MAIL_TO_OVERRIDE": "qa"}, "Invalid MAIL_TO_OVERRIDE"),
        ({"MAIL_DRIVER": "failover"}, "at least two transports"),
        ({"MAIL_DRIVER": "failover", "MAIL_FAILOVER": "smtp"}, "at least two transports"),
        ({"MAIL_DRIVER": "failover", "MAIL_FAILOVER": "log,failover"}, "'failover' is not valid"),
        ({"MAIL_DRIVER": "failover", "MAIL_FAILOVER": "log,Backup-2"}, "'backup-2' is not valid"),
        ({"MAIL_DRIVER": "failover", "MAIL_FAILOVER": "log,backup"}, "MAIL_BACKUP_HOST"),
        (
            {"MAIL_DRIVER": "smtp", "MAIL_HOST": "h", "MAIL_USERNAME": "me", "MAIL_STARTTLS": "false"},
            "without encryption",
        ),
    ],
)
def test_wrong_settings_stop_the_startup(settings: dict[str, str], error: str) -> None:
    with pytest.raises(ConfigError, match=error):
        app_with(**settings)


def test_smtp_from_the_settings() -> None:
    mailer = app_with(
        MAIL_DRIVER="SMTP",
        MAIL_HOST="smtp.example.com",
        MAIL_PORT="465",
        MAIL_USERNAME="me",
        MAIL_PASSWORD="secret",
        MAIL_SSL="true",
        MAIL_STARTTLS="false",
        MAIL_TIMEOUT="3.5",
    ).resolve(Mailer)
    smtp = mailer.transport
    assert isinstance(smtp, SmtpTransport)
    assert (smtp.host, smtp.port, smtp.username, smtp.password) == ("smtp.example.com", 465, "me", "secret")
    assert (smtp.use_ssl, smtp.starttls, smtp.timeout, smtp.name) == (True, False, 3.5, "smtp")
    assert smtp_transports(smtp) == [smtp]
    default = app_with(MAIL_DRIVER="smtp", MAIL_HOST="h", MAIL_USERNAME="").resolve(Mailer).transport
    assert isinstance(default, SmtpTransport)
    assert (default.port, default.username, default.starttls, default.timeout) == (587, None, True, 10.0)


def test_failover_from_the_settings(tmp_path: Path) -> None:
    mailer = app_with(
        MAIL_DRIVER="failover",
        MAIL_FAILOVER="smtp, backup, file, log",
        MAIL_HOST="a.example.com",
        MAIL_BACKUP_HOST="b.example.com",
        MAIL_BACKUP_PORT="2525",
        MAIL_PATH=str(tmp_path),
    ).resolve(Mailer)
    failover = mailer.transport
    assert isinstance(failover, FailoverTransport)
    first, backup, file, log = failover.transports
    assert isinstance(first, SmtpTransport) and first.host == "a.example.com"
    assert isinstance(backup, SmtpTransport) and (backup.host, backup.port, backup.name) == (
        "b.example.com",
        2525,
        "backup",
    )
    assert isinstance(file, FileTransport) and file.directory == tmp_path
    assert isinstance(log, LogTransport)
    assert smtp_transports(failover) == [first, backup]
    assert smtp_transports(log) == []
    assert failover.describe() == (
        "failover: smtp (a.example.com:587) → backup (b.example.com:2525) "
        f"→ file (in {tmp_path}, they do not leave) → log (emails go to the log, they do not leave)"
    )


def test_uses_the_application_logger() -> None:
    mailer = app_with(LOG_NAME="shop-mail").resolve(Mailer)
    assert isinstance(mailer.transport, LogTransport)
    assert mailer.transport.log.name == "shop-mail"


def test_mailer_from_config_on_its_own() -> None:
    mailer = _mailer_from_config(
        Config({"MAIL_DRIVER": "file", "MAIL_PATH": "x"}), Application(config=Config({}))
    )
    assert isinstance(mailer.transport, FileTransport)


def test_the_mail_test_command_is_registered() -> None:
    assert "mail:test" in app_with().console.commands


# -- preparing -----------------------------------------------------------------------------------------


def test_prepare_sets_sender_reply_to_and_message_id() -> None:
    mailer = Mailer(Recorder(), sender="Shop <noreply@shop.com>", reply_to="help@shop.com")
    ready = mailer.prepare(email())
    assert ready.sender == Address("noreply@shop.com", "Shop")
    assert ready.reply_to == (Address("help@shop.com"),)
    assert str(ready.message_id).endswith("@shop.com>")
    own = mailer.prepare(email(sender="other@x.com", reply_to="r@x.com", message_id="<1@x.com>"))
    assert (own.sender, own.reply_to, own.message_id) == (
        Address("other@x.com"),
        (Address("r@x.com"),),
        "<1@x.com>",
    )
    assert Mailer(Recorder()).prepare(email()).message_id.endswith("@localhost>")  # type: ignore[union-attr]
    with pytest.raises(TypeError, match="sends a Message, not dict"):
        mailer.prepare({"to": "ada@example.com"})  # type: ignore[arg-type]


def test_to_override_sends_everything_to_one_address() -> None:
    transport = Recorder()
    mailer = Mailer(transport, to_override="qa@shop.com")
    mailer.send(email(to="Ada <ada@example.com>", cc="bob@example.com", bcc="secret@example.com"))
    [sent] = transport.sent
    assert sent.recipients == ["qa@shop.com"]
    assert sent.headers == {
        "X-Remige-Original-To": "Ada <ada@example.com>",
        "X-Remige-Original-Cc": "bob@example.com",
    }
    mailer.send(email(to=(), bcc="secret@example.com"))
    assert transport.sent[1].headers == {"X-Remige-Original-To": "(none)"}
    assert mailer.prepare(email(), override=False).recipients == ["ada@example.com"]


# -- sending -------------------------------------------------------------------------------------------


def test_send_reads_the_attachments_and_returns_the_email(tmp_path: Path) -> None:
    file = tmp_path / "invoice.pdf"
    file.write_bytes(PDF)
    transport = Recorder()
    sent = Mailer(transport, sender="noreply@shop.com").send(email(attachments=[Attachment.from_path(file)]))
    assert sent is not None and sent.attachments[0].content is None  # returned without the bytes
    assert transport.sent[0].attachments[0].content == PDF  # the transport gets them
    assert transport.sent[0].message_id == sent.message_id


def test_refused_recipients_a_single_error() -> None:
    # no exception (Ada got it): the log is the only one to say so, once
    with log_lines("remige") as lines:
        Mailer(Recorder()).send(email(to=["ada@example.com", "refused@example.com"], subject="Invoice"))
    # how many, not who: addresses are personal data
    assert [line for line in lines if line.startswith("ERROR")] == [
        'ERROR Email "Invoice": 1 recipient refused by the server (the addresses are in MailSent.refused)'
    ]
    assert "refused@example.com" not in "".join(lines)


def test_send_many_one_session() -> None:
    transport = Recorder()
    sent = Mailer(transport).send_many([email(subject=f"No. {number}") for number in range(3)])
    assert [m.subject for m in sent] == ["No. 0", "No. 1", "No. 2"]
    assert transport.sessions == 1
    assert Mailer(transport).send_many([]) == []


def test_send_many_says_how_many_left() -> None:
    class ThirdBroken(Recorder):
        def send(self, message: Message) -> Sequence[str] | None:
            if message.subject == "No. 2":
                raise MailError("server down", temporary=True, refused=["ada@example.com"])
            return super().send(message)

    mailer = Mailer(ThirdBroken())
    with pytest.raises(MailError, match=r"server down \(2 of 3 sent before the error\)") as error:
        mailer.send_many([email(subject=f"No. {number}") for number in range(3)])
    assert error.value.temporary is True
    assert error.value.refused == ("ada@example.com",)  # whoever catches the error still finds them
    with pytest.raises(MailError, match="^server down$"):
        mailer.send(email(subject="No. 2"))


def test_send_async() -> None:
    transport = Recorder()
    sent = asyncio.run(Mailer(transport).send_async(email()))
    assert sent is not None and transport.sent == [sent]


# -- events --------------------------------------------------------------------------------------------


class Note:
    def handle(self, event: MailSending | MailSent) -> None:
        SEEN.append(f"{type(event).__name__}: {event.message.subject}")


class Stop:
    def handle(self, event: MailSending) -> None:
        if "secret" in event.message.subject:
            event.cancel()


class Prefix:
    def handle(self, event: MailSending) -> None:
        event.message = replace(event.message, subject=f"[STAGING] {event.message.subject}")


class NoteAsync:
    async def handle(self, event: MailSent) -> None:
        SEEN.append(f"async {event.message.subject} refused={list(event.refused)}")


class Listeners(ServiceProvider):
    listen = {MailSending: [Stop, Prefix, Note], MailSent: [Note]}


class AsyncListeners(ServiceProvider):
    listen = {MailSending: [Stop], MailSent: [NoteAsync]}


@pytest.fixture(autouse=True)
def _seen() -> Iterator[None]:
    SEEN.clear()
    yield
    SEEN.clear()


def with_events(provider: type[ServiceProvider], transport: Transport) -> Mailer:
    app = Application(providers=[EventsProvider, MailProvider, provider], config=Config({}))
    mailer = Mailer(transport, app=app)
    app.instance(Mailer, mailer)
    return mailer


def test_mail_sending_changes_and_mail_sent_sees() -> None:
    transport = Recorder()
    sent = with_events(Listeners, transport).send(email(subject="Invoice"))
    assert sent is not None and sent.subject == "[STAGING] Invoice"
    assert transport.sent[0].subject == "[STAGING] Invoice"
    assert SEEN == ["MailSending: [STAGING] Invoice", "MailSent: [STAGING] Invoice"]


def test_mail_sending_stops(caplog: pytest.LogCaptureFixture) -> None:
    transport = Recorder()
    mailer = with_events(Listeners, transport)
    with caplog.at_level(logging.INFO, logger="remige.mail"):
        assert mailer.send(email(subject="Top secret")) is None
    assert transport.sent == [] and transport.sessions == 0  # not even a connection
    assert 'Email "Top secret": stopped by a MailSending listener, not sent' in caplog.text
    sent = mailer.send_many([email(subject="secret 1"), email(subject="ok")])
    assert [m.subject for m in sent] == ["[STAGING] ok"]


def test_async_events() -> None:
    transport = Recorder()
    mailer = with_events(AsyncListeners, transport)
    assert asyncio.run(mailer.send_async(email(subject="secret"))) is None
    asyncio.run(mailer.send_async(email(subject="Hi", to=["ada@example.com", "refused@example.com"])))
    assert SEEN == ["async Hi refused=['refused@example.com']"]


def test_without_events_provider_no_events() -> None:
    app = Application(providers=[MailProvider], config=Config({}))
    mailer = Mailer(Recorder(), app=app)
    assert mailer._events() is None
    assert mailer.send(email()) is not None


# -- queued --------------------------------------------------------------------------------------------


def test_queue_without_the_queue_on() -> None:
    with pytest.raises(ConfigError, match="needs the application's Mailer"):
        Mailer(Recorder()).queue(email())
    mailer = app_with().resolve(Mailer)
    with pytest.raises(
        ConfigError,
        match=(
            "(?s)mailer.queue\\(\\) puts the email in the queue, but the queue module is not active"
            ".*QueueProvider"
        ),
    ):
        mailer.queue(email())


def test_queue_with_the_sync_queue_sends_right_away() -> None:
    app = app_with(QueueProvider, MAIL_FROM="noreply@shop.com", QUEUE_DRIVER="sync")
    transport = Recorder()
    app.instance(Mailer, Mailer(transport, sender="noreply@shop.com", app=app))
    queued = app.resolve(Mailer).queue(email(subject="Welcome"))
    [sent] = transport.sent
    assert sent.subject == "Welcome"
    assert sent.message_id == queued.message_id  # decided when queued
    asyncio.run(app.resolve(Mailer).queue_async(email(subject="Async")))
    assert transport.sent[-1].subject == "Async"


def test_the_job_goes_to_json_and_back() -> None:
    message = Mailer(Recorder(), sender="Shöp <noreply@shop.com>").prepare(
        email(
            to="Ada <ada@example.com>",
            cc="c@caffè.it",
            html="<p>Hi</p>",
            attachments=[
                Attachment("a.pdf", PDF),
                Attachment.from_storage("i/1.pdf"),
                Attachment.inline("logo", b"\x89PNG\r\n\x1a\n"),
            ],
            headers={"X-A": "1"},
            unsubscribe="https://x.com/u",
            tags=["invoices"],
        ),
        override=False,
    )
    copy = loads(dumps(SendMail(message)))
    assert isinstance(copy, SendMail) and copy.message == message
    assert copy._description() == 'SendMail "Test"'


@pytest.fixture
def queue_app(tmp_path: Path) -> Application:
    config = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "APP_KEY": TEST_APP_KEY,
        "QUEUE_DRIVER": "database",
        "MIGRATIONS_PATH": str(tmp_path / "migrations"),
        "MAIL_FROM": "noreply@shop.com",
        "MAIL_QUEUE": "mail",
    }
    app = Application(providers=[DatabaseProvider, QueueProvider, MailProvider], config=Config(config))
    assert app.console.run(["queue:table"]) == 0
    assert app.console.run(["migrate"]) == 0
    return app


def work(app: Application, now: list[float]) -> list[str]:
    """Runs the worker on the "mail" queue; returns its log lines."""
    queue = app.resolve(Queue)
    assert isinstance(queue, DatabaseQueue)
    worker = Worker(app, queue, clock=lambda: now[0], sleeper=lambda s: None)
    with log_lines("remige.queue") as lines:
        worker.run(WorkerOptions(stop_when_empty=True, queues=("mail",)))
    return lines


def test_queue_in_the_database_retries_temporary_errors(queue_app: Application) -> None:
    transport = Recorder([MailError("server down", temporary=True)])
    queue_app.instance(Mailer, Mailer(transport, sender="noreply@shop.com", queue="mail", app=queue_app))
    queue_app.resolve(Mailer).queue(email(subject="Invoice"), delay=0)
    now = [time.time()]
    lines = work(queue_app, now)
    assert lines[-1].startswith('WARNING Job SendMail "Invoice": failed (attempt 1 of 3')
    assert lines[-1].endswith("retrying in 60 s: server down")
    now[0] += 60
    lines = work(queue_app, now)
    assert lines[-1].startswith('INFO Job SendMail "Invoice": done in ')
    assert [m.subject for m in transport.sent] == ["Invoice"]


@pytest.mark.parametrize(
    "error",
    [MailError("address does not exist", temporary=False), InvalidMessage("attachment gone")],
)
def test_queue_in_the_database_does_not_retry_permanent_errors(
    queue_app: Application, error: Exception
) -> None:
    transport = Recorder([error])
    queue_app.instance(Mailer, Mailer(transport, sender="noreply@shop.com", queue="mail", app=queue_app))
    queue_app.resolve(Mailer).queue(email(subject="Invoice"))
    with log_lines("remige") as everything:
        lines = work(queue_app, [time.time()])
    assert lines[-1].startswith('ERROR Job SendMail "Invoice": failed for good (attempt 1 of 3')
    assert transport.sent == []
    # a single error in the whole Remige log: the worker's, not the mailer's too
    assert [line for line in everything if line.startswith("ERROR")] == [lines[-1]]


def test_send_mail_should_retry() -> None:
    job = SendMail(email())
    assert job.should_retry(MailError("x", temporary=True)) is True
    assert job.should_retry(MailError("x", temporary=False)) is False
    assert job.should_retry(InvalidMessage("x")) is False
    assert job.should_retry(RuntimeError("x")) is True
    assert (job.tries, job.backoff) == (3, (60, 300, 900))


# -- attachments from the Storage ----------------------------------------------------------------------


def test_attachment_from_the_storage(tmp_path: Path) -> None:
    app = app_with(StorageProvider, STORAGE_ROOT=str(tmp_path))
    app.resolve(Storage).put("invoices/march.pdf", PDF)
    transport = Recorder()
    Mailer(transport, app=app).send(email(attachments=[Attachment.from_storage("invoices/march.pdf")]))
    assert transport.sent[0].attachments[0].content == PDF


def test_attachment_from_the_storage_without_storage_provider() -> None:
    mailer = Mailer(Recorder(), app=app_with())
    with pytest.raises(
        ConfigError,
        match="(?s)Attachment.from_storage\\(\\) reads the attachment from the Storage.*StorageProvider",
    ):
        mailer.send(email(attachments=[Attachment.from_storage("invoices/march.pdf")]))
    with pytest.raises(InvalidMessage, match="comes from the Storage"):
        Mailer(Recorder()).send(email(attachments=[Attachment.from_storage("invoices/march.pdf")]))


# -- log, file and failover ----------------------------------------------------------------------------


def test_log_transport(caplog: pytest.LogCaptureFixture) -> None:
    mailer = Mailer(LogTransport(), sender="Shop <noreply@shop.com>", reply_to="help@shop.com")
    with caplog.at_level(logging.INFO, logger="remige.mail"):
        mailer.send(
            email(
                to="Ada <ada@example.com>",
                cc="c@example.com",
                bcc="d@example.com",
                html="<p>Hi Ada</p>",
                text=None,
                attachments=[
                    Attachment("invoice.pdf", PDF * 300),
                    Attachment.inline("logo", b"\x89PNG\r\n\x1a\n"),
                ],
                tags=["invoices"],
                message_id="<1@shop.com>",
            )
        )
    assert caplog.records[-1].getMessage() == (
        "Email (not sent, MAIL_DRIVER=log)\n"
        "  From:       Shop <noreply@shop.com>\n"
        "  To:         Ada <ada@example.com>\n"
        "  Cc:         c@example.com\n"
        "  Bcc:        d@example.com\n"
        "  Reply-To:   help@shop.com\n"
        "  Subject:    Test\n"
        "  Attachment: invoice.pdf (application/pdf, 2 KB)\n"
        "  Attachment: logo (inline, image/png, 8 B)\n"
        "  HTML:       yes, 13 characters\n"
        "  Tags:       invoices\n"
        "  Message-ID: <1@shop.com>\n"
        "\n"
        "Hi Ada"
    )
    with caplog.at_level(logging.INFO, logger="remige.mail"):
        Mailer(LogTransport()).send(email(attachments=[Attachment("big.zip", b"x" * 3 * 1024 * 1024)]))
    assert "(no sender: set MAIL_FROM)" in caplog.text
    assert "big.zip (application/zip, 3.0 MB)" in caplog.text


def test_log_transport_on_its_own(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="remige.mail"):
        LogTransport().send(email())  # without a Mailer: no Message-ID
    assert "Message-ID" not in caplog.text and caplog.text.rstrip().endswith("Hi")


def test_file_transport(tmp_path: Path) -> None:
    transport = FileTransport(tmp_path / "mail")
    Mailer(transport, sender="noreply@shop.com").send(
        email(subject="Invoice – ready!", bcc="secret@example.com")
    )
    Mailer(transport).send(email(subject="???"))
    [first, second] = sorted((tmp_path / "mail").iterdir())
    assert first.name.endswith("-invoice-ready.eml")
    assert second.name.endswith("-email.eml")
    content = first.read_text()
    assert "Bcc: secret@example.com" in content  # in the file yes, to check it
    assert "From: noreply@shop.com" in content


def test_every_email_line_has_its_fields(tmp_path: Path) -> None:
    with log_fields("remige.mail") as fields:
        with_events(Listeners, Recorder()).send(email(subject="Top secret"))  # stopped
        Mailer(LogTransport()).send(email(subject="In the log"))
        Mailer(FileTransport(tmp_path)).send(email(subject="In the file"))
        Mailer(FailoverTransport([Recorder([MailError("down", temporary=True)]), Recorder()])).send(
            email(subject="Backup")
        )
        Mailer(Recorder()).send(email(to=["ada@example.com", "refused@example.com"], subject="Invoice"))

    [file] = tmp_path.iterdir()
    assert fields == [
        {"event.name": "remige.mail.cancelled", "remige.mail.subject": "Top secret"},
        {"event.name": "remige.mail.logged", "remige.mail.subject": "In the log"},
        {
            "event.name": "remige.mail.saved",
            "remige.mail.subject": "In the file",
            "remige.mail.file": str(file),
        },
        {
            "event.name": "remige.mail.failover",
            "remige.mail.subject": "Backup",
            "remige.mail.transport": "Recorder",
        },
        {"event.name": "remige.mail.refused", "remige.mail.subject": "Invoice", "remige.mail.refused": 1},
    ]


def test_failover_moves_to_the_next(caplog: pytest.LogCaptureFixture) -> None:
    broken, good = Recorder([MailError("down", temporary=True)]), Recorder()
    failover = FailoverTransport([broken, good])
    with caplog.at_level(logging.WARNING, logger="remige.mail"):
        Mailer(failover).send(email())
    assert len(good.sent) == 1
    assert 'Email "Test": sending with Recorder failed, trying the next one: down' in caplog.text
    assert "ERROR" not in caplog.text  # the second one sent it: nothing to report as an error


def test_an_email_that_did_not_leave_writes_no_error_the_caller_does() -> None:
    # the mailer only raises MailError: an ERROR here would duplicate the caller's
    failover = FailoverTransport(
        [Recorder([MailError("one", temporary=True)]), Recorder([MailError("two", temporary=True)])]
    )
    with log_lines("remige") as lines, pytest.raises(MailError):
        Mailer(failover).send(email(subject="Invoice"))
    assert lines == [
        'WARNING Email "Invoice": sending with Recorder failed, trying the next one: one',
        'WARNING Email "Invoice": sending with Recorder failed: two',  # the last: there is no next one
    ]


def test_failover_all_failed() -> None:
    failover = FailoverTransport([Recorder([MailError("one", temporary=False)]), Recorder([OSError("two")])])
    with pytest.raises(MailError, match="No transport sent the email. Recorder: one; Recorder: two") as error:
        failover.send(email())
    assert error.value.temporary is True  # the second could be retried
    permanent = FailoverTransport(
        [Recorder([MailError("a", temporary=False)]), Recorder([MailError("b", temporary=False)])]
    )
    with pytest.raises(MailError) as error:
        permanent.send(email())
    assert error.value.temporary is False
    assert error.value.refused == ()


def test_failover_keeps_the_refused_of_the_last() -> None:
    failover = FailoverTransport(
        [
            Recorder([MailError("one", temporary=False, refused=["bob@example.com"])]),
            Recorder([MailError("two", temporary=False, refused=["ada@example.com"])]),
        ]
    )
    with pytest.raises(MailError) as error:
        failover.send(email())
    assert error.value.refused == ("ada@example.com",)  # the reply that decided


def test_failover_does_not_insist_with_a_wrong_message() -> None:
    second = Recorder()
    with pytest.raises(InvalidMessage):
        FailoverTransport([Recorder([InvalidMessage("broken")]), second]).send(email())
    assert second.sent == []
    with pytest.raises(ValueError, match="at least two transports"):
        FailoverTransport([Recorder()])


def test_base_transport() -> None:
    transport = Recorder()
    assert transport.describe() == "Recorder"
    with Transport.session(transport) as send:  # the base session: send, one at a time
        send(email())
    assert len(transport.sent) == 1


def test_failover_with_real_smtp(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_mail = (421, "busy")
    backup = FakeSmtpServer().start()
    try:
        mailer = app_with(
            MAIL_DRIVER="failover",
            MAIL_FAILOVER="smtp,backup",
            MAIL_FROM="noreply@shop.com",
            MAIL_HOST=smtp_server.host,
            MAIL_PORT=str(smtp_server.port),
            MAIL_STARTTLS="false",
            MAIL_BACKUP_HOST=backup.host,
            MAIL_BACKUP_PORT=str(backup.port),
            MAIL_BACKUP_STARTTLS="false",
        ).resolve(Mailer)
        mailer.send(email(subject="Arrives anyway"))
        assert smtp_server.messages == []
        assert [m.email["Subject"] for m in backup.messages] == ["Arrives anyway"]
    finally:
        backup.stop()


def test_failover_says_the_server_name_once(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_data = (421, "busy")
    first = SmtpTransport(smtp_server.host, smtp_server.port, starttls=False, timeout=5)
    backup = SmtpTransport(smtp_server.host, smtp_server.port, starttls=False, timeout=5, name="backup")
    server = f"{smtp_server.host}:{smtp_server.port}"
    with log_lines("remige.mail") as lines, pytest.raises(MailError) as error:
        FailoverTransport([first, backup, Recorder([OSError("network down")])]).send(
            email(subject="Invoice", sender="noreply@shop.com")
        )
    busy = "the server replied 421 busy."
    assert str(error.value) == (
        f"No transport sent the email. smtp ({server}): {busy}; "
        f"backup ({server}): {busy}; Recorder: network down"  # without the name in the error: it adds it
    )
    then = "failed, trying the next one"
    assert lines == [
        f'WARNING Email "Invoice": sending with smtp ({server}) {then}: {busy}',
        f'WARNING Email "Invoice": sending with backup ({server}) {then}: {busy}',
        'WARNING Email "Invoice": sending with Recorder failed: network down',
    ]
