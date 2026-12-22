"""The :class:`Job`: work to do in the background, with its data and the code that runs it."""

from __future__ import annotations

import inspect
import typing
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from ...container import Scope


class Job:
    """Work to do in the background: a dataclass with the data and a ``handle()`` method.

    The **data** are the fields of the dataclass, saved on the queue as JSON: simple types
    (ids, strings, numbers, dates). The **dependencies** (services, connections) are asked for
    as parameters of ``handle()``: the worker resolves them in the job's scope, like the
    container does with constructors::

        @dataclass
        class SendReport(Job):
            user_id: int
            month: str

            tries = 3        # up to 3 attempts
            backoff = 60     # one minute between one attempt and the next

            def handle(self, db: Connection, mailer: Mailer) -> None:
                user = db.table("users").find(self.user_id)
                ...

            def failed(self, error: BaseException) -> None:
                ...          # all the attempts failed: tell someone

    You put it on the queue with ``queue.push(SendReport(user_id=7, month="2026-11"))``.

    Class attributes (without a type annotation, otherwise they become fields):
        tries: how many times to try it before marking it as failed (default 1).
        backoff: the seconds to wait before trying again; a list for each attempt
            (``[10, 60, 300]``: the last one holds for the following ones).
        queue: the name of the queue (default: ``QUEUE_NAME``, that is ``default``).
    """

    tries: ClassVar[int] = 1
    backoff: ClassVar[int | Sequence[int]] = 0
    queue: ClassVar[str | None] = None

    def failed(self, error: BaseException) -> Any:
        """Called when all the attempts have failed. Override it (``async def`` too) to react."""
        return None

    def should_retry(self, error: BaseException) -> bool:
        """``False`` for an error that trying again won't fix: the job fails at once, with no more attempts.

        By default every error is tried again (while ``tries`` are left). Override it, for example,
        not to insist on bad data::

            def should_retry(self, error: BaseException) -> bool:
                return not isinstance(error, ValueError)
        """
        return True

    # -- used by the queue and the worker ---------------------------------------------------

    def _max_tries(self) -> int:
        """How many times to try it, at least once."""
        return max(1, int(self.tries))

    def _retry_delay(self, attempt: int) -> int:
        """The seconds to wait after the failed attempt number ``attempt`` (from 1)."""
        return backoff_delay(self.backoff, attempt)

    def _queue_name(self) -> str | None:
        return self.queue

    def _handler(self) -> Callable[..., Any]:
        """The method that runs the job: ``handle``."""
        handle = getattr(self, "handle", None)
        if not callable(handle):
            raise TypeError(f"The job {type(self).__qualname__} must have a handle() method.")
        return typing.cast(Callable[..., Any], handle)

    def _failed_is_async(self) -> bool:
        """``True`` if ``failed`` is ``async def``."""
        return inspect.iscoroutinefunction(self.failed)

    def _is_async(self) -> bool:
        """``True`` if ``handle`` is ``async def``: the worker runs it with ``await``."""
        return inspect.iscoroutinefunction(self._handler())

    def _call(self, scope: Scope) -> Any:
        """Runs ``handle`` with the dependencies resolved in ``scope``.

        With an ``async def`` ``handle`` it returns the coroutine, to await.
        """
        handle = self._handler()
        return handle(**dependencies(handle, scope))

    def _description(self) -> str:
        """The name of the job in the worker's output and in ``queue:failed``."""
        return type(self).__qualname__


def backoff_delay(backoff: int | Sequence[int], attempt: int) -> int:
    """The ``backoff`` for the attempt ``attempt``: a number, or a list (the last one then always holds)."""
    if isinstance(backoff, int):
        return max(0, backoff)
    delays = list(backoff) or [0]
    return max(0, delays[min(max(attempt, 1), len(delays)) - 1])


def dependencies(func: Callable[..., Any], scope: Scope) -> dict[str, Any]:
    """The parameters of ``func`` resolved by the container, from their types: ``(db: Connection)``.

    A parameter with a default value gets the service only if it's registered.

    Raises:
        TypeError: for a parameter with no type and no default value.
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
                f"{func.__qualname__}: the parameter '{name}' has no type, so the container "
                "doesn't know what to pass to it. Write the type, e.g. `db: Connection`."
            )
        if parameter.default is not parameter.empty and not scope.app.container.is_registered(hints[name]):
            continue  # optional and not registered: the default stays
        values[name] = scope.resolve(hints[name])
    return values
