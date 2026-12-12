"""I controlli di salute: :class:`Result`, :class:`Health` e il :class:`Report` che producono.

Un controllo è una classe con un metodo ``check()`` (creata dal container) o una funzione. Le
dipendenze si chiedono come parametri, come nei job. Restituisce un :class:`Result`:

    class Pagamenti:
        def __init__(self, gateway: Gateway) -> None:
            self.gateway = gateway

        def check(self) -> Result:
            if not self.gateway.ping():
                return Result.fail("il gateway non risponde")
            return Result.ok("risponde")

I controlli girano tutti insieme, ognuno nel suo thread e nel suo scope, con un tempo massimo:
uno lento non fa aspettare gli altri, e uno bloccato conta come fallito.
"""

from __future__ import annotations

import asyncio
import inspect
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ...container import get_active_scope
from ..queue.job import dependencies

if TYPE_CHECKING:
    from ...application import Application

#: i tre esiti di un controllo.
OK, WARN, FAIL = "ok", "warn", "fail"


@dataclass(frozen=True)
class Result:
    """L'esito di un controllo: ``ok``, ``warn`` (funziona, ma guardaci) o ``fail`` (non funziona).

    Si crea con :meth:`ok`, :meth:`warn` e :meth:`fail`; ``detail`` è una frase per chi legge.
    """

    status: str
    detail: str = ""

    @classmethod
    def ok(cls, detail: str = "") -> Result:
        """Funziona."""
        return cls(OK, detail)

    @classmethod
    def warn(cls, detail: str) -> Result:
        """Funziona, ma qualcosa va guardato (es. job falliti): non toglie il pod dal traffico."""
        return cls(WARN, detail)

    @classmethod
    def fail(cls, detail: str) -> Result:
        """Non funziona."""
        return cls(FAIL, detail)


@dataclass(frozen=True)
class CheckResult:
    """L'esito di un controllo nel :class:`Report`, con il nome e quanto ci ha messo."""

    name: str
    status: str
    detail: str
    duration_ms: int
    critical: bool


@dataclass(frozen=True)
class Report:
    """Gli esiti di un giro di controlli."""

    checks: list[CheckResult] = field(default_factory=list)

    @property
    def status(self) -> str:
        """``fail`` se un controllo è fallito, ``warn`` se uno avvisa, altrimenti ``ok``."""
        statuses = {check.status for check in self.checks}
        return FAIL if FAIL in statuses else WARN if WARN in statuses else OK

    @property
    def ready(self) -> bool:
        """``True`` se nessun controllo **critico** è fallito: l'app può ricevere traffico."""
        return not any(check.critical and check.status == FAIL for check in self.checks)

    def named(self, status: str) -> list[str]:
        """I nomi dei controlli con questo esito."""
        return [check.name for check in self.checks if check.status == status]

    def to_dict(self, details: bool = True) -> dict[str, Any]:
        """Il report come dizionario (per il JSON); con ``details=False`` solo lo stato."""
        if not details:
            return {"status": self.status}
        return {
            "status": self.status,
            "checks": {
                check.name: {
                    "status": check.status,
                    "detail": check.detail,
                    "duration_ms": check.duration_ms,
                    "critical": check.critical,
                }
                for check in self.checks
            },
        }


@dataclass(frozen=True)
class Check:
    """Un controllo registrato con :meth:`Health.check`."""

    name: str
    target: type[Any] | Callable[..., Any]
    critical: bool
    timeout: float


