"""Sending via SMTP: :class:`SmtpTransport`, with the standard library (``smtplib``)."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import TYPE_CHECKING, NoReturn

from ...exceptions import ConfigError
from .errors import InvalidMessage, MailError
from .message import Message
from .transport import Deliver, FailoverTransport, Transport

logger = logging.getLogger("remige.mail")

if TYPE_CHECKING:
    import smtplib


class SmtpTransport(Transport):
    """Sends emails to an SMTP server: your provider's (Amazon SES, Postmark, Mailgun,
    Brevo, Gmail, Aruba...) or your own.

    The connection is always encrypted: STARTTLS on port 587 (default) or direct TLS on 465
    (``use_ssl=True``). Login without encryption is refused, because the password would travel in
    clear text; for a local server you know is safe there is ``insecure_login=True``.

    Server errors become :class:`MailError`, with a clear message and the right ``temporary``:
    ``4xx`` and network problems can be retried, ``5xx`` cannot.

    By default each send opens and closes its own connection (``send_many`` uses one for all).
    With ``keepalive`` the connection stays open for those seconds after the last send, and
    the next email reuses it: useful in the queue worker, which sends one email per job.

    Args:
        name: the name in messages (``smtp``, or the one in ``MAIL_FAILOVER``).
        keepalive: the seconds to keep the connection open after a send (``0``: no).
            Before reusing it Remige sends ``NOOP``: if the server has closed it, it opens another
            one without having sent anything, so no email leaves twice.
        max_per_connection: after how many emails to reopen the connection (some servers limit them).
    """

    def __init__(
        self,
        host: str,
        port: int = 587,
        username: str | None = None,
        password: str | None = None,
        starttls: bool = True,
        use_ssl: bool = False,
        timeout: float = 10.0,
        insecure_login: bool = False,
        name: str = "smtp",
        keepalive: float = 0,
        max_per_connection: int = 100,
    ) -> None:
        if username and not starttls and not use_ssl and not insecure_login:
            raise ConfigError(
                "SMTP login without encryption: the password would travel in clear text. Turn on "
                "MAIL_STARTTLS or MAIL_SSL; if the server is local and you know it, set "
                "MAIL_INSECURE_LOGIN=true."
            )
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.starttls = starttls
        self.use_ssl = use_ssl
        self.timeout = timeout
        self.name = name
        if keepalive < 0:
            raise ConfigError(f"MAIL_KEEPALIVE cannot be negative ({keepalive:g}): 0 turns it off.")
        if max_per_connection < 1:
            raise ConfigError("max_per_connection must be at least 1.")
        self.keepalive = keepalive
        self.max_per_connection = max_per_connection
        # smtplib cannot handle two threads on the same connection; reentrant: a MailSent listener
        # can send another email while the session is open
        self._lock = threading.RLock()
        self._kept: smtplib.SMTP | None = None
        self._kept_pid = 0
        self._kept_sent = 0
        self._last_used = 0.0
        self._timer: threading.Timer | None = None

    @property
    def server(self) -> str:
        """``host:port``."""
        return f"{self.host}:{self.port}"

    def describe(self) -> str:
        return f"{self.name} ({self.server})"

    def send(self, message: Message) -> Sequence[str]:
        with self.session() as deliver:
            return deliver(message) or ()

    @contextmanager
    def session(self) -> Iterator[Deliver]:
        """One connection for several emails: ``send_many`` does not redo the TLS handshake every time."""
        if self.keepalive > 0:
            with self._lock:
                try:
                    yield self._deliver_kept
                finally:
                    self._schedule_close()
            return
        try:
            connection = self._connect()
        except Exception as exc:
            _raise(exc, self)
        try:
            yield lambda message: self._deliver(connection, message)
        finally:
            try:
                connection.quit()  # a failed QUIT changes nothing: the emails have already left
            except Exception:  # noqa: BLE001
                connection.close()

    def close(self) -> None:
        """Closes the connection kept open by ``keepalive``, if any (when the app shuts down)."""
        with self._lock:
            self._drop()

    def _deliver_kept(self, message: Message) -> tuple[str, ...]:
        """Sends on the connection kept open (with the lock held), opening it if needed."""
        connection = self._reusable()
        if connection is None:
            try:
                connection = self._connect()
            except Exception as exc:
                _raise(exc, self)
            self._kept, self._kept_pid, self._kept_sent = connection, os.getpid(), 0
        try:
            refused = self._deliver(connection, message)
        except BaseException:
            self._drop()  # after an error the conversation's state is not certain: start over
            raise
        self._kept_sent += 1
        self._last_used = time.monotonic()
        return refused

    def _reusable(self) -> smtplib.SMTP | None:
        """The open connection, if it can still be used; otherwise closes it and gives ``None``."""
        connection = self._kept
        if connection is None:
            return None
        fresh = (
            self._kept_pid == os.getpid()  # a child process does not use the parent's connection
            and self._kept_sent < self.max_per_connection
            and time.monotonic() - self._last_used < self.keepalive
        )
        if fresh:
            try:
                code, _ = connection.noop()  # still there? If not, nothing has left
            except Exception:  # noqa: BLE001
                code = 0
            if code == 250:
                return connection
        self._drop()
        return None

    def _drop(self) -> None:
        connection, self._kept = self._kept, None
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if connection is None:
            return
        try:
            connection.quit()
        except Exception:  # noqa: BLE001 - already closed by the server: that's fine
            connection.close()

    def _schedule_close(self) -> None:
        """Closes the connection when it stays idle for ``keepalive`` seconds."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._kept is None:
            return
        self._timer = threading.Timer(self.keepalive, self._close_if_idle)
        self._timer.daemon = True  # does not keep the process alive
        self._timer.start()

    def _close_if_idle(self) -> None:
        with self._lock:
            if self._kept is not None and time.monotonic() - self._last_used >= self.keepalive:
                self._drop()

    def ping(self) -> tuple[int, str]:
        """Connects and sends ``NOOP``, without login and without sending anything: the health check."""
        connection = self._open()
        with connection:
            code, reply = connection.noop()
        return code, reply.decode(errors="replace")

    def _open(self) -> smtplib.SMTP:
        import smtplib  # only when needed: smtplib and ssl cost ~15 ms at startup
        import ssl

        if self.use_ssl:
            context = ssl.create_default_context()
            return smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout, context=context)
        return smtplib.SMTP(self.host, self.port, timeout=self.timeout)

    def _connect(self) -> smtplib.SMTP:
        import ssl

        connection = self._open()
        try:
            if self.starttls and not self.use_ssl:
                connection.starttls(context=ssl.create_default_context())
            if self.username:
                connection.login(self.username, self.password or "")
        except BaseException:
            connection.close()
            raise
        return connection

    def _deliver(self, connection: smtplib.SMTP, message: Message) -> tuple[str, ...]:
        sender = message._sender
        if sender is None:
            raise InvalidMessage(
                "The sender is missing: set MAIL_FROM in .env (e.g. MAIL_FROM=Shop <noreply@shop.com>) "
                "or pass sender=... to the Message."
            )
        recipients = [address.ascii_email for address in message._all()]
        start = time.monotonic()
        try:
            refused = connection.send_message(
                message.to_email(),
                from_addr=sender.ascii_email,
                to_addrs=recipients,
            )
        except Exception as exc:
            _raise(
                exc, self, [address for item in message._all() for address in (item.email, item.ascii_email)]
            )
        accepted = len(recipients) - len(refused)
        # the count, not the addresses: they are personal data, and logs are kept for a long time
        elapsed = round((time.monotonic() - start) * 1000)
        logger.info(
            'Email "%s": sent with %s in %s ms, %s %s',
            message.subject,
            self.describe(),
            elapsed,
            accepted,
            "recipient" if accepted == 1 else "recipients",
            extra={
                "event.name": "remige.mail.sent",
                "remige.mail.subject": message.subject,
                "remige.mail.transport": self.describe(),
                "remige.mail.duration_ms": elapsed,
                "remige.mail.recipients": accepted,
            },
        )
        return tuple(refused)


