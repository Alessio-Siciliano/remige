"""Deprecations: an old name keeps working, with a warning, until the next major release.

From the 1.0 on a public name is never removed at once (see *Versions and compatibility*):
the new name arrives, the old one keeps working and emits a :class:`DeprecationWarning` that
says what to use instead and when it goes away. This module makes that one line.

- A renamed **function or class**: the module gets a ``__getattr__`` that finds the old
  name::

      __getattr__ = renamed_names(__name__, {"OldName": "NewName"}, removed_in="2.0")

  The old name is not in ``__all__``; the new one is.
- A renamed **keyword argument**::

      @renamed_argument("folder", "path", removed_in="2.0")
      def export(path: str) -> None: ...

The warning points at the line of the user's code that uses the old name, never at
Remige's code or at Python's import machinery: that is the line pytest shows.
"""

from __future__ import annotations

import functools
import inspect
import os
import sys
import warnings
from collections.abc import Callable
from typing import Any

# The warning skips Remige's frames, to land on the user's line (Python already skips those
# of the import machinery, which ``from remige import OldName`` goes through).
_SKIP = (os.path.dirname(os.path.abspath(__file__)) + os.sep,)


def _warn(old: str, new: str, removed_in: str) -> None:
    warnings.warn(
        f"{old} is deprecated: use {new} instead. It will be removed in Remige {removed_in}.",
        DeprecationWarning,
        skip_file_prefixes=_SKIP,
    )


def renamed_names(
    module: str,
    names: dict[str, str],
    *,
    removed_in: str,
    then: Callable[[str], Any] | None = None,
) -> Callable[[str], Any]:
    """A module ``__getattr__`` that finds the old ``names`` (old name -> new name).

    The old name gives the object of the new one, with a warning. ``then`` is the module's
    own ``__getattr__``, for the other names, if it already had one.
    """

    def __getattr__(name: str) -> Any:
        if name in names:
            _warn(f"{module}.{name}", f"{module}.{names[name]}", removed_in)
            return getattr(sys.modules[module], names[name])
        if then is not None:
            return then(name)
        raise AttributeError(f"module {module!r} has no attribute {name!r}")

    return __getattr__


def renamed_argument[F: Callable[..., Any]](old: str, new: str, *, removed_in: str) -> Callable[[F], F]:
    """A decorator: the keyword argument ``old`` still works, as ``new``, with a warning.

    Passing both is a ``TypeError``, like any argument given twice.
    """

    def decorate(func: F) -> F:
        where = f"{func.__qualname__}()"

        def rename(kwargs: dict[str, Any]) -> None:
            if old in kwargs:
                if new in kwargs:
                    raise TypeError(
                        f"{where} got both '{old}' and '{new}': '{old}' is the old name of '{new}'."
                    )
                _warn(f"The argument '{old}' of {where}", f"'{new}'", removed_in)
                kwargs[new] = kwargs.pop(old)

        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                rename(kwargs)
                return await func(*args, **kwargs)

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            rename(kwargs)
            return func(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorate
