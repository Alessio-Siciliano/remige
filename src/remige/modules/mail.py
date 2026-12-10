"""Mail: invio di email con un'interfaccia unica e implementazioni intercambiabili.

Attivalo con :class:`MailProvider` e chiedi un :class:`Mailer` nel costruttore::

    class Benvenuto:
        def __init__(self, mailer: Mailer) -> None:
            self.mailer = mailer

        def invia(self, email: str) -> None:
            self.mailer.send(Message(to=email, subject="Benvenuto!", text="Ciao!"))

Il servizio non sa quale implementazione riceve: la sceglie ``MAIL_DRIVER``.

    =============  =========================================================
    ``MAIL_DRIVER``  Implementazione
    =============  =========================================================
    ``log``          :class:`LogMailer`: scrive l'email nel log (default, per lo sviluppo)
    ``smtp``         :class:`SmtpMailer`: invia davvero, via SMTP
    =============  =========================================================

Impostazioni SMTP: ``MAIL_HOST``, ``MAIL_PORT`` (587), ``MAIL_USERNAME``,
``MAIL_PASSWORD``, ``MAIL_STARTTLS`` (true), ``MAIL_SSL`` (false), ``MAIL_FROM``.

Nei test usa :class:`FakeMailer`: ``app.instance(Mailer, FakeMailer())``.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import TYPE_CHECKING

from ..config import Config
from ..exceptions import ConfigError
from ..provider import ServiceProvider

if TYPE_CHECKING:
    import smtplib

logger = logging.getLogger("remige.mail")


@dataclass(frozen=True)
class Attachment:
    """Un allegato: nome del file, contenuto e tipo MIME."""

    filename: str
    content: bytes
    mimetype: str = "application/octet-stream"


@dataclass(frozen=True)
class Message:
    """Un'email da inviare."""

    to: str | Sequence[str]
    subject: str
    text: str
    html: str | None = None
    sender: str | None = None
    cc: Sequence[str] = ()
    bcc: Sequence[str] = ()
    reply_to: str | None = None
    attachments: Sequence[Attachment] = field(default_factory=tuple[Attachment, ...])

    @property
    def recipients(self) -> list[str]:
        """Tutti i destinatari: ``to``, ``cc`` e ``bcc``."""
        to = [self.to] if isinstance(self.to, str) else list(self.to)
        return [*to, *self.cc, *self.bcc]

    def to_email(self, default_sender: str | None = None) -> EmailMessage:
        """Converte il messaggio in un :class:`email.message.EmailMessage` della libreria standard."""
        email = EmailMessage()
        email["Subject"] = self.subject
        email["To"] = self.to if isinstance(self.to, str) else ", ".join(self.to)
        sender = self.sender or default_sender
        if sender:
            email["From"] = sender
        if self.cc:
            email["Cc"] = ", ".join(self.cc)
        if self.reply_to:
            email["Reply-To"] = self.reply_to
        email.set_content(self.text)
        if self.html is not None:
            email.add_alternative(self.html, subtype="html")
        for attachment in self.attachments:
            maintype, _, subtype = attachment.mimetype.partition("/")
            email.add_attachment(
                attachment.content,
                maintype=maintype,
                subtype=subtype or "octet-stream",
                filename=attachment.filename,
            )
        return email


class Mailer(ABC):
    """Interfaccia per inviare email. I servizi dipendono da questa, non dalle implementazioni."""

    @abstractmethod
    def send(self, message: Message) -> None:
        """Invia il messaggio."""