def smtp_transports(transport: Transport) -> list[SmtpTransport]:
    """The SMTP servers of a transport: itself, or those of a failover (for the health check)."""
    if isinstance(transport, SmtpTransport):
        return [transport]
    if isinstance(transport, FailoverTransport):
        return [item for item in transport.transports if isinstance(item, SmtpTransport)]
    return []


def smtp_error(exc: BaseException, transport: SmtpTransport, recipients: Sequence[str] = ()) -> BaseException:
    """The ``smtplib`` (or network) error as a :class:`MailError`, with a clear message.

    Errors that do not come from SMTP or the network stay as they are. The addresses in
    ``recipients`` (the email's recipients) become ``<recipient>`` in the server's reply: the
    message ends up in the log, and addresses are personal data.
    """
    import smtplib
    import socket
    import ssl

    hide = _hider(recipients)
    where = transport.describe()
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return MailError(
            f"{where}: username and password refused ({_reply(exc, hide)}). "
            "Check MAIL_USERNAME and MAIL_PASSWORD.",
            temporary=_temporary(exc.smtp_code),
        )
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return MailError(
            f"{where}: sender {exc.sender} refused ({_reply(exc, hide)}). "
            "The server only accepts the senders it allows you to use (often a verified domain): "
            "check MAIL_FROM.",
            temporary=_temporary(exc.smtp_code),
        )
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        refused = tuple(exc.recipients)
        hide = _hider([*recipients, *refused])
        # once per reply: with 100 recipients, "unknown user" is read only once
        replies = dict.fromkeys(
            hide(f"{code} {text.decode(errors='replace')}".strip()) for code, text in exc.recipients.values()
        )
        temporary = bool(refused) and all(_temporary(code) for code, _ in exc.recipients.values())
        count = len(refused)
        what = "the recipient was refused" if count == 1 else f"all {count} recipients were refused"
        return MailError(
            f"{where}: {what} ({'; '.join(replies)}). The addresses are in MailError.refused.",
            temporary=temporary,
            refused=refused,
        )
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return MailError(
            f"{where}: the server does not support what you ask ({hide(str(exc))}). Port 587: "
            "MAIL_STARTTLS=true and MAIL_SSL=false; port 465: MAIL_SSL=true. Without username and "
            "password, leave MAIL_USERNAME empty.",
            temporary=False,
        )
    if isinstance(exc, smtplib.SMTPResponseException):
        return MailError(
            f"{where}: the server replied {_reply(exc, hide)}.", temporary=_temporary(exc.smtp_code)
        )
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return MailError(f"{where}: the connection was closed ({hide(str(exc))}).", temporary=True)
    if isinstance(exc, smtplib.SMTPException):
        return MailError(f"{where}: {hide(str(exc))}.", temporary=True)
    if isinstance(exc, ssl.SSLCertVerificationError):
        reason = getattr(exc, "verify_message", None) or exc
        return MailError(
            f"{where}: the server's TLS certificate is not valid ({reason}). "
            "Check MAIL_HOST: it must be the name written in the certificate.",
            temporary=False,
        )
    if isinstance(exc, ssl.SSLError):
        return MailError(
            f"{where}: TLS error ({exc}). Port 465: MAIL_SSL=true; "
            "port 587: MAIL_STARTTLS=true and MAIL_SSL=false.",
            temporary=False,
        )
    if isinstance(exc, socket.gaierror):
        return MailError(
            f"{where}: server {transport.host} not found ({exc}). Check MAIL_HOST.", temporary=True
        )
    if isinstance(exc, TimeoutError):
        return MailError(f"{where}: no reply within {transport.timeout:g} s.", temporary=True)
    if isinstance(exc, ConnectionRefusedError):
        return MailError(
            f"{where}: connection refused. Is the port right (usually 587, or 465 with MAIL_SSL=true)?",
            temporary=True,
        )
    if isinstance(exc, OSError):
        return MailError(f"{where}: cannot connect ({exc}).", temporary=True)
    return exc


