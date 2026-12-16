"""Il servizio :class:`Mailer` e gli eventi :class:`MailSending` e :class:`MailSent`."""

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
    """Evento: un'email sta per partire (con ``EventsProvider`` attivo).

    Un listener può **cambiarla** (``evento.message = replace(evento.message, ...)``) o
    **fermarla** (``evento.cancel()``). Vale per i listener eseguiti subito: uno ``queued`` riceve
    una copia, troppo tardi per cambiare qualcosa.
    """

    message: Message
    cancelled: bool = False

    def cancel(self) -> None:
        """Non inviare quest'email: ``send()`` restituisce ``None``."""
        self.cancelled = True


@dataclass(frozen=True)
class MailSent:
    """Evento: un'email è partita (con ``EventsProvider`` attivo).

    ``refused`` sono i destinatari che il server ha rifiutato mentre accettava gli altri.
    """

    message: Message
    refused: tuple[str, ...] = ()


class Mailer:
    """Invia le email: chiedilo nel costruttore di un servizio.

    ::

        class Fatture:
            def __init__(self, mailer: Mailer) -> None:
                self.mailer = mailer

            def invia(self, cliente: Cliente, pdf: bytes) -> None:
                self.mailer.queue(
                    Message(
                        to=cliente.email,
                        subject="La tua fattura",
                        html="<p>Ciao, in allegato la fattura.</p>",
                        attachments=[Attachment("fattura.pdf", pdf)],
                    )
                )

    Come parte l'email lo decide il trasporto (``MAIL_DRIVER``): il servizio non lo sa.

    Args:
        transport: chi consegna le email (:class:`Transport`).
        sender: il mittente quando il messaggio non lo dice (``MAIL_FROM``).
        reply_to: a chi rispondere quando il messaggio non lo dice (``MAIL_REPLY_TO``).
        to_override: se c'è, **tutte** le email vanno solo a questi indirizzi (``MAIL_TO_OVERRIDE``):
            per staging e collaudo, senza scrivere ai clienti veri.
        queue: la coda dei job delle email (``MAIL_QUEUE``; default: quella di ``QUEUE_NAME``).
        app: l'applicazione, per gli eventi, la coda e gli allegati dello Storage.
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

    # -- inviare ----------------------------------------------------------------------------

    def send(self, message: Message) -> Message | None:
        """Invia subito ``message`` e restituisce l'email così com'è partita (con ``message_id``).

        Restituisce ``None`` se un listener di :class:`MailSending` l'ha fermata.

        Raises:
            MailError: se l'invio non riesce.
            InvalidMessage: se un allegato non si trova più.
        """
        sent = self._send_all([message])
        return sent[0] if sent else None

    def send_many(self, messages: Sequence[Message]) -> list[Message]:
        """Invia più email con **una connessione sola** (con SMTP: un solo handshake TLS).

        Restituisce quelle partite. Se una non riesce, le precedenti sono già partite: il
        :class:`MailError` dice quante.
        """
        return self._send_all(list(messages))

    async def send_async(self, message: Message) -> Message | None:
        """Come :meth:`send`, da codice ``async``: l'invio gira in un thread, senza fermare il loop.

        I listener ``async`` di :class:`MailSending` e :class:`MailSent` vengono attesi.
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

    # -- in coda ----------------------------------------------------------------------------

    def queue(self, message: Message, *, delay: float | timedelta = 0, queue: str | None = None) -> Message:
        """Mette ``message`` in coda: la invia ``remige queue:work``, con fino a 3 tentativi.

        La richiesta web non aspetta il server di posta, e un server giù non fa perdere l'email:
        il worker riprova dopo 1, 5 e 15 minuti. Un errore definitivo (indirizzo inesistente,
        mittente rifiutato) non viene riprovato. Dentro una transazione, parte dopo il commit.

        Restituisce l'email con il suo ``message_id``, già deciso: resta uguale nei tentativi.

        Args:
            delay: aspetta prima di inviarla (secondi o ``timedelta``).
            queue: la coda, se diversa da ``MAIL_QUEUE``.
        """
        prepared = self.prepare(message, override=False)
        self._queue().push(self._job(prepared), delay=delay, queue=queue or self.queue_name)
        return prepared

    async def queue_async(
        self, message: Message, *, delay: float | timedelta = 0, queue: str | None = None
    ) -> Message:
        """Come :meth:`queue`, da codice ``async``."""
        prepared = self.prepare(message, override=False)
        await self._queue().push_async(self._job(prepared), delay=delay, queue=queue or self.queue_name)
        return prepared

    # -- preparare --------------------------------------------------------------------------

    def close(self) -> None:
        """Chiude il trasporto (es. la connessione SMTP tenuta aperta da ``MAIL_KEEPALIVE``).

        Lo chiama ``app.shutdown()``, come per gli altri singleton.
        """
        self.transport.close()

    def prepare(self, message: Message, *, override: bool = True) -> Message:
        """L'email completa: mittente e ``reply_to`` predefiniti, ``message_id``, e
        ``MAIL_TO_OVERRIDE`` se c'è. È quella che vedono i listener e i test."""
        if not isinstance(message, Message):
            raise TypeError(f"Il Mailer invia un Message, non {type(message).__name__}.")
        sender = message.sender or self.sender
        changes: dict[str, Any] = {"sender": sender}
        if not message.reply_to and self.reply_to:
            changes["reply_to"] = self.reply_to
        if message.message_id is None:
            changes["message_id"] = new_message_id(sender.domain if isinstance(sender, Address) else None)
        if override and self.to_override:
            headers = dict(message.headers)
            headers["X-Remige-Original-To"] = _join(message.to) or "(nessuno)"
            if message.cc:
                headers["X-Remige-Original-Cc"] = _join(message.cc)
            changes.update(to=self.to_override, cc=(), bcc=(), headers=headers)
        return replace(message, **changes)

    # -- interni ----------------------------------------------------------------------------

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
                    f"{exc} (inviate {len(sent)} di {len(ready)} prima dell'errore)",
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
            # ERROR: per loro l'email non parte, e nessuna eccezione lo dice (gli altri l'hanno avuta).
            # Quanti, non chi: gli indirizzi sono dati personali; li ha l'evento MailSent
            logger.error(
                'Email "%s": %s dal server (gli indirizzi sono in MailSent.refused)',
                message.subject,
                "1 destinatario rifiutato" if len(refused) == 1 else f"{len(refused)} destinatari rifiutati",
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
                inactive(self.app, "storage", "Attachment.from_storage() legge l'allegato dallo Storage")
            )
        return self.app.resolve(Storage).get

    def _events(self) -> Any:
        """Il servizio degli eventi, se ``EventsProvider`` è attivo (altrimenti ``None``)."""
        if self.app is None or "remige.modules.events.events" not in sys.modules:
            return None  # se il modulo non è mai stato importato, EventsProvider non c'è
        from ..events.events import Events

        return self.app.resolve(Events) if self.app.container.is_registered(Events) else None

    def _queue(self) -> Any:
        if self.app is None:
            raise ConfigError(
                "mailer.queue() vuole il Mailer dell'applicazione (MailProvider), con QueueProvider attivo."
            )
        from ..queue.queues import Queue

        if not self.app.container.is_registered(Queue):
            from .._activation import inactive

            raise ConfigError(inactive(self.app, "queue", "mailer.queue() mette l'email in coda"))
        return self.app.resolve(Queue)

    @staticmethod
    def _job(message: Message) -> Any:
        from .job import SendMail

        return SendMail(message)


def _join(addresses: object) -> str:
    return ", ".join(str(address) for address in addresses)  # type: ignore[attr-defined]


def _cancelled(message: Message) -> None:
    logger.info(
        'Email "%s": fermata da un listener di MailSending, non inviata',
        message.subject,
        extra={"event.name": "remige.mail.cancelled", "remige.mail.subject": message.subject},
    )
