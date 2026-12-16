"""The transports: **how** an email leaves. The :class:`Mailer` decides what to send, the transport delivers.

- :class:`Transport`: the interface, to implement for a service of yours (e.g. a provider's HTTP API);
- :class:`LogTransport`: writes the email to the log (``MAIL_DRIVER=log``, the default);
- :class:`FileTransport`: saves each email to a ``.eml`` file (``MAIL_DRIVER=file``);
- :class:`FailoverTransport`: tries several transports in order (``MAIL_DRIVER=failover``);
- ``SmtpTransport``, in ``smtp.py``: really sends, via SMTP (``MAIL_DRIVER=smtp``).
"""

from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path

from .errors import InvalidMessage, MailError
from .message import Message

logger = logging.getLogger("remige.mail")

#: the function that delivers an email; returns the refused addresses (or ``None``: none).
type Deliver = Callable[[Message], Sequence[str] | None]


class Transport(ABC):
    """Delivers emails. It gets a **ready** :class:`Message`: sender set, text derived from
    the HTML, ``message_id`` assigned, attachments already read (``attachment.content``).

    For a service of yours, :meth:`send` is enough::

        class PostmarkTransport(Transport):
            def send(self, message: Message) -> None:
                ...  # an HTTPS request to the API, with the message's fields

    Errors: raise :class:`MailError` with ``temporary=True`` if retrying later may work
    (server down, too many requests), ``False`` otherwise (address refused, wrong
    credentials). With ``mailer.queue()`` it decides whether the job is retried.
    """

    @abstractmethod
    def send(self, message: Message) -> Sequence[str] | None:
        """Delivers ``message``. Returns the refused recipients, if the service says so."""

    @contextmanager
    def session(self) -> Iterator[Deliver]:
        """A session for several emails in a row (``send_many``): SMTP uses a single connection."""
        yield self.send

    def describe(self) -> str:
        """The transport in one line, for ``remige mail:test`` and error messages."""
        return type(self).__name__

    def close(self) -> None:
        """Frees the resources (e.g. a connection kept open). ``app.shutdown()`` calls it."""
        return None  # by default there is nothing to close


class LogTransport(Transport):
    """Sends nothing: writes the email to the log, with recipients, attachments and text. For development.

    Args:
        log: the logger (default ``remige.mail``). With ``MAIL_DRIVER=log`` the provider passes
            the application's one.
    """

    def __init__(self, log: logging.Logger | None = None) -> None:
        self.log = log or logger

    def send(self, message: Message) -> None:
        self.log.info(
            "%s",
            describe_message(message, "Email (not sent, MAIL_DRIVER=log)"),
            extra={"event.name": "remige.mail.logged", "remige.mail.subject": message.subject},
        )

    def describe(self) -> str:
        return "log (emails go to the log, they do not leave)"


class FileTransport(Transport):
    """Sends nothing: saves each email to a ``.eml`` file in the ``directory`` folder.

    A ``.eml`` file opens with a double click in Thunderbird, Outlook or Apple Mail: you see the real
    email, with the HTML, the images and the attachments. The file also contains ``Bcc``, which the
    sent email does not have, so you can check the hidden recipients too.
    """

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)

    def send(self, message: Message) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        slug = re.sub(r"[^a-z0-9]+", "-", message.subject.lower()).strip("-")[:40] or "email"
        file = self.directory / f"{stamp}-{slug}.eml"
        file.write_bytes(message.to_email(include_bcc=True).as_bytes())
        logger.info(
            'Email "%s": saved to %s (MAIL_DRIVER=file, not sent)',
            message.subject,
            file,
            extra={
                "event.name": "remige.mail.saved",
                "remige.mail.subject": message.subject,
                "remige.mail.file": str(file),
            },
        )

    def describe(self) -> str:
        return f"file (in {self.directory}, they do not leave)"


