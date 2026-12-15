"""L'invio via SMTP: :class:`SmtpTransport`, con la libreria standard (``smtplib``)."""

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
from .transport import Deliver, Transport

logger = logging.getLogger("remige.mail")

if TYPE_CHECKING:
    import smtplib


class SmtpTransport(Transport):
    """Invia le email a un server SMTP: quello del tuo provider (Amazon SES, Postmark, Mailgun,
    Brevo, Gmail, Aruba...) o il tuo.

    La connessione è sempre cifrata: STARTTLS sulla porta 587 (default) o TLS diretto sulla 465
    (``use_ssl=True``). Il login senza cifratura è rifiutato, perché la password viaggerebbe in
    chiaro; per un server locale che lo sai sicuro c'è ``insecure_login=True``.

    Gli errori del server diventano :class:`MailError`, con un messaggio chiaro e ``temporary``
    giusto: ``4xx`` e problemi di rete si possono riprovare, ``5xx`` no.

    Di default ogni invio apre e chiude la sua connessione (``send_many`` ne usa una per tutte).
    Con ``keepalive`` la connessione resta aperta per quei secondi dopo l'ultimo invio, e
    l'email successiva la riusa: utile nel worker della coda, che invia un'email per job.

    Args:
        name: il nome nei messaggi (``smtp``, o quello in ``MAIL_FAILOVER``).
        keepalive: i secondi per cui tenere aperta la connessione dopo un invio (``0``: no).
            Prima di riusarla Remige manda ``NOOP``: se il server l'ha chiusa, ne apre un'altra
            senza aver inviato niente, quindi nessuna email parte due volte.
        max_per_connection: dopo quante email riaprire la connessione (alcuni server le limitano).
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
                "Login SMTP senza cifratura: la password viaggerebbe in chiaro. Attiva MAIL_STARTTLS "
                "o MAIL_SSL; se il server è locale e lo sai, imposta MAIL_INSECURE_LOGIN=true."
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
            raise ConfigError(f"MAIL_KEEPALIVE non può essere negativo ({keepalive:g}): 0 la spegne.")
        if max_per_connection < 1:
            raise ConfigError("max_per_connection deve essere almeno 1.")
        self.keepalive = keepalive
        self.max_per_connection = max_per_connection
        # smtplib non regge due thread sulla stessa connessione; rientrante: un listener di MailSent
        # può inviare un'altra email mentre la sessione è aperta
        self._lock = threading.RLock()
        self._kept: smtplib.SMTP | None = None
        self._kept_pid = 0
        self._kept_sent = 0
        self._last_used = 0.0
        self._timer: threading.Timer | None = None

    @property
    def server(self) -> str:
        """``host:porta``."""
        return f"{self.host}:{self.port}"

    def describe(self) -> str:
        return f"{self.name} ({self.server})"

    def send(self, message: Message) -> Sequence[str]:
        with self.session() as deliver:
            return deliver(message) or ()

    @contextmanager
    def session(self) -> Iterator[Deliver]:
        """Una connessione sola per più email: ``send_many`` non rifà l'handshake TLS ogni volta."""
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
                connection.quit()  # un QUIT andato male non cambia niente: le email sono già partite
            except Exception:  # noqa: BLE001
                connection.close()

    def close(self) -> None:
        """Chiude la connessione tenuta aperta da ``keepalive``, se c'è (allo spegnimento dell'app)."""
        with self._lock:
            self._drop()

    def _deliver_kept(self, message: Message) -> tuple[str, ...]:
        """Invia sulla connessione tenuta aperta (con il lucchetto preso), aprendola se serve."""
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
            self._drop()  # dopo un errore lo stato della conversazione non è sicuro: si riparte
            raise
        self._kept_sent += 1
        self._last_used = time.monotonic()
        return refused

    def _reusable(self) -> smtplib.SMTP | None:
        """La connessione aperta, se si può ancora usare; altrimenti la chiude e dà ``None``."""
        connection = self._kept
        if connection is None:
            return None
        fresh = (
            self._kept_pid == os.getpid()  # un processo figlio non usa la connessione del padre
            and self._kept_sent < self.max_per_connection
            and time.monotonic() - self._last_used < self.keepalive
        )
        if fresh:
            try:
                code, _ = connection.noop()  # ci sei ancora? Se no, non è partito niente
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
        except Exception:  # noqa: BLE001 - già chiusa dal server: va bene così
            connection.close()

    def _schedule_close(self) -> None:
        """Chiude la connessione quando resta ferma per ``keepalive`` secondi."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._kept is None:
            return
        self._timer = threading.Timer(self.keepalive, self._close_if_idle)
        self._timer.daemon = True  # non tiene in vita il processo
        self._timer.start()

    def _close_if_idle(self) -> None:
        with self._lock:
            if self._kept is not None and time.monotonic() - self._last_used >= self.keepalive:
                self._drop()

    def ping(self) -> tuple[int, str]:
        """Si collega e manda ``NOOP``, senza login e senza inviare niente: il controllo di salute."""
        connection = self._open()
        with connection:
            code, reply = connection.noop()
        return code, reply.decode(errors="replace")

    def _open(self) -> smtplib.SMTP:
        import smtplib  # solo quando serve: smtplib e ssl pesano ~15 ms all'avvio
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
                "Manca il mittente: imposta MAIL_FROM nel .env (es. MAIL_FROM=Negozio <noreply@negozio.it>) "
                "o passa sender=... al Message."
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
        # il numero, non gli indirizzi: sono dati personali, e i log si conservano a lungo
        elapsed = round((time.monotonic() - start) * 1000)
        logger.info(
            'Email "%s": inviata con %s in %s ms, %s %s',
            message.subject,
            self.describe(),
            elapsed,
            accepted,
            "destinatario" if accepted == 1 else "destinatari",
            extra={
                "event.name": "remige.mail.sent",
                "remige.mail.subject": message.subject,
                "remige.mail.transport": self.describe(),
                "remige.mail.duration_ms": elapsed,
                "remige.mail.recipients": accepted,
            },
        )
        return tuple(refused)


def smtp_error(exc: BaseException, transport: SmtpTransport, recipients: Sequence[str] = ()) -> BaseException:
    """L'errore di ``smtplib`` (o della rete) come :class:`MailError`, con un messaggio chiaro.

    Gli errori che non vengono da SMTP o dalla rete restano come sono. Gli indirizzi in
    ``recipients`` (i destinatari dell'email) diventano ``<destinatario>`` nella risposta del
    server: il messaggio finisce nel log, e gli indirizzi sono dati personali.
    """
    import smtplib
    import socket
    import ssl

    hide = _hider(recipients)
    where = transport.describe()
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return MailError(
            f"{where}: utente e password rifiutati ({_reply(exc, hide)}). "
            "Controlla MAIL_USERNAME e MAIL_PASSWORD.",
            temporary=_temporary(exc.smtp_code),
        )
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return MailError(
            f"{where}: mittente {exc.sender} rifiutato ({_reply(exc, hide)}). "
            "Il server accetta solo i mittenti che ti permette di usare (spesso un dominio verificato): "
            "controlla MAIL_FROM.",
            temporary=_temporary(exc.smtp_code),
        )
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        refused = tuple(exc.recipients)
        hide = _hider([*recipients, *refused])
        # una volta per risposta: con 100 destinatari "utente sconosciuto" si legge una volta sola
        replies = dict.fromkeys(
            hide(f"{code} {text.decode(errors='replace')}".strip()) for code, text in exc.recipients.values()
        )
        temporary = bool(refused) and all(_temporary(code) for code, _ in exc.recipients.values())
        count = len(refused)
        what = (
            "il destinatario è stato rifiutato" if count == 1 else f"tutti e {count} i destinatari rifiutati"
        )
        return MailError(
            f"{where}: {what} ({'; '.join(replies)}). Gli indirizzi sono in MailError.refused.",
            temporary=temporary,
            refused=refused,
        )
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return MailError(
            f"{where}: il server non supporta quello che chiedi ({hide(str(exc))}). Porta 587: "
            "MAIL_STARTTLS=true e MAIL_SSL=false; porta 465: MAIL_SSL=true. Senza utente e password, "
            "lascia vuoto MAIL_USERNAME.",
            temporary=False,
        )
    if isinstance(exc, smtplib.SMTPResponseException):
        return MailError(
            f"{where}: il server ha risposto {_reply(exc, hide)}.", temporary=_temporary(exc.smtp_code)
        )
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return MailError(f"{where}: la connessione si è chiusa ({hide(str(exc))}).", temporary=True)
    if isinstance(exc, smtplib.SMTPException):
        return MailError(f"{where}: {hide(str(exc))}.", temporary=True)
    if isinstance(exc, ssl.SSLCertVerificationError):
        reason = getattr(exc, "verify_message", None) or exc
        return MailError(
            f"{where}: il certificato TLS del server non è valido ({reason}). "
            "Controlla MAIL_HOST: dev'essere il nome scritto nel certificato.",
            temporary=False,
        )
    if isinstance(exc, ssl.SSLError):
        return MailError(
            f"{where}: errore TLS ({exc}). Porta 465: MAIL_SSL=true; "
            "porta 587: MAIL_STARTTLS=true e MAIL_SSL=false.",
            temporary=False,
        )
    if isinstance(exc, socket.gaierror):
        return MailError(
            f"{where}: il server {transport.host} non si trova ({exc}). Controlla MAIL_HOST.", temporary=True
        )
    if isinstance(exc, TimeoutError):
        return MailError(f"{where}: nessuna risposta entro {transport.timeout:g} s.", temporary=True)
    if isinstance(exc, ConnectionRefusedError):
        return MailError(
            f"{where}: connessione rifiutata. La porta è giusta (di solito 587, o 465 con MAIL_SSL=true)?",
            temporary=True,
        )
    if isinstance(exc, OSError):
        return MailError(f"{where}: impossibile collegarsi ({exc}).", temporary=True)
    return exc


def _raise(exc: Exception, transport: SmtpTransport, recipients: Sequence[str] = ()) -> NoReturn:
    error = smtp_error(exc, transport, recipients)
    if error is exc:
        raise exc
    raise error from exc


def _hider(recipients: Sequence[str]) -> Callable[[str], str]:
    """Una funzione che sostituisce gli indirizzi dei destinatari con ``<destinatario>``.

    Maiuscole e minuscole non contano: il server può riscriverli. I più lunghi prima, così
    ``ada@example.com`` non lascia un pezzo di ``ada@example.com.it``.
    """
    addresses = sorted({address for address in recipients if address}, key=len, reverse=True)
    if not addresses:
        return lambda text: text
    any_of = "|".join(re.escape(address) for address in addresses)
    # <ada@example.com>, come lo scrivono molti server, diventa <destinatario> e non <<destinatario>>
    pattern = re.compile(f"<(?:{any_of})>|(?:{any_of})", re.IGNORECASE)
    return lambda text: pattern.sub("<destinatario>", text)


def _temporary(code: int) -> bool:
    return 400 <= code < 500


def _reply(exc: smtplib.SMTPResponseException, hide: Callable[[str], str]) -> str:
    text = (
        exc.smtp_error.decode(errors="replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
    )
    return hide(f"{exc.smtp_code} {text}".strip())
