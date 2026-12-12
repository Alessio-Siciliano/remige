"""Il job delle email in coda: :class:`SendMail`, creato da ``mailer.queue()``."""

from __future__ import annotations

from dataclasses import dataclass

from ..queue.job import Job
from .errors import InvalidMessage, MailError
from .mailer import Mailer
from .message import Message


@dataclass
class SendMail(Job):
    """Invia un'email dal worker. Fino a 3 tentativi, dopo 1, 5 e 15 minuti.

    Un errore definitivo (un ``5xx`` del server, un allegato che non c'è più) non viene
    riprovato: l'email passa subito tra i job falliti (``remige queue:failed``).
    """

    message: Message

    tries = 3
    backoff = (60, 300, 900)

    def handle(self, mailer: Mailer) -> None:
        mailer.send(self.message)

    def should_retry(self, error: BaseException) -> bool:
        if isinstance(error, InvalidMessage):
            return False
        return not isinstance(error, MailError) or error.temporary

    def description(self) -> str:
        return f'SendMail "{self.message.subject}"'