class FailoverTransport(Transport):
    """Tries the transports in order: if the first one fails, the second, and so on.

    An error in the message (:class:`InvalidMessage`) does not move on to the next one: it would be
    the same. If none succeeds, :class:`MailError` with the errors of all of them.
    """

    def __init__(self, transports: Sequence[Transport]) -> None:
        if len(transports) < 2:
            raise ValueError("FailoverTransport needs at least two transports.")
        self.transports = tuple(transports)

    def send(self, message: Message) -> Sequence[str] | None:
        with self.session() as deliver:
            return deliver(message)

    @contextmanager
    def session(self) -> Iterator[Deliver]:
        """A session per transport, opened only when needed: ``send_many`` uses one connection per server."""
        with ExitStack() as stack:
            open_sessions: dict[int, Deliver] = {}

            def deliver(message: Message) -> Sequence[str] | None:
                errors: list[tuple[Transport, Exception]] = []
                for index, transport in enumerate(self.transports):
                    try:
                        if index not in open_sessions:
                            open_sessions[index] = stack.enter_context(transport.session())
                        return open_sessions[index](message)
                    except InvalidMessage:
                        raise
                    except Exception as exc:  # noqa: BLE001 - a transport of yours can raise anything
                        open_sessions.pop(index, None)  # the next email opens a new session
                        # WARNING: if the next one succeeds the email leaves; if none succeeds,
                        # MailError tells the caller, who writes it to the log as ERROR
                        last = index == len(self.transports) - 1
                        logger.warning(
                            'Email "%s": sending with %s failed%s: %s',
                            message.subject,
                            transport.describe(),
                            "" if last else ", trying the next one",
                            _reason(transport, exc),
                            extra={
                                "event.name": "remige.mail.failover",
                                "remige.mail.subject": message.subject,
                                "remige.mail.transport": transport.describe(),
                            },
                        )
                        errors.append((transport, exc))
                summary = "; ".join(
                    f"{transport.describe()}: {_reason(transport, error)}" for transport, error in errors
                )
                temporary = any(getattr(error, "temporary", True) for _, error in errors)
                # the refused of the last transport tried: its reply is the one that decided
                refused = getattr(errors[-1][1], "refused", ())
                raise MailError(
                    f"No transport sent the email. {summary}", temporary=temporary, refused=refused
                )

            yield deliver

    def describe(self) -> str:
        return "failover: " + " → ".join(transport.describe() for transport in self.transports)

    def close(self) -> None:
        for transport in self.transports:
            transport.close()


def describe_message(message: Message, title: str) -> str:
    """The email in a few readable lines: who, what, which attachments, and the text."""
    lines = [title]

    def row(label: str, value: str) -> None:
        lines.append(f"  {label:<11} {value}")

    row("From:", str(message.sender) if message.sender else "(no sender: set MAIL_FROM)")
    for label, addresses in (("To:", message.to), ("Cc:", message.cc), ("Bcc:", message.bcc)):
        if addresses:
            row(label, ", ".join(str(address) for address in addresses))  # type: ignore[union-attr]
    if message.reply_to:
        row("Reply-To:", ", ".join(str(address) for address in message.reply_to))  # type: ignore[union-attr]
    row("Subject:", message.subject)
    for attachment in message.attachments:
        size = f", {format_size(attachment.size)}" if attachment.size is not None else ""
        kind = "inline, " if attachment.is_inline else ""
        row("Attachment:", f"{attachment.filename} ({kind}{attachment.mimetype}{size})")
    if message.html is not None:
        row("HTML:", f"yes, {len(message.html)} characters")
    if message.tags:
        row("Tags:", ", ".join(message.tags))
    if message.message_id:
        row("Message-ID:", message.message_id)
    lines.append("")
    lines.append(message.text or "")
    return "\n".join(lines)


def format_size(size: int) -> str:
    """``532 B``, ``12 KB``, ``3.4 MB``."""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{round(size / 1024)} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _reason(transport: Transport, error: Exception) -> str:
    """The error's text without the transport's name, if it already starts with it.

    :class:`SmtpTransport` errors start with ``smtp (host:port): ``: the failover puts the name
    in front of every error, and without this it would appear twice.
    """
    return str(error).removeprefix(f"{transport.describe()}: ")
