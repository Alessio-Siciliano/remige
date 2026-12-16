"""Health checks: :class:`Result`, :class:`Health` and the :class:`Report` they produce.

A check is a class with a ``check()`` method (created by the container) or a function. The
dependencies are asked for as parameters, like in jobs. It returns a :class:`Result`:

    class Payments:
        def __init__(self, gateway: Gateway) -> None:
            self.gateway = gateway

        def check(self) -> Result:
            if not self.gateway.ping():
                return Result.fail("the gateway doesn't answer")
            return Result.ok("answers")

The checks run all together, each in its own thread and its own scope, with a time limit:
a slow one doesn't make the others wait, and a stuck one counts as failed.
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

#: the three results of a check.
OK, WARN, FAIL = "ok", "warn", "fail"


@dataclass(frozen=True)
class Result:
    """The result of a check: ``ok``, ``warn`` (it works, but look into it) or ``fail`` (it doesn't work).

    Create it with :meth:`ok`, :meth:`warn` and :meth:`fail`; ``detail`` is a sentence for the reader.
    """

    status: str
    detail: str = ""

    @classmethod
    def ok(cls, detail: str = "") -> Result:
        """It works."""
        return cls(OK, detail)

    @classmethod
    def warn(cls, detail: str) -> Result:
        """It works, but something needs a look (e.g. failed jobs): it doesn't take the pod out of traffic."""
        return cls(WARN, detail)

    @classmethod
    def fail(cls, detail: str) -> Result:
        """It doesn't work."""
        return cls(FAIL, detail)


@dataclass(frozen=True)
class CheckResult:
    """The result of a check in the :class:`Report`, with the name and how long it took."""

    name: str
    status: str
    detail: str
    duration_ms: int
    critical: bool


@dataclass(frozen=True)
class Report:
    """The results of a round of checks."""

    checks: list[CheckResult] = field(default_factory=list)

    @property
    def status(self) -> str:
        """``fail`` if a check failed, ``warn`` if one warns, otherwise ``ok``."""
        statuses = {check.status for check in self.checks}
        return FAIL if FAIL in statuses else WARN if WARN in statuses else OK

    @property
    def ready(self) -> bool:
        """``True`` if no **critical** check failed: the app can receive traffic."""
        return not any(check.critical and check.status == FAIL for check in self.checks)

    def named(self, status: str) -> list[str]:
        """The names of the checks with this result."""
        return [check.name for check in self.checks if check.status == status]

    def to_dict(self, details: bool = True) -> dict[str, Any]:
        """The report as a dictionary (for the JSON); with ``details=False`` only the status."""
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
    """A check registered with :meth:`Health.check`."""

    name: str
    target: type[Any] | Callable[..., Any]
    critical: bool
    timeout: float


class Health:
    """The list of the application's health checks, and what runs them.

    Remige registers those of its modules by itself (database, storage, cache, queue, scheduler,
    mail); yours go in the ``health()`` method of a provider::

        class AppProvider(ServiceProvider):
            def health(self, health: Health) -> None:
                health.check("payments", Payments, critical=True, timeout=3)
    """

    def __init__(self, app: Application, timeout: float = 5.0) -> None:
        self.app = app
        #: the time limit of a check, in seconds, if it doesn't give its own.
        self.timeout = timeout
        self.checks: dict[str, Check] = {}
        #: ``True`` when the process is stopping: ``/readyz`` answers 503.
        self.draining = False

    def check(
        self,
        name: str,
        target: type[Any] | Callable[..., Any],
        *,
        critical: bool = False,
        timeout: float | None = None,
    ) -> Health:
        """Adds a check.

        Args:
            name: the name, in the report and in ``remige health --only``.
            target: a class with a ``check()`` method, or a function. The dependencies are
                asked for as parameters (and, for a class, in the constructor too).
            critical: if it fails, the app isn't ready: ``/readyz`` answers 503 and Kubernetes
                sends it no traffic. Only for what the app can't serve requests without.
            timeout: the most seconds; beyond that, the check counts as failed.

        Raises:
            ValueError: if the name is already there.
            TypeError: if ``target`` is neither a class with ``check()`` nor a function.
        """
        if name in self.checks:
            raise ValueError(f"The check '{name}' already exists: choose another name.")
        if isinstance(target, type):
            if not callable(getattr(target, "check", None)):
                raise TypeError(f"health.check(): {target.__qualname__} must have a check() method.")
        elif not callable(target):
            raise TypeError(f"health.check() wants a class with check() or a function, not {target!r}.")
        self.checks[name] = Check(name, target, critical, self.timeout if timeout is None else timeout)
        return self

    def drain(self) -> None:
        """The process is stopping: from now on ``/readyz`` answers 503."""
        self.draining = True

    def run(self, only: Iterable[str] | None = None, *, critical_only: bool = False) -> Report:
        """Runs the checks (all, those in ``only``, or only the critical ones), all together.

        Raises:
            ValueError: if ``only`` has a name that doesn't exist.
        """
        checks = list(self.checks.values())
        if only is not None:
            names = list(only)
            unknown = [name for name in names if name not in self.checks]
            if unknown:
                raise ValueError(
                    f"Unknown checks: {', '.join(unknown)}. "
                    f"The checks are: {', '.join(self.checks) or 'none'}."
                )
            checks = [check for check in checks if check.name in names]
        if critical_only:
            checks = [check for check in checks if check.critical]
        runs = [_Run(self.app, check) for check in checks]
        for run in runs:
            run.start()
        return Report([run.wait() for run in runs])


class _Run:
    """A check that runs in its own thread, with its own time limit."""

    def __init__(self, app: Application, check: Check) -> None:
        self.app = app
        self.check = check
        self.result: Result | None = None
        # daemon: a stuck check doesn't keep the process from exiting
        self.thread = threading.Thread(target=self._execute, name=f"remige-health-{check.name}", daemon=True)

    def start(self) -> None:
        self.start_time = time.monotonic()
        self.thread.start()

    def wait(self) -> CheckResult:
        remaining = self.check.timeout - (time.monotonic() - self.start_time)
        self.thread.join(max(remaining, 0))
        result = self.result
        if self.thread.is_alive() or result is None:
            result = Result.fail(f"no answer in {self.check.timeout:g} s")
        duration = round((time.monotonic() - self.start_time) * 1000)
        return CheckResult(self.check.name, result.status, result.detail, duration, self.check.critical)

    def _execute(self) -> None:
        try:
            if inspect.iscoroutinefunction(self._function()):
                value = asyncio.run(self.app.run_in_context_async(self._call_async))
            else:
                value = self.app.run_in_context(self._call)
            self.result = _as_result(value)
        except Exception as exc:  # noqa: BLE001 - a check that raises is a failed check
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
    return Result.fail(f"the check returned {value!r}: it must return a Result")


def _describe(exc: BaseException) -> str:
    message = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__
