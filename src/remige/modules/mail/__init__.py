"""Mail: emails with text and HTML, attachments, inline images, queued or right away, swappable transports.

Turn it on with :class:`MailProvider` and ask for a :class:`Mailer` in the constructor::

    class Welcome:
        def __init__(self, mailer: Mailer) -> None:
            self.mailer = mailer

        def send(self, user: User) -> None:
            self.mailer.queue(
                Message(
                    to=f"{user.name} <{user.email}>",
                    subject="Welcome!",
                    html=f"<p>Hi {user.name}, your account is ready.</p>",
                )
            )

The service does not know how the email leaves: ``MAIL_DRIVER`` decides.

    ===============  =============================================================
    ``MAIL_DRIVER``  Transport
    ===============  =============================================================
    ``log``          :class:`LogTransport`: writes the email to the log (default, for development)
    ``file``         :class:`FileTransport`: saves each email to a ``.eml`` file (``MAIL_PATH``)
    ``smtp``         :class:`SmtpTransport`: really sends, via SMTP
    ``failover``     :class:`FailoverTransport`: the transports in ``MAIL_FAILOVER``, in order
    ===============  =============================================================

Settings: ``MAIL_FROM``, ``MAIL_REPLY_TO``, ``MAIL_TO_OVERRIDE``, ``MAIL_QUEUE``, ``MAIL_TEMPLATES``; for SMTP
``MAIL_HOST``, ``MAIL_PORT`` (587), ``MAIL_USERNAME``, ``MAIL_PASSWORD``, ``MAIL_STARTTLS`` (true),
``MAIL_SSL`` (false), ``MAIL_TIMEOUT`` (10), ``MAIL_KEEPALIVE`` (0), ``MAIL_INSECURE_LOGIN`` (false).

In tests use :class:`FakeMailer`: ``app.instance(Mailer, FakeMailer())``.

The package:

- ``address.py``: :class:`Address`;
- ``message.py``: :class:`Message`, :class:`Attachment`, the conversion to MIME and the file types;
- ``html.py``: :func:`html_to_text`, the text of an HTML email;
- ``templates.py``: :class:`MailTemplates`, the HTML and text of an email from template files
  (``pip install "remige[mail-templates]"``);
- ``mailer.py``: :class:`Mailer` and the :class:`MailSending`, :class:`MailSent` events;
- ``transport.py`` and ``smtp.py``: the transports;
- ``job.py``: :class:`SendMail`, the job of ``mailer.queue()``;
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
from .templates import MailTemplates
from .transport import FailoverTransport, FileTransport, LogTransport, Transport

_NAME = re.compile(r"[a-z][a-z0-9_]*")


class MailProvider(ServiceProvider):
    """Registers the :class:`Mailer` (a singleton with the ``MAIL_DRIVER`` transport) and ``mail:test``."""

    def register(self) -> None:
        self.app.singleton(Mailer, mailer_from_config)
        # created only when a service asks for it: without Jinja2 the rest of the module works
        self.app.singleton(MailTemplates, templates_from_config)

    def boot(self) -> None:
        # Create the service right away: a wrong setting stops the startup, not the first email.
        self.app.resolve(Mailer)
        self.app.console.add(*MAIL_COMMANDS)


def mailer_from_config(config: Config, app: Application) -> Mailer:
    """Creates the :class:`Mailer` from the ``MAIL_*`` settings.

    Raises:
        ConfigError: for an unknown ``MAIL_DRIVER``, a missing ``MAIL_HOST`` with ``smtp``,
            an invalid address in ``MAIL_FROM``, ``MAIL_REPLY_TO`` or ``MAIL_TO_OVERRIDE``.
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


def templates_from_config(config: Config) -> MailTemplates:
    """The :class:`MailTemplates` of ``MAIL_TEMPLATES`` (default ``resources/mail``)."""
    return MailTemplates(config.get_path("MAIL_TEMPLATES", "resources/mail"))


def transport_from_config(config: Config, app: Application | None, driver: str) -> Transport:
    """The ``driver`` transport (``log``, ``file``, ``smtp``, ``failover``) from the settings."""
    if driver == "failover":
        names = [
            name.strip().lower() for name in config.get_str("MAIL_FAILOVER", "").split(",") if name.strip()
        ]
        if len(names) < 2:
            raise ConfigError(
                "MAIL_DRIVER=failover needs MAIL_FAILOVER with at least two transports, in the order to "
                "try them: e.g. MAIL_FAILOVER=smtp,backup (backup: a second SMTP server, with "
                "MAIL_BACKUP_HOST, MAIL_BACKUP_PORT...)."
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
        raise ConfigError(f"Invalid MAIL_DRIVER '{name}'. Allowed: log, smtp, file, failover.")
    if name == "failover" or not _NAME.fullmatch(name):
        raise ConfigError(
            f"MAIL_FAILOVER: '{name}' is not valid. Use log, file, smtp, or the name of another SMTP server "
            "(lowercase letters, digits and _), e.g. backup with MAIL_BACKUP_HOST."
        )
    return smtp_from_config(config, f"MAIL_{name.upper()}_", name)


def smtp_from_config(config: Config, prefix: str = "MAIL_", name: str = "smtp") -> SmtpTransport:
    """An :class:`SmtpTransport` from the ``MAIL_HOST``, ``MAIL_PORT``... settings (or another prefix)."""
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
    """The SMTP servers of a transport: itself, or those of a failover (for the health check)."""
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
        raise ConfigError(f"Invalid {key}: {exc}") from None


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
    "MailTemplates",
    "MailTestCommand",
    "Mailer",
    "Message",
    "QueuedMail",
    "SmtpTransport",
    "Transport",
    "guess_mimetype",
    "html_to_text",
    "mailer_from_config",
    "parse_addresses",
    "smtp_from_config",
    "smtp_transports",
    "transport_from_config",
]