class Health:
    """L'elenco dei controlli di salute dell'applicazione, e chi li esegue.

    Remige registra da solo quelli dei suoi moduli (database, storage, cache, coda, scheduler,
    mail); i tuoi si aggiungono nel metodo ``health()`` di un provider::

        class AppProvider(ServiceProvider):
            def health(self, health: Health) -> None:
                health.check("pagamenti", Pagamenti, critical=True, timeout=3)
    """

    def __init__(self, app: Application, timeout: float = 5.0) -> None:
        self.app = app
        #: il tempo massimo di un controllo, in secondi, se non ne indica uno suo.
        self.timeout = timeout
        self.checks: dict[str, Check] = {}
        #: ``True`` quando il processo si sta fermando: ``/readyz`` risponde 503.
        self.draining = False

    def check(
        self,
        name: str,
        target: type[Any] | Callable[..., Any],
        *,
        critical: bool = False,
        timeout: float | None = None,
    ) -> Health:
        """Aggiunge un controllo.

        Args:
            name: il nome, nel report e in ``remige health --only``.
            target: una classe con un metodo ``check()``, o una funzione. Le dipendenze si
                chiedono come parametri (e, per una classe, anche nel costruttore).
            critical: se fallisce, l'app non è pronta: ``/readyz`` risponde 503 e Kubernetes
                non le manda traffico. Solo per ciò senza cui l'app non può servire richieste.
            timeout: secondi al massimo; oltre, il controllo conta come fallito.

        Raises:
            ValueError: se il nome c'è già.
            TypeError: se ``target`` non è né una classe con ``check()`` né una funzione.
        """
        if name in self.checks:
            raise ValueError(f"Il controllo '{name}' c'è già: scegli un altro nome.")
        if isinstance(target, type):
            if not callable(getattr(target, "check", None)):
                raise TypeError(f"health.check(): {target.__qualname__} deve avere un metodo check().")
        elif not callable(target):
            raise TypeError(f"health.check() vuole una classe con check() o una funzione, non {target!r}.")
        self.checks[name] = Check(name, target, critical, self.timeout if timeout is None else timeout)
        return self

    def drain(self) -> None:
        """Il processo si sta fermando: da qui ``/readyz`` risponde 503."""
        self.draining = True

    def run(self, only: Iterable[str] | None = None, *, critical_only: bool = False) -> Report:
        """Esegue i controlli (tutti, quelli in ``only``, o solo i critici), tutti insieme.

        Raises:
            ValueError: se in ``only`` c'è un nome che non esiste.
        """
        checks = list(self.checks.values())
        if only is not None:
            names = list(only)
            unknown = [name for name in names if name not in self.checks]
            if unknown:
                raise ValueError(
                    f"Controlli sconosciuti: {', '.join(unknown)}. "
                    f"Ci sono: {', '.join(self.checks) or 'nessuno'}."
                )
            checks = [check for check in checks if check.name in names]
        if critical_only:
            checks = [check for check in checks if check.critical]
        runs = [_Run(self.app, check) for check in checks]
        for run in runs:
            run.start()
        return Report([run.wait() for run in runs])


class _Run:
    """Un controllo che gira nel suo thread, con il suo tempo massimo."""

    def __init__(self, app: Application, check: Check) -> None:
        self.app = app
        self.check = check
        self.result: Result | None = None
        # daemon: un controllo bloccato non impedisce al processo di uscire
        self.thread = threading.Thread(target=self._execute, name=f"remige-health-{check.name}", daemon=True)

    def start(self) -> None:
        self.start_time = time.monotonic()
        self.thread.start()

    def wait(self) -> CheckResult:
        remaining = self.check.timeout - (time.monotonic() - self.start_time)
        self.thread.join(max(remaining, 0))
        result = self.result
        if self.thread.is_alive() or result is None:
            result = Result.fail(f"nessuna risposta in {self.check.timeout:g} s")
        duration = round((time.monotonic() - self.start_time) * 1000)
        return CheckResult(self.check.name, result.status, result.detail, duration, self.check.critical)

    def _execute(self) -> None:
        try:
            if inspect.iscoroutinefunction(self._function()):
                value = asyncio.run(self.app.run_in_context_async(self._call_async))
            else:
                value = self.app.run_in_context(self._call)
            self.result = _as_result(value)
        except Exception as exc:  # noqa: BLE001 - un controllo che solleva è un controllo fallito
            self.result = Result.fail(_describe(exc))

    def _function(self) -> Callable[..., Any]:
        target = self.check.target
        return getattr(target, "check") if isinstance(target, type) else target  # noqa: B009

    def _handler(self) -> Callable[..., Any]:
        target = self.check.target
        if isinstance(target, type):
            handler: Callable[..., Any] = get_active_scope().resolve(target).check
            return handler
        return target

    def _call(self) -> Any:
        handler = self._handler()
        return handler(**dependencies(handler, get_active_scope()))

    async def _call_async(self) -> Any:
        handler = self._handler()
        return await handler(**dependencies(handler, get_active_scope()))


def _as_result(value: Any) -> Result:
    if value is None:
        return Result.ok()
    if isinstance(value, Result):
        return value
    return Result.fail(f"il controllo ha restituito {value!r}: deve restituire un Result")


def _describe(exc: BaseException) -> str:
    message = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__
