"""I trasporti: **come** parte un'email. Il :class:`Mailer` decide cosa inviare, il trasporto lo consegna.

- :class:`Transport`: l'interfaccia, da implementare per un servizio tuo (es. l'API HTTP di un provider);
- :class:`LogTransport`: scrive l'email nel log (``MAIL_DRIVER=log``, il default);
- :class:`FileTransport`: salva ogni email in un file ``.eml`` (``MAIL_DRIVER=file``);
- :class:`FailoverTransport`: prova più trasporti in ordine (``MAIL_DRIVER=failover``);
- ``SmtpTransport``, in ``smtp.py``: invia davvero, via SMTP (``MAIL_DRIVER=smtp``).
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

#: la funzione che consegna un'email; restituisce gli indirizzi rifiutati (o ``None``: nessuno).
type Deliver = Callable[[Message], Sequence[str] | None]


class Transport(ABC):
    """Consegna le email. Riceve un :class:`Message` **pronto**: mittente impostato, testo ricavato
    dall'HTML, ``message_id`` assegnato, allegati già letti (``attachment.content``).

    Per un servizio tuo basta :meth:`send`::

        class PostmarkTransport(Transport):
            def send(self, message: Message) -> None:
                ...  # una richiesta HTTPS all'API, con i campi del messaggio

    Errori: solleva :class:`MailError` con ``temporary=True`` se riprovare più tardi può
    funzionare (server giù, troppe richieste), ``False`` altrimenti (indirizzo rifiutato,
    credenziali sbagliate). Con ``mailer.queue()`` decide se il job viene riprovato.
    """

    @abstractmethod
    def send(self, message: Message) -> Sequence[str] | None:
        """Consegna ``message``. Restituisce i destinatari rifiutati, se il servizio lo dice."""

    @contextmanager
    def session(self) -> Iterator[Deliver]:
        """Una sessione per più email di seguito (``send_many``): SMTP usa una sola connessione."""
        yield self.send

    def describe(self) -> str:
        """Il trasporto in una riga, per ``remige mail:test`` e i messaggi di errore."""
        return type(self).__name__

    def close(self) -> None:
        """Libera le risorse (es. una connessione tenuta aperta). Lo chiama ``app.shutdown()``."""
        return None  # di default non c'è niente da chiudere


class LogTransport(Transport):
    """Non invia niente: scrive l'email nel log, con destinatari, allegati e testo. Per lo sviluppo.

    Args:
        log: il logger (default ``remige.mail``). Con ``MAIL_DRIVER=log`` il provider passa
            quello dell'applicazione.
    """

    def __init__(self, log: logging.Logger | None = None) -> None:
        self.log = log or logger

    def send(self, message: Message) -> None:
        self.log.info(
            "%s",
            describe_message(message, "Email (non inviata, MAIL_DRIVER=log)"),
            extra={"event.name": "remige.mail.logged", "remige.mail.subject": message.subject},
        )

    def describe(self) -> str:
        return "log (le email finiscono nel log, non partono)"


class FileTransport(Transport):
    """Non invia niente: salva ogni email in un file ``.eml`` nella cartella ``directory``.

    Un file ``.eml`` si apre con un doppio clic in Thunderbird, Outlook o Apple Mail: vedi l'email
    vera, con l'HTML, le immagini e gli allegati. Il file contiene anche ``Bcc``, che nell'email
    inviata non c'è, così controlli anche i destinatari nascosti.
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
            'Email "%s": salvata in %s (MAIL_DRIVER=file, non inviata)',
            message.subject,
            file,
            extra={
                "event.name": "remige.mail.saved",
                "remige.mail.subject": message.subject,
                "remige.mail.file": str(file),
            },
        )

    def describe(self) -> str:
        return f"file (in {self.directory}, non partono)"


class FailoverTransport(Transport):
    """Prova i trasporti in ordine: se il primo non riesce, il secondo, e così via.

    Un errore nel messaggio (:class:`InvalidMessage`) non passa al successivo: sarebbe uguale.
    Se nessuno riesce, :class:`MailError` con gli errori di tutti.
    """

    def __init__(self, transports: Sequence[Transport]) -> None:
        if len(transports) < 2:
            raise ValueError("FailoverTransport vuole almeno due trasporti.")
        self.transports = tuple(transports)

    def send(self, message: Message) -> Sequence[str] | None:
        with self.session() as deliver:
            return deliver(message)

    @contextmanager
    def session(self) -> Iterator[Deliver]:
        """Una sessione per trasporto, aperta solo se serve: ``send_many`` usa una connessione per server."""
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
                    except Exception as exc:  # noqa: BLE001 - un trasporto tuo può sollevare di tutto
                        open_sessions.pop(index, None)  # la prossima email riapre una sessione nuova
                        # WARNING: se il successivo riesce l'email parte; se non riesce nessuno,
                        # MailError lo dice a chi ha chiamato, che lo scrive nel log come ERROR
                        last = index == len(self.transports) - 1
                        logger.warning(
                            'Email "%s": invio con %s non riuscito%s: %s',
                            message.subject,
                            transport.describe(),
                            "" if last else ", provo il successivo",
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
                # i rifiutati dell'ultimo trasporto provato: è la sua risposta che ha deciso
                refused = getattr(errors[-1][1], "refused", ())
                raise MailError(
                    f"Nessun trasporto ha inviato l'email. {summary}", temporary=temporary, refused=refused
                )

            yield deliver

    def describe(self) -> str:
        return "failover: " + " → ".join(transport.describe() for transport in self.transports)

    def close(self) -> None:
        for transport in self.transports:
            transport.close()


def describe_message(message: Message, title: str) -> str:
    """L'email in poche righe leggibili: chi, cosa, quali allegati, e il testo."""
    lines = [title]

    def row(label: str, value: str) -> None:
        lines.append(f"  {label:<11} {value}")

    row("Da:", str(message.sender) if message.sender else "(nessun mittente: imposta MAIL_FROM)")
    for label, addresses in (("A:", message.to), ("Cc:", message.cc), ("Ccn:", message.bcc)):
        if addresses:
            row(label, ", ".join(str(address) for address in addresses))  # type: ignore[union-attr]
    if message.reply_to:
        row("Rispondi a:", ", ".join(str(address) for address in message.reply_to))  # type: ignore[union-attr]
    row("Oggetto:", message.subject)
    for attachment in message.attachments:
        size = f", {format_size(attachment.size)}" if attachment.size is not None else ""
        kind = "inline, " if attachment.is_inline else ""
        row("Allegato:", f"{attachment.filename} ({kind}{attachment.mimetype}{size})")
    if message.html is not None:
        row("HTML:", f"sì, {len(message.html)} caratteri")
    if message.tags:
        row("Tag:", ", ".join(message.tags))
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
    """Il testo dell'errore senza il nome del trasporto, se comincia già con quello.

    Gli errori di :class:`SmtpTransport` cominciano con ``smtp (host:porta): ``: il failover mette
    il nome davanti a ogni errore, e senza questo comparirebbe due volte.
    """
    return str(error).removeprefix(f"{transport.describe()}: ")
