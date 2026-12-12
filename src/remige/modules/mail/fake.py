"""Per i test: :class:`FakeMailer`, che tiene le email invece di inviarle."""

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
    """Un'email messa in coda con :meth:`FakeMailer.queue`."""

    message: Message
    delay: float = 0
    queue: str | None = None


class _Nowhere(Transport):
    def send(self, message: Message) -> None:  # pragma: no cover - FakeMailer non lo usa
        raise AssertionError("FakeMailer non usa un trasporto.")


class FakeMailer(Mailer):
    """Un Mailer per i test: niente invii, le email restano in :attr:`sent` e :attr:`queued`.

    ::

        def test_benvenuto(app: Application) -> None:
            mailer = FakeMailer()
            app.instance(Mailer, mailer)

            app.resolve(Registrazione).registra("ada@example.com")

            [email] = mailer.assert_sent(to="ada@example.com", subject="Benvenuta!")
            assert "Ciao Ada" in email.text

    Le email sono già **preparate** come quelle vere: mittente predefinito, ``message_id``,
    testo ricavato dall'HTML. Gli allegati da file o Storage non vengono letti.
    """

    def __init__(
        self,
        *,
        sender: str | Address | None = None,
        reply_to: Addresses = None,
        to_override: Addresses = None,
    ) -> None:
        super().__init__(_Nowhere(), sender=sender, reply_to=reply_to, to_override=to_override)
        #: le email inviate, in ordine.
        self.sent: list[Message] = []
        #: le email messe in coda, in ordine.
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

    # -- verifiche --------------------------------------------------------------------------

    def sent_to(self, address: str) -> list[Message]:
        """Le email inviate a ``address`` (in ``to``, ``cc`` o ``bcc``)."""
        return [message for message in self.sent if _has(message, address)]

    def assert_sent(
        self,
        *,
        to: str | None = None,
        subject: str | None = None,
        where: Callable[[Message], bool] | None = None,
        times: int | None = None,
    ) -> list[Message]:
        """Controlla che sia partita almeno un'email così (o esattamente ``times``) e le restituisce.

        Args:
            to: un destinatario (in ``to``, ``cc`` o ``bcc``).
            subject: l'oggetto esatto.
            where: una condizione tua, es. ``lambda m: "fattura.pdf" in [a.filename for a in m.attachments]``.
            times: quante devono essere, esattamente.
        """
        return _check(self.sent, "inviata", to, subject, where, times)

    def assert_nothing_sent(self) -> None:
        """Controlla che non sia partita nessuna email."""
        if self.sent:
            raise AssertionError(
                f"Nessuna email doveva partire, ne sono partite {len(self.sent)}: {_list(self.sent)}."
            )

    def assert_queued(
        self,
        *,
        to: str | None = None,
        subject: str | None = None,
        where: Callable[[Message], bool] | None = None,
        times: int | None = None,
    ) -> list[Message]:
        """Come :meth:`assert_sent`, per le email messe in coda con ``queue()``."""
        return _check([item.message for item in self.queued], "messa in coda", to, subject, where, times)

    def assert_nothing_queued(self) -> None:
        """Controlla che nessuna email sia stata messa in coda."""
        if self.queued:
            messages = [item.message for item in self.queued]
            raise AssertionError(
                f"Nessuna email doveva andare in coda, ce ne sono {len(messages)}: {_list(messages)}."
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
            f"a {to}" if to else "",
            f"con oggetto '{subject}'" if subject is not None else "",
            "che rispetta la condizione" if where else "",
        )
        if part
    )
    expected = f"{times} email" if times is not None else "Un'email"
    got = f"ne ho trovate {len(found)}" if times is not None else "nessuna"
    seen = _list(messages) if messages else "nessuna email"
    raise AssertionError(f"{expected} {verb} {wanted}: {got}. Ci sono: {seen}.".replace("  ", " "))


def _list(messages: list[Message]) -> str:
    return "; ".join(f"'{message.subject}' a {', '.join(message.recipients)}" for message in messages)
