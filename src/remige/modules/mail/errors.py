"""Mail errors: :class:`InvalidMessage` (a badly written email) and :class:`MailError` (sending)."""

from __future__ import annotations

from collections.abc import Sequence

from ...exceptions import RemigeError


class InvalidMessage(RemigeError, ValueError):
    """A badly written email: an invalid address, a subject on two lines, an attachment without content...

    It is raised **right away**, when you create the :class:`Message`, not when sending: it is a bug in
    the code or the data, and retrying does not help.
    """


class MailError(RemigeError):
    """Sending failed: the server does not answer, or it refuses the credentials or the recipients.

    ``temporary`` says whether retrying later makes sense:

    - ``True``: the server does not answer, is overloaded, or replied with a ``4xx`` code
      ("try again later"). An email queued with ``mailer.queue()`` is retried;
    - ``False``: a ``5xx`` code (address does not exist, sender not allowed, wrong credentials).
      Retrying would give the same error: the queued email goes straight to the failed jobs.

    The message never contains the recipients' addresses, because it ends up in the log: in the
    server's reply they become ``<recipient>``. If the server refuses all of them, the addresses
    are in ``refused``.
    """

    def __init__(self, message: str, *, temporary: bool, refused: Sequence[str] = ()) -> None:
        super().__init__(message)
        #: ``True`` if retrying later may work.
        self.temporary = temporary
        #: The addresses refused by the server when it refused all of them (``()`` for other errors).
        self.refused = tuple(refused)