def _raise(exc: Exception, transport: SmtpTransport, recipients: Sequence[str] = ()) -> NoReturn:
    error = smtp_error(exc, transport, recipients)
    if error is exc:
        raise exc
    # from None: smtplib's exception has the addresses (SMTPRecipientsRefused: {'ada@...': ...}),
    # and a traceback would print it in the log and in failed_jobs; the MailError has the rest
    raise error from None


def _hider(recipients: Sequence[str]) -> Callable[[str], str]:
    """A function that replaces the recipients' addresses with ``<recipient>``.

    Case does not matter: the server may rewrite them. The longest first, so that
    ``ada@example.com`` does not leave a piece of ``ada@example.com.it``.
    """
    addresses = sorted({address for address in recipients if address}, key=len, reverse=True)
    if not addresses:
        return lambda text: text
    any_of = "|".join(re.escape(address) for address in addresses)
    # <ada@example.com>, as many servers write it, becomes <recipient> and not <<recipient>>
    pattern = re.compile(f"<(?:{any_of})>|(?:{any_of})", re.IGNORECASE)
    return lambda text: pattern.sub("<recipient>", text)


def _temporary(code: int) -> bool:
    return 400 <= code < 500


def _reply(exc: smtplib.SMTPResponseException, hide: Callable[[str], str]) -> str:
    text = (
        exc.smtp_error.decode(errors="replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
    )
    return hide(f"{exc.smtp_code} {text}".strip())