class SmtpMailer(Mailer):
    """Invia le email tramite un server SMTP (libreria standard ``smtplib``)."""

    def __init__(
        self,
        host: str,
        port: int = 587,
        username: str | None = None,
        password: str | None = None,
        starttls: bool = True,
        use_ssl: bool = False,
        sender: str | None = None,
        timeout: float = 10.0,
        insecure_login: bool = False,
    ) -> None:
        """
        Args:
            insecure_login: permette il login senza cifratura (né STARTTLS né SSL). Di default
                è rifiutato, perché la password viaggerebbe in chiaro sulla rete.

        Raises:
            ConfigError: se c'è un utente ma la connessione non è cifrata e ``insecure_login``
                non è attivo.
        """
        if username and not starttls and not use_ssl and not insecure_login:
            raise ConfigError(
                "Login SMTP senza cifratura: la password viaggerebbe in chiaro. Attiva MAIL_STARTTLS "
                "o MAIL_SSL; se il server è locale e lo sai, imposta MAIL_INSECURE_LOGIN=true."
            )
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.starttls = starttls
        self.use_ssl = use_ssl
        self.sender = sender
        self.timeout = timeout

    def send(self, message: Message) -> None:
        import smtplib  # solo all'invio: smtplib e ssl pesano ~15 ms all'avvio
        import ssl

        email = message.to_email(self.sender)
        context = ssl.create_default_context()
        smtp: smtplib.SMTP
        if self.use_ssl:
            smtp = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout, context=context)
        else:
            smtp = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
        with smtp as connection:
            if self.starttls and not self.use_ssl:
                connection.starttls(context=context)
            if self.username:
                connection.login(self.username, self.password or "")
            connection.send_message(email, to_addrs=message.recipients)


class LogMailer(Mailer):
    """Non invia nulla: scrive l'email nel log. Utile in sviluppo.

    Args:
        log: il logger su cui scrivere (default: ``remige.mail``). Con ``LogProvider``
            attivo, il provider passa il logger dell'applicazione.
    """

    def __init__(self, log: logging.Logger | None = None) -> None:
        self.log = log or logger

    def send(self, message: Message) -> None:
        self.log.info(
            "Email (non inviata, MAIL_DRIVER=log) a %s — oggetto: %s\n%s",
            ", ".join(message.recipients),
            message.subject,
            message.text,
        )


class FakeMailer(Mailer):
    """Per i test: conserva le email in :attr:`sent` invece di inviarle."""

    def __init__(self) -> None:
        self.sent: list[Message] = []

    def send(self, message: Message) -> None:
        self.sent.append(message)

    def sent_to(self, address: str) -> list[Message]:
        """Le email inviate a ``address`` (come ``to``, ``cc`` o ``bcc``)."""
        return [message for message in self.sent if address in message.recipients]


class MailProvider(ServiceProvider):
    """Registra il :class:`Mailer` scelto da ``MAIL_DRIVER`` (singleton)."""

    def register(self) -> None:
        self.app.singleton(Mailer, mailer_from_config)

    def boot(self) -> None:
        # Crea subito il servizio: un'impostazione sbagliata ferma l'avvio, non la prima richiesta.
        self.app.resolve(Mailer)


def mailer_from_config(config: Config, log: logging.Logger | None = None) -> Mailer:
    """Crea il :class:`Mailer` indicato dalle impostazioni ``MAIL_*``.

    ``log`` è il logger dell'applicazione, se ``LogProvider`` è attivo: lo usa ``LogMailer``.
    """
    driver = config.get_str("MAIL_DRIVER", "log").lower()
    if driver == "log":
        return LogMailer(log)
    if driver == "smtp":
        return SmtpMailer(
            host=config.require("MAIL_HOST"),
            port=config.get_int("MAIL_PORT", 587),
            username=config.get("MAIL_USERNAME"),
            password=config.get("MAIL_PASSWORD"),
            starttls=config.get_bool("MAIL_STARTTLS", True),
            use_ssl=config.get_bool("MAIL_SSL", False),
            sender=config.get("MAIL_FROM"),
            insecure_login=config.get_bool("MAIL_INSECURE_LOGIN", False),
        )
    raise ConfigError(f"MAIL_DRIVER '{driver}' non valido. Ammessi: log, smtp.")
