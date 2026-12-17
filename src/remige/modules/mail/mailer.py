"""The :class:`Mailer` service and the :class:`MailSending` and :class:`MailSent` events."""

from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from ...exceptions import ConfigError
from .address import Address, Addresses, parse_addresses
from .errors import MailError
from .message import Message, new_message_id
from .transport import Deliver, Transport

if TYPE_CHECKING:
    from ...application import Application

logger = logging.getLogger("remige.mail")


@dataclass
class MailSending:
    """Event: an email is about to leave (with ``EventsProvider`` on).

    A listener can **change** it (``event.message = replace(event.message, ...)``) or
    **stop** it (``event.cancel()``). This holds for listeners run right away: a ``queued`` one
    gets a copy, too late to change anything.
    """

    message: Message
    cancelled: bool = False

    def cancel(self) -> None:
        """Do not send this email: ``send()`` returns ``None``."""
        self.cancelled = True


@dataclass(frozen=True)
class MailSent:
    """Event: an email has left (with ``EventsProvider`` on).

    ``refused`` are the recipients the server refused while accepting the others.
    """

    message: Message
    refused: tuple[str, ...] = ()


class Mailer:
    """Sends emails: ask for it in a service's constructor.

    ::

        class Invoices:
            def __init__(self, mailer: Mailer) -> None:
                self.mailer = mailer

            def send(self, customer: Customer, pdf: bytes) -> None:
                self.mailer.queue(
                    Message(
                        to=customer.email,
                        subject="Your invoice",
                        html="<p>Hi, your invoice is attached.</p>",
                        attachments=[Attachment("invoice.pdf", pdf)],
                    )
                )

    How the email leaves is up to the transport (``MAIL_DRIVER``): the service does not know.

    Args:
        transport: who delivers the emails (:class:`Transport`).
        sender: the sender when the message does not say (``MAIL_FROM``).
        reply_to: who to reply to when the message does not say (``MAIL_REPLY_TO``).
        to_override: if set, **all** emails go only to these addresses (``MAIL_TO_OVERRIDE``):
            for staging and testing, without writing to real customers.
        queue: the queue of the email jobs (``MAIL_QUEUE``; default: the one in ``QUEUE_NAME``).
        app: the application, for events, the queue and Storage attachments.
    """

    def __init__(
        self,
        transport: Transport,
        *,
        sender: str | Address | None = None,
        reply_to: Addresses = None,
        to_override: Addresses = None,
        queue: str | None = None,
        app: Application | None = None,
    ) -> None:
        self.transport = transport
        self.sender = None if sender is None else Address.parse(sender)
        self.reply_to = parse_addresses(reply_to, "reply_to")
        self.to_override = parse_addresses(to_override, "to_override")
        self.queue_name = queue
        self.app = app

    # -- sending -------------------------------------------------------------------------------

    def send(self, message: Message) -> Message | None:
        """Sends ``message`` right away and returns the email as it left (with ``message_id``).

        Returns ``None`` if a :class:`MailSending` listener stopped it.

        Raises:
            MailError: if sending fails.
            InvalidMessage: if an attachment can no longer be found.
        """
        sent = self._send_all([message])
        return sent[0] if sent else None

    def send_many(self, messages: Sequence[Message]) -> list[Message]:
        """Sends several emails over **a single connection** (with SMTP: a single TLS handshake).

        Returns those that left. If one fails, the previous ones have already left: the
        :class:`MailError` says how many.
        """
        return self._send_all(list(messages))

    async def send_async(self, message: Message) -> Message | None:
        """Like :meth:`send`, from ``async`` code: sending runs in a thread, without blocking the loop.

        ``async`` listeners of :class:`MailSending` and :class:`MailSent` are awaited.
        """
        prepared = self.prepare(message)
        events = self._events()
        if events is not None:
            sending = MailSending(prepared)
            await events.dispatch_async(sending)
            if sending.cancelled:
                _cancelled(prepared)
                return None
            prepared = sending.message

        def deliver() -> tuple[str, ...]:
            with self.transport.session() as send:
                return self._deliver(send, prepared)

        refused = await asyncio.to_thread(deliver)
        if events is not None:
            await events.dispatch_async(MailSent(prepared, refused))
        return prepared

    # -- queued --------------------------------------------------------------------------------

    def queue(self, message: Message, *, delay: float | timedelta = 0, queue: str | None = None) -> Message:
        """Queues ``message``: ``remige queue:work`` sends it, with up to 3 tries.

        The web request does not wait for the mail server, and a server that is down does not lose
        the email: the worker retries after 1, 5 and 15 minutes. A permanent error (address that does
        not exist, sender refused) is not retried. Inside a transaction, it leaves after the commit.

        Returns the email with its ``message_id``, already decided: it stays the same across tries.

        Args:
            delay: wait before sending it (seconds or ``timedelta``).
            queue: the queue, if different from ``MAIL_QUEUE``.
        """
        prepared = self.prepare(message, override=False)
        self._queue().push(self._job(prepared), delay=delay, queue=queue or self.queue_name)
        return prepared

    async def queue_async(
        self, message: Message, *, delay: float | timedelta = 0, queue: str | None = None
    ) -> Message:
        """Like :meth:`queue`, from ``async`` code."""
        prepared = self.prepare(message, override=False)
        await self._queue().push_async(self._job(prepared), delay=delay, queue=queue or self.queue_name)
        return prepared

    # -- preparing -----------------------------------------------------------------------------

    def close(self) -> None:
        """Closes the transport (e.g. the SMTP connection kept open by ``MAIL_KEEPALIVE``).

        ``app.shutdown()`` calls it, as for the other singletons.
        """
        self.transport.close()

    def prepare(self, message: Message, *, override: bool = True) -> Message:
        """The complete email: default sender and ``reply_to``, ``message_id``, and
        ``MAIL_TO_OVERRIDE`` if set. It is what listeners and tests see."""
        if not isinstance(message, Message):
            raise TypeError(f"The Mailer sends a Message, not {type(message).__name__}.")
        sender = message.sender or self.sender
        changes: dict[str, Any] = {"sender": sender}
        if not message.reply_to and self.reply_to:
            changes["reply_to"] = self.reply_to
        if message.message_id is None:
            changes["message_id"] = new_message_id(sender.domain if isinstance(sender, Address) else None)
        if override and self.to_override:
            headers = dict(message.headers)
            headers["X-Remige-Original-To"] = _join(message.to) or "(none)"
            if message.cc:
                headers["X-Remige-Original-Cc"] = _join(message.cc)
            changes.update(to=self.to_override, cc=(), bcc=(), headers=headers)
        return replace(message, **changes)

    # -- internals -----------------------------------------------------------------------------

    def _send_all(self, messages: list[Message]) -> list[Message]:
        events = self._events()
        ready: list[Message] = []
        for message in messages:
            prepared = self.prepare(message)
            if events is not None:
                sending = MailSending(prepared)
                events.dispatch(sending)
                if sending.cancelled:
                    _cancelled(prepared)
                    continue
                prepared = sending.message
            ready.append(prepared)
        sent: list[Message] = []
        if not ready:
            return sent
        try:
            with self.transport.session() as deliver:
                for prepared in ready:
                    refused = self._deliver(deliver, prepared)
                    sent.append(prepared)
                    if events is not None:
                        events.dispatch(MailSent(prepared, refused))
        except MailError as exc:
            if sent:
                raise MailError(
                    f"{exc} ({len(sent)} of {len(ready)} sent before the error)",
                    temporary=exc.temporary,
                    refused=exc.refused,
                ) from exc
            raise
        return sent

    def _deliver(self, deliver: Deliver, message: Message) -> tuple[str, ...]:
        storage = self._storage_reader(message)
        loaded = replace(
            message, attachments=[attachment.load(storage) for attachment in message.attachments]
        )
        refused = tuple(deliver(loaded) or ())
        if refused:
            # ERROR: the email does not reach them, and no exception says so (the others got it).
            # How many, not who: addresses are personal data; the MailSent event has them
            logger.error(
                'Email "%s": %s by the server (the addresses are in MailSent.refused)',
                message.subject,
                "1 recipient refused" if len(refused) == 1 else f"{len(refused)} recipients refused",
                extra={
                    "event.name": "remige.mail.refused",
                    "remige.mail.subject": message.subject,
                    "remige.mail.refused": len(refused),
                },
            )
        return refused

    def _storage_reader(self, message: Message) -> Callable[[str], bytes] | None:
        if self.app is None or not any(a.storage_path is not None for a in message.attachments):
            return None
        from ..storage import Storage

        if not self.app.container.is_registered(Storage):
            from .._activation import inactive

            raise ConfigError(
                inactive(
                    self.app, "storage", "Attachment.from_storage() reads the attachment from the Storage"
                )
            )
        storage = self.app.resolve(Storage)
        return lambda path: storage.path(path).read_bytes()

    def _events(self) -> Any:
        """The events service, if ``EventsProvider`` is on (otherwise ``None``)."""
        if self.app is None or "remige.modules.events.events" not in sys.modules:
            return None  # never imported: EventsProvider is not there
        from ..events.events import Events

        return self.app.resolve(Events) if self.app.container.is_registered(Events) else None

    def _queue(self) -> Any:
        if self.app is None:
            raise ConfigError(
                "mailer.queue() needs the application's Mailer (MailProvider), with QueueProvider on."
            )
        from ..queue.queues import Queue

        if not self.app.container.is_registered(Queue):
            from .._activation import inactive

            raise ConfigError(inactive(self.app, "queue", "mailer.queue() puts the email in the queue"))
        return self.app.resolve(Queue)

    @staticmethod
    def _job(message: Message) -> Any:
        from .job import SendMail

        return SendMail(message)


def _join(addresses: object) -> str:
    return ", ".join(str(address) for address in addresses)  # type: ignore[attr-defined]


def _cancelled(message: Message) -> None:
    logger.info(
        'Email "%s": stopped by a MailSending listener, not sent',
        message.subject,
        extra={"event.name": "remige.mail.cancelled", "remige.mail.subject": message.subject},
    )
