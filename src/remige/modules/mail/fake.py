"""For tests: :class:`FakeMailer`, which keeps the emails instead of sending them."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta

from .address import Address, Addresses
from .mailer import Mailer
from .message import Message
from .transport import Transport


@dataclass(frozen=True)
class QueuedMail:
    """An email queued with :meth:`FakeMailer.queue`."""

    message: Message
    delay: float = 0
    queue: str | None = None


class _Nowhere(Transport):
    def send(self, message: Message) -> None:  # pragma: no cover - FakeMailer does not use it
        raise AssertionError("FakeMailer does not use a transport.")


class FakeMailer(Mailer):
    """A Mailer for tests: nothing is sent, the emails stay in :attr:`sent` and :attr:`queued`.

    ::

        def test_welcome(app: Application) -> None:
            mailer = FakeMailer()
            app.instance(Mailer, mailer)

            app.resolve(Registration).register("ada@example.com")

            [email] = mailer.assert_sent(to="ada@example.com", subject="Welcome!")
            assert "Hi Ada" in email.text

    The emails are already **prepared** like the real ones: default sender, ``message_id``,
    text derived from the HTML. Attachments from files or the Storage are not read.
    """

    def __init__(
        self,
        *,
        sender: str | Address | None = None,
        reply_to: Addresses = None,
        to_override: Addresses = None,
    ) -> None:
        super().__init__(_Nowhere(), sender=sender, reply_to=reply_to, to_override=to_override)
        #: the emails sent, in order.
        self.sent: list[Message] = []
        #: the emails queued, in order.
        self.queued: list[QueuedMail] = []

    def send(self, message: Message) -> Message:
        prepared = self.prepare(message)
        self.sent.append(prepared)
        return prepared

    def send_many(self, messages: Sequence[Message]) -> list[Message]:
        return [self.send(message) for message in messages]

    async def send_async(self, message: Message) -> Message:
        return self.send(message)

    def queue(self, message: Message, *, delay: float | timedelta = 0, queue: str | None = None) -> Message:
        prepared = self.prepare(message, override=False)
        seconds = delay.total_seconds() if isinstance(delay, timedelta) else float(delay)
        self.queued.append(QueuedMail(prepared, seconds, queue))
        return prepared

    async def queue_async(
        self, message: Message, *, delay: float | timedelta = 0, queue: str | None = None
    ) -> Message:
        return self.queue(message, delay=delay, queue=queue)

    # -- assertions -------------------------------------------------------------------------

    def sent_to(self, address: str) -> list[Message]:
        """The emails sent to ``address`` (in ``to``, ``cc`` or ``bcc``)."""
        return [message for message in self.sent if _has(message, address)]

    def assert_sent(
        self,
        *,
        to: str | None = None,
        subject: str | None = None,
        where: Callable[[Message], bool] | None = None,
        times: int | None = None,
    ) -> list[Message]:
        """Check that at least one such email was sent (or exactly ``times``) and return them.

        Args:
            to: a recipient (in ``to``, ``cc`` or ``bcc``).
            subject: the exact subject.
            where: your condition, e.g. ``lambda m: "invoice.pdf" in [a.filename for a in m.attachments]``.
            times: exactly how many there must be.
        """
        return _check(self.sent, "sent", to, subject, where, times)

    def assert_nothing_sent(self) -> None:
        """Check that no email was sent."""
        if self.sent:
            raise AssertionError(
                f"No email should have been sent, but {len(self.sent)} were: {_list(self.sent)}."
            )

    def assert_queued(
        self,
        *,
        to: str | None = None,
        subject: str | None = None,
        where: Callable[[Message], bool] | None = None,
        times: int | None = None,
    ) -> list[Message]:
        """Like :meth:`assert_sent`, for the emails queued with ``queue()``."""
        return _check([item.message for item in self.queued], "queued", to, subject, where, times)

    def assert_nothing_queued(self) -> None:
        """Check that no email was queued."""
        if self.queued:
            messages = [item.message for item in self.queued]
            raise AssertionError(
                f"No email should have been queued, but {len(messages)} were: {_list(messages)}."
            )


def _has(message: Message, address: str) -> bool:
    wanted = address.strip().lower()
    return any(recipient.lower() == wanted for recipient in message.recipients)


def _check(
    messages: list[Message],
    verb: str,
    to: str | None,
    subject: str | None,
    where: Callable[[Message], bool] | None,
    times: int | None,
) -> list[Message]:
    found = [
        message
        for message in messages
        if (to is None or _has(message, to))
        and (subject is None or message.subject == subject)
        and (where is None or where(message))
    ]
    if (times is None and found) or (times is not None and len(found) == times):
        return found
    wanted = " ".join(
        part
        for part in (
            f"to {to}" if to else "",
            f"with subject '{subject}'" if subject is not None else "",
            "matching the condition" if where else "",
        )
        if part
    )
    expected = f"{times} email(s)" if times is not None else "an email"
    got = f"found {len(found)}" if times is not None else "found none"
    seen = _list(messages) if messages else "no emails"
    raise AssertionError(f"Expected {expected} {verb} {wanted}: {got}. There are: {seen}.".replace("  ", " "))


def _list(messages: list[Message]) -> str:
    return "; ".join(f"'{message.subject}' to {', '.join(message.recipients)}" for message in messages)
