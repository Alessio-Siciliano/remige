"""Gli errori della mail: :class:`InvalidMessage` (email scritta male) e :class:`MailError` (invio)."""

from __future__ import annotations

from collections.abc import Sequence

from ...exceptions import RemigeError


class InvalidMessage(RemigeError, ValueError):
    """Un'email scritta male: un indirizzo non valido, un oggetto su due righe, un allegato senza contenuto...

    Arriva **subito**, quando crei il :class:`Message`, non all'invio: è un errore nel codice o nei
    dati, e riprovare non serve.
    """


class MailError(RemigeError):
    """L'invio non è riuscito: il server non risponde, rifiuta le credenziali o i destinatari.

    ``temporary`` dice se ha senso riprovare più tardi:

    - ``True``: il server non risponde, è sovraccarico, ha risposto con un codice ``4xx``
      ("riprova più tardi"). Un'email messa in coda con ``mailer.queue()`` viene riprovata;
    - ``False``: un codice ``5xx`` (indirizzo inesistente, mittente non permesso, credenziali
      sbagliate). Riprovare darebbe lo stesso errore: l'email in coda passa subito tra i job falliti.

    Il messaggio non contiene mai gli indirizzi dei destinatari, perché finisce nel log: nella
    risposta del server diventano ``<destinatario>``. Se il server li rifiuta tutti, gli indirizzi
    sono in ``refused``.
    """

    def __init__(self, message: str, *, temporary: bool, refused: Sequence[str] = ()) -> None:
        super().__init__(message)
        #: ``True`` se riprovare più tardi può funzionare.
        self.temporary = temporary
        #: Gli indirizzi rifiutati dal server quando li ha rifiutati tutti (``()`` per gli altri errori).
        self.refused = tuple(refused)
