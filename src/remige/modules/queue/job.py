"""Il :class:`Job`: un lavoro da fare in background, con i suoi dati e il codice che lo esegue."""

from __future__ import annotations

import inspect
import typing
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from ...container import Scope


class Job:
    """Un lavoro da fare in background: una dataclass con i dati e un metodo ``handle()``.

    I **dati** sono i campi della dataclass, salvati in coda come JSON: tipi semplici
    (id, testi, numeri, date). Le **dipendenze** (servizi, connessioni) si chiedono come
    parametri di ``handle()``: il worker le risolve nello scope del job, come il container
    fa con i costruttori::

        @dataclass
        class InviaReport(Job):
            utente_id: int
            mese: str

            tries = 3        # fino a 3 tentativi
            backoff = 60     # un minuto tra un tentativo e l'altro

            def handle(self, db: Connection, mailer: Mailer) -> None:
                utente = db.table("users").find(self.utente_id)
                ...

            def failed(self, error: BaseException) -> None:
                ...          # tutti i tentativi sono falliti: avvisa qualcuno

    Si mette in coda con ``queue.push(InviaReport(utente_id=7, mese="2026-11"))``.

    Attributi di classe (senza annotazione di tipo, altrimenti diventano campi):
        tries: quante volte provarlo prima di darlo per fallito (default 1).
        backoff: i secondi di attesa prima di riprovare; una lista per tentativo
            (``[10, 60, 300]``: l'ultimo vale per i successivi).
        queue: il nome della coda (default: ``QUEUE_NAME``, cioè ``default``).
    """

    tries: ClassVar[int] = 1
    backoff: ClassVar[int | Sequence[int]] = 0
    queue: ClassVar[str | None] = None

    def failed(self, error: BaseException) -> Any:
        """Chiamato quando tutti i tentativi sono falliti. Ridefiniscilo (anche ``async def``) per reagire."""
        return None

    def should_retry(self, error: BaseException) -> bool:
        """``False`` per un errore che riprovare non risolve: il job fallisce subito, senza altri tentativi.

        Di default ogni errore si riprova (finché restano ``tries``). Ridefiniscilo, per esempio,
        per non insistere con un dato sbagliato::

            def should_retry(self, error: BaseException) -> bool:
                return not isinstance(error, ValueError)
        """
        return True

    # -- usati dalla coda e dal worker ------------------------------------------------------

    def max_tries(self) -> int:
        """Quante volte provarlo, almeno una."""
        return max(1, int(self.tries))

    def retry_delay(self, attempt: int) -> int:
        """I secondi di attesa dopo il tentativo numero ``attempt`` (da 1) fallito."""
        return backoff_delay(self.backoff, attempt)

    def queue_name(self) -> str | None:
        return self.queue

    def handler(self) -> Callable[..., Any]:
        """Il metodo che esegue il job: ``handle``."""
        handle = getattr(self, "handle", None)
        if not callable(handle):
            raise TypeError(f"Il job {type(self).__qualname__} deve avere un metodo handle().")
        return typing.cast(Callable[..., Any], handle)

    def failed_is_async(self) -> bool:
        """``True`` se ``failed`` è ``async def``."""
        return inspect.iscoroutinefunction(self.failed)

    def is_async(self) -> bool:
        """``True`` se ``handle`` è ``async def``: il worker lo esegue con ``await``."""
        return inspect.iscoroutinefunction(self.handler())

    def call(self, scope: Scope) -> Any:
        """Esegue ``handle`` con le dipendenze risolte in ``scope``.

        Con un ``handle`` ``async def`` restituisce la coroutine, da attendere.
        """
        handle = self.handler()
        return handle(**dependencies(handle, scope))

    def description(self) -> str:
        """Il nome del job nell'output del worker e in ``queue:failed``."""
        return type(self).__qualname__


def backoff_delay(backoff: int | Sequence[int], attempt: int) -> int:
    """Il ``backoff`` per il tentativo ``attempt``: un numero, o una lista (l'ultimo vale poi sempre)."""
    if isinstance(backoff, int):
        return max(0, backoff)
    delays = list(backoff) or [0]
    return max(0, delays[min(max(attempt, 1), len(delays)) - 1])


def dependencies(func: Callable[..., Any], scope: Scope) -> dict[str, Any]:
    """I parametri di ``func`` risolti dal container, dai loro tipi: ``(db: Connection)``.

    Un parametro con un valore di default riceve il servizio solo se è registrato.

    Raises:
        TypeError: per un parametro senza tipo e senza valore di default.
    """
    hints = typing.get_type_hints(func)
    values: dict[str, Any] = {}
    for name, parameter in inspect.signature(func).parameters.items():
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            continue
        if name not in hints:
            if parameter.default is not parameter.empty:
                continue
            raise TypeError(
                f"{func.__qualname__}: il parametro '{name}' non ha un tipo, quindi il container "
                "non sa cosa passargli. Scrivi il tipo, es. `db: Connection`."
            )
        if parameter.default is not parameter.empty and not scope.app.container.is_registered(hints[name]):
            continue  # facoltativo e non registrato: resta il default
        values[name] = scope.resolve(hints[name])
    return values
