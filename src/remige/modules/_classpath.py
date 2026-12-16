"""A class's path (``app.jobs.send_report:SendReport``) and the way back to the class.

It saves a queued job or listener, or a cached value, as text, and finds the class again
in another process.
"""

from __future__ import annotations

import importlib
from typing import Any


def class_path(cls: type[Any], same_process: bool = False) -> str:
    """``module:ClassName``: the way to find the class again in another process.

    With ``same_process`` (the ``sync`` queue, the fake one in tests) a class of the running
    script is fine too: the same process finds it again.

    Raises:
        TypeError: if the class can't be imported from another process: defined inside a
            function or in the script started with ``python file.py`` (``__main__``).
    """
    if "<locals>" in cls.__qualname__:
        raise TypeError(
            f"{cls.__qualname__} is defined inside a function: another process (the worker, another "
            "pod) couldn't import it. Move it to module level."
        )
    if cls.__module__ == "__main__" and not same_process:
        raise TypeError(
            f"{cls.__qualname__} is defined in the running script (__main__): another process (the "
            "worker, another pod) couldn't import it. Move it to a module, e.g. app/."
        )
    return f"{cls.__module__}:{cls.__qualname__}"


def load_class(path: str) -> type[Any]:
    """The class of ``module:ClassName``.

    Raises:
        ImportError: if the module or the class doesn't exist (anymore).
    """
    module_name, _, qualname = path.partition(":")
    if not module_name or not qualname:
        raise ImportError(f"'{path}' is not a class path (module:ClassName).")
    target: Any = importlib.import_module(module_name)
    for part in qualname.split("."):
        try:
            target = getattr(target, part)
        except AttributeError:
            raise ImportError(
                f"The class '{qualname}' doesn't exist in the module '{module_name}'."
            ) from None
    if not isinstance(target, type):
        raise ImportError(f"'{path}' is not a class.")
    return target
