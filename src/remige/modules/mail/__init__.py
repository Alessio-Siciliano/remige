"""Mail: email con testo e HTML, allegati, immagini inline, in coda o subito, con trasporti intercambiabili.

Attivala con :class:`MailProvider` e chiedi un :class:`Mailer` nel costruttore::

    class Benvenuto:
        def __init__(self, mailer: Mailer) -> None:
            self.mailer = mailer

        def invia(self, utente: Utente) -> None:
            self.mailer.queue(
                Message(
                    to=f"{utente.nome} <{utente.email}>",
                    subject="Benvenuto!",
                    html=f"<p>Ciao {utente.nome}, il tuo account è pronto.</p>",
                )
            )

Il servizio non sa come parte l'email: lo decide ``MAIL_DRIVER``.

    ===============  =============================================================
    ``MAIL_DRIVER``  Trasporto
    ===============  =============================================================
    ``log``          :class:`LogTransport`: scrive l'email nel log (default, per lo sviluppo)
    ``file``         :class:`FileTransport`: salva ogni email in un ``.eml`` (``MAIL_PATH``)
    ``smtp``         :class:`SmtpTransport`: invia davvero, via SMTP
    ``failover``     :class:`FailoverTransport`: i trasporti di ``MAIL_FAILOVER``, in ordine
    ===============  =============================================================

Impostazioni: ``MAIL_FROM``, ``MAIL_REPLY_TO``, ``MAIL_TO_OVERRIDE``, ``MAIL_QUEUE``; per SMTP
``MAIL_HOST``, ``MAIL_PORT`` (587), ``MAIL_USERNAME``, ``MAIL_PASSWORD``, ``MAIL_STARTTLS`` (true),
``MAIL_SSL`` (false), ``MAIL_TIMEOUT`` (10), ``MAIL_KEEPALIVE`` (0), ``MAIL_INSECURE_LOGIN`` (false).

Nei test usa :class:`FakeMailer`: ``app.instance(Mailer, FakeMailer())``.

Il pacchetto:

- ``address.py``: :class:`Address`;
- ``message.py``: :class:`Message`, :class:`Attachment`, la conversione in MIME e i tipi dei file;
- ``html.py``: :func:`html_to_text`, il testo di un'email HTML;
- ``mailer.py``: :class:`Mailer` e gli eventi :class:`MailSending`, :class:`MailSent`;
- ``transport.py`` e ``smtp.py``: i trasporti;
- ``job.py``: :class:`SendMail`, il job di ``mailer.queue()``;
- ``fake.py``: :class:`FakeMailer`;
- ``commands.py``: ``remige mail:test``.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable

from ...application import Application
from ...config import Config
from ...exceptions import ConfigError
from ...provider import ServiceProvider
from .address import Address, parse_addresses
from .commands import MAIL_COMMANDS, MailTestCommand
from .errors import InvalidMessage, MailError
from .fake import FakeMailer, QueuedMail
from .html import html_to_text
from .mailer import Mailer, MailSending, MailSent
from .message import MIME_TYPES, Attachment, Message, guess_mimetype
from .smtp import SmtpTransport
from .transport import FailoverTransport, FileTransport, LogTransport, Transport

_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class MailProvider(ServiceProvider):
    """Registra il :class:`Mailer` (singleton) con il trasporto di ``MAIL_DRIVER``, e ``remige mail:test``."""

    def register(self) -> None:
        self.app.singleton(Mailer, mailer_from_config)

    def boot(self) -> None:
        # Crea subito il servizio: un'impostazione sbagliata ferma l'avvio, non la prima email.
        self.app.resolve(Mailer)
        self.app.console.add(*MAIL_COMMANDS)


def mailer_from_config(config: Config, app: Application) -> Mailer:
    """Crea il :class:`Mailer` dalle impostazioni ``MAIL_*``.

    Raises:
        ConfigError: per un ``MAIL_DRIVER`` sconosciuto, un ``MAIL_HOST`` mancante con ``smtp``,
            un indirizzo non valido in ``MAIL_FROM``, ``MAIL_REPLY_TO`` o ``MAIL_TO_OVERRIDE``.
    """
    transport = transport_from_config(config, app, config.get_str("MAIL_DRIVER", "log").lower())
    return Mailer(
        transport,
        sender=_setting(config, "MAIL_FROM", Address.parse),
        reply_to=_setting(config, "MAIL_REPLY_TO", lambda value: parse_addresses(value, "MAIL_REPLY_TO")),
        to_override=_setting(
            config, "MAIL_TO_OVERRIDE", lambda value: parse_addresses(value, "MAIL_TO_OVERRIDE")
        ),
        queue=config.get("MAIL_QUEUE") or None,
        app=app,
    )


def transport_from_config(config: Config, app: Application | None, driver: str) -> Transport:
    """Il trasporto ``driver`` (``log``, ``file``, ``smtp``, ``failover``) dalle impostazioni."""
    if driver == "failover":
        names = [
            name.strip().lower() for name in config.get_str("MAIL_FAILOVER", "").split(",") if name.strip()
        ]
        if len(names) < 2:
            raise ConfigError(
                "MAIL_DRIVER=failover vuole MAIL_FAILOVER con almeno due trasporti, nell'ordine in cui "
                "provarli: es. MAIL_FAILOVER=smtp,riserva (riserva: un secondo server SMTP, con "
                "MAIL_RISERVA_HOST, MAIL_RISERVA_PORT...)."
            )
        return FailoverTransport([_one(config, app, name) for name in names])
    return _one(config, app, driver, top=True)


def _one(config: Config, app: Application | None, name: str, top: bool = False) -> Transport:
    if name == "log":
        log = (
            app.resolve(logging.Logger)
            if app is not None and app.container.is_registered(logging.Logger)
            else None
        )
        return LogTransport(log)
    if name == "file":
        return FileTransport(config.get_path("MAIL_PATH", "storage/mail"))
    if name == "smtp":
        return smtp_from_config(config)
    if top:
        raise ConfigError(f"MAIL_DRIVER '{name}' non valido. Ammessi: log, smtp, file, failover.")
    if name == "failover" or not _NAME.match(name):
        raise ConfigError(
            f"MAIL_FAILOVER: '{name}' non va bene. Usa log, file, smtp, o il nome di un altro server SMTP "
            "(lettere minuscole, numeri e _), es. riserva con MAIL_RISERVA_HOST."
        )
    return smtp_from_config(config, f"MAIL_{name.upper()}_", name)


def smtp_from_config(config: Config, prefix: str = "MAIL_", name: str = "smtp") -> SmtpTransport:
    """Un :class:`SmtpTransport` dalle impostazioni ``MAIL_HOST``, ``MAIL_PORT``... (o un altro prefisso)."""
    return SmtpTransport(
        host=config.require(f"{prefix}HOST"),
        port=config.get_int(f"{prefix}PORT", 587),
        username=config.get(f"{prefix}USERNAME") or None,
        password=config.get(f"{prefix}PASSWORD") or None,
        starttls=config.get_bool(f"{prefix}STARTTLS", True),
        use_ssl=config.get_bool(f"{prefix}SSL", False),
        timeout=config.get_float(f"{prefix}TIMEOUT", 10.0) or 10.0,
        insecure_login=config.get_bool(f"{prefix}INSECURE_LOGIN", False),
        name=name,
        keepalive=config.get_float(f"{prefix}KEEPALIVE", 0.0) or 0.0,
    )


def smtp_transports(transport: Transport) -> list[SmtpTransport]:
    """I server SMTP di un trasporto: lui stesso, o quelli di un failover (per il controllo di salute)."""
    if isinstance(transport, SmtpTransport):
        return [transport]
    if isinstance(transport, FailoverTransport):
        return [item for item in transport.transports if isinstance(item, SmtpTransport)]
    return []


def _setting[T](config: Config, key: str, parse: Callable[[str], T]) -> T | None:
    value = config.get(key)
    if not value:
        return None
    try:
        return parse(value)
    except InvalidMessage as exc:
        raise ConfigError(f"{key} non valido: {exc}") from None


__all__ = [
    "MIME_TYPES",
    "Address",
    "Attachment",
    "FailoverTransport",
    "FakeMailer",
    "FileTransport",
    "InvalidMessage",
    "LogTransport",
    "MailError",
    "MailProvider",
    "MailSending",
    "MailSent",
    "MailTestCommand",
    "Mailer",
    "Message",
    "QueuedMail",
    "SmtpTransport",
    "Transport",
    "guess_mimetype",
    "html_to_text",
    "mailer_from_config",
    "smtp_from_config",
    "smtp_transports",
    "transport_from_config",
]
