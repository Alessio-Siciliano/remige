"""Exceptions of the Remige framework.

They all derive from :class:`RemigeError`, so an application can catch
any framework error with a single ``except RemigeError``.
"""

from __future__ import annotations


class RemigeError(Exception):
    """Base class of all Remige exceptions."""


class ServiceNotRegisteredError(RemigeError):
    """The requested service is not registered and cannot be built on its own.

    This happens with abstract classes, ``Protocol`` and built-in types (``str``, ``int``...):
    register them with their implementation or a factory.
    """


class UnresolvableDependencyError(RemigeError):
    """A constructor (or factory) parameter cannot be resolved.

    For example because it has no type annotation, or its type is not registered
    and the parameter has no default value.
    """


class CircularDependencyError(RemigeError):
    """Two or more services depend on each other (``A -> B -> A``)."""


class ScopeMismatchError(RemigeError):
    """A service depends on another one that lives shorter than it does.

    The typical case: an ``app_singleton`` that receives a ``scoped`` connection. It
    would keep it alive past the end of the request, sharing it between requests.
    """


class NoActiveScopeError(RemigeError):
    """A ``scoped`` dependency was resolved outside an active scope.

    This happens when you resolve a ``scoped`` service (or call a
    ``@transactional`` method) without first entering ``app.scope()`` or
    ``app.run_in_context(...)``.
    """


class InvalidScopeError(RemigeError, ValueError):
    """A service was registered with an invalid scope."""


class AsyncResourceError(RemigeError, TypeError):
    """An asynchronous resource (e.g. a coroutine ``commit()``) is used from synchronous code.

    This happens, for example, when ``@transactional`` decorates a ``def`` function while
    the registered connection is asynchronous (asyncpg, SQLAlchemy's ``AsyncSession``, ...):
    the commit could not be awaited. Fix: use an ``async def`` function.
    """


class ConfigError(RemigeError, ValueError):
    """A required setting is missing or has an invalid value."""


class UnsafePathError(RemigeError, ValueError):
    """A path goes outside the allowed folder (e.g. ``../../etc/passwd``).

    Raised by storage for file paths, and by zip extraction for the names
    of the files inside the archive (*zip slip* attack).
    """


class MigrationError(RemigeError):
    """A database migration is invalid or failed.

    The changes of the failed migration are rolled back; those that ran before it stay.
    """


class SeederError(RemigeError):
    """A seeder does not exist or failed.

    Everything the seeders wrote in that run is rolled back.
    """


class DataTransferError(RemigeError):
    """A ``db:export``/``db:import`` (or a seeder's SQL file) is invalid or failed.

    A failed import leaves nothing behind: the file runs in a single transaction.
    """
