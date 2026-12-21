"""The job of queued emails: :class:`SendMail`, created by ``mailer.queue()``."""

from __future__ import annotations

from dataclasses import dataclass

from ..queue.job import Job
from .errors import InvalidMessage, MailError
from .mailer import Mailer
from .message import Message


@dataclass
class SendMail(Job):
    """Sends an email from the worker. Up to 3 tries, after 1, 5 and 15 minutes.

    A permanent error (a ``5xx`` from the server, an attachment that is gone) is not
    retried: the email goes straight to the failed jobs (``remige queue:failed``).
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

    def _description(self) -> str:
        return f'SendMail "{self.message.subject}"'
