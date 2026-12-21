"""Dependency container, with autowiring by type.

Services are registered **by class** and resolved by reading the type annotations
of the constructor (or of the factory)::

    class UserRepository:
        def __init__(self, db: Connection) -> None: ...

    container.register(Connection, create_connection, scope="scoped")
    container.register(UserRepository, scope="scoped")
    repo = container.resolve(UserRepository)        # type: UserRepository

The Container is **shared** by the whole ``Application`` and holds only state that is
safe to share: the registrations (read-only after bootstrap) and the ``app_singleton``
instances. ``scoped`` state does NOT live here: it lives in the
:class:`~remige.container.scope.Scope` bound to the current execution context
(see :mod:`remige.container.scope`).
"""

from __future__ import annotations

import builtins
import inspect
import threading
import types
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, TypeVar, Union, cast, get_args, get_origin

from .._lifecycle import close_async, close_sync
from ..exceptions import (
    CircularDependencyError,
    InvalidScopeError,
    ScopeMismatchError,
    ServiceNotRegisteredError,
    UnresolvableDependencyError,
)

if TYPE_CHECKING:
    from .scope import Scope

T = TypeVar("T")
#: the type of the object passed to ``override`` (e.g. ``FakeMailer`` in place of ``Mailer``).
S = TypeVar("S")

#: The three lifetimes a dependency can have.
ScopeType = Literal["transient", "scoped", "app_singleton"]

VALID_SCOPES: tuple[str, ...] = ("transient", "scoped", "app_singleton")


@dataclass
class Binding:
    """A registration: how to create the service and how long it lives."""

    key: type[Any]
    factory: Callable[..., Any]
    scope: ScopeType
    #: ``False`` for instances passed with :meth:`Container.instance`: whoever created them owns them,
    #: so Remige does not close them at ``shutdown``.
    owned: bool = True
    #: the factory's signature, read on first resolution and then reused.
    signature: inspect.Signature | None = field(default=None, repr=False)


@dataclass
class _Resolution:
    """State of a single resolution: the dependency chain and the singleton being built."""

    chain: list[type[Any]] = field(default_factory=list[type[Any]])
    #: the ``app_singleton`` being built, if any: it cannot depend on ``scoped`` services.
    singleton_owner: type[Any] | None = None


class Container:
    """Instantiable dependency container, with autowiring and explicit scope handling."""

    def __init__(self) -> None:
        self._bindings: dict[type[Any], Binding] = {}
        #: classes built by autowiring (never registered): their binding is kept, so the
        #: constructor's signature is read once. ``_bindings`` is checked first: a later
        #: ``register()`` or ``override()`` wins.
        self._autowired: dict[type[Any], Binding] = {}
        self._app_singletons: dict[type[Any], Any] = {}
        #: explains a service that is not registered (e.g. from a module that is not active):
        #: ``(type, requested by) -> message`` or ``None``. Set by the ``Application``; a message stops
        #: autowiring.
        self.explain_missing: Callable[[Any, str | None], str | None] | None = None
        # RLock: building a singleton may need other singletons in the same thread.
        self._lock = threading.RLock()

    # -- registration --------------------------------------------------------

    def register(
        self,
        key: Callable[..., T],
        factory: Callable[..., T] | None = None,
        scope: ScopeType = "transient",
    ) -> Container:
        """Register a service.

        Args:
            key: the class the service is requested by (can be abstract or a ``Protocol``).
            factory: how to create it. Either a concrete class (e.g. the implementation of an
                interface) or a function; its annotated parameters are resolved by the
                Container. If omitted, ``key`` itself is used.
            scope: ``transient``, ``scoped`` or ``app_singleton``.

        Returns:
            The Container itself, so calls can be chained.
        """
        cls = _as_key(key)
        if scope not in VALID_SCOPES:
            raise InvalidScopeError(
                f"Invalid scope '{scope}' for '{_name(cls)}'. Allowed: {', '.join(VALID_SCOPES)}."
            )
        target: Callable[..., Any] = factory if factory is not None else cls
        if not callable(target):
            raise TypeError(f"The factory of '{_name(cls)}' must be callable.")
        if isinstance(target, type) and target is not cls and not _is_protocol(cls):
            if not issubclass(target, cls):
                raise TypeError(f"'{_name(target)}' is not a subclass of '{_name(cls)}'.")
        self._bindings[cls] = Binding(cls, target, scope)
        return self

    def instance(self, key: Callable[..., Any], obj: object) -> Container:
        """Register an already created object as an ``app_singleton``.

        Remige does not close it at ``shutdown``: whoever created it owns it.

        Raises:
            TypeError: if ``obj`` is not an instance of ``key`` (except for ``Protocol`` keys).
        """
        cls = _as_key(key)
        if not _is_protocol(cls) and not isinstance(obj, cls):
            raise TypeError(f"{obj!r} is not an instance of '{_name(cls)}'.")
        with self._lock:
            self._bindings[cls] = Binding(cls, lambda: obj, "app_singleton", owned=False)
            self._app_singletons[cls] = obj
        return self

    @contextmanager
    def override(self, key: Callable[..., Any], obj: S) -> Generator[S, None, None]:
        """Replace a service with ``obj`` inside the ``with`` block, then restore the original.

        Meant for tests: ``with container.override(Mailer, FakeMailer()) as fake: ...``.
        The replacement applies at once, even in a scope that is already open, and keeps the scope
        of the original registration (so ``@transactional`` keeps working on a fake connection).
        Remige does not close ``obj``: whoever created it owns it.

        It applies to the whole application, not just the current context; singletons already
        created that depend on the service keep using the one they received.

        Raises:
            TypeError: if ``obj`` is not an instance of ``key`` (except for ``Protocol`` keys).
        """
        cls = _as_key(key)
        if not _is_protocol(cls) and not isinstance(obj, cls):
            raise TypeError(f"{obj!r} is not an instance of '{_name(cls)}'.")
        with self._lock:
            previous = self._bindings.get(cls)
            scope = previous.scope if previous is not None else "app_singleton"
            self._bindings[cls] = Binding(cls, lambda: obj, scope, owned=False)
        try:
            yield obj
        finally:
            with self._lock:
                if previous is None:
                    self._bindings.pop(cls, None)
                else:
                    self._bindings[cls] = previous

    def is_registered(self, key: Callable[..., Any]) -> bool:
        """``True`` if the service is registered."""
        return key in self._bindings

    def scope_of(self, key: Callable[..., Any]) -> ScopeType:
        """The scope the service is registered with."""
        binding = self._bindings.get(cast(type[Any], key))
        if binding is None:
            raise ServiceNotRegisteredError(f"'{_name(key)}' is not registered in the Container.")
        return binding.scope

    # -- resolution ----------------------------------------------------------

    def resolve(self, key: Callable[..., T], scope: Scope | None = None) -> T:
        """Return the requested service, creating its dependencies according to their scope.

        Args:
            key: the service class.
            scope: the active scope (needed for ``scoped`` services). If ``None``, the one of
                the current context is used.

        Concrete classes that are not registered are built anyway (as ``transient``), by
        resolving their constructor: register them only if you need another scope or a
        different implementation.
        """
        return cast(T, self._resolve(_as_key(key), scope, _Resolution()))

    def _resolve(self, key: type[Any], scope: Scope | None, resolution: _Resolution) -> Any:
        binding = self._binding_for(key, resolution)

        if key in resolution.chain:
            cycle = " -> ".join(_name(k) for k in [*resolution.chain, key])
            raise CircularDependencyError(f"Circular dependency: {cycle}.")

        if binding.scope == "scoped" and resolution.singleton_owner is not None:
            raise ScopeMismatchError(
                f"'{_name(resolution.singleton_owner)}' is app_singleton but depends on "
                f"'{_name(key)}', which is scoped: it would keep it alive past the end of the request. "
                f"Register '{_name(resolution.singleton_owner)}' as scoped."
            )

        if not binding.owned:
            # instance supplied from outside (instance/override): no caching, no closing
            return binding.factory()

        resolution.chain.append(key)
        try:
            if binding.scope == "app_singleton":
                return self._resolve_singleton(binding, scope, resolution)
            if binding.scope == "scoped":
                if scope is None:
                    from .scope import get_active_scope  # lazy import: avoids an import cycle

                    scope = get_active_scope()
                active = scope
                return active.get_or_create(key, lambda: self._build(binding, active, resolution))
            return self._build(binding, scope, resolution)
        finally:
            resolution.chain.pop()

    def _resolve_singleton(self, binding: Binding, scope: Scope | None, resolution: _Resolution) -> Any:
        with self._lock:
            if binding.key not in self._app_singletons:
                owner = resolution.singleton_owner
                resolution.singleton_owner = owner or binding.key
                try:
                    self._app_singletons[binding.key] = self._build(binding, scope, resolution)
                finally:
                    resolution.singleton_owner = owner
            return self._app_singletons[binding.key]

    def _binding_for(self, key: type[Any], resolution: _Resolution) -> Binding:
        binding = self._bindings.get(key)
        if binding is not None:
            return binding
        self._raise_if_explained(key, _name(resolution.chain[-1]) if resolution.chain else None)
        autowired = self._autowired.get(key)
        if autowired is not None:
            return autowired
        if _is_autowirable(key):
            # setdefault: two threads resolving it at once keep the same binding
            return self._autowired.setdefault(key, Binding(key, key, "transient"))
        requested_by = f" (requested by '{_name(resolution.chain[-1])}')" if resolution.chain else ""
        raise ServiceNotRegisteredError(
            f"'{_name(key)}' is not registered in the Container{requested_by}. "
            f"Abstract classes, Protocols and built-in types must be registered with "
            f"`register({_name(key)}, implementation)`."
        )

    def _build(self, binding: Binding, scope: Scope | None, resolution: _Resolution) -> Any:
        """Call the factory, resolving its annotated parameters."""
        signature = self._signature_of(binding)
        if signature is None:
            return binding.factory()

        args: list[Any] = []
        kwargs: dict[str, Any] = {}
        for param in signature.parameters.values():
            if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
                continue
            value = self._argument_for(binding, param, scope, resolution)
            if value is _USE_DEFAULT:
                continue
            if param.kind is param.POSITIONAL_ONLY:
                args.append(value)
            else:
                kwargs[param.name] = value
        return binding.factory(*args, **kwargs)

    def _argument_for(
        self, binding: Binding, param: inspect.Parameter, scope: Scope | None, resolution: _Resolution
    ) -> Any:
        has_default = param.default is not param.empty
        if param.annotation is param.empty:
            if has_default:
                return _USE_DEFAULT
            raise UnresolvableDependencyError(
                f"Parameter '{param.name}' of '{_name(binding.factory)}' has no type annotation: "
                "the Container does not know what to pass to it."
            )

        dependency, optional = _unwrap_optional(param.annotation)
        if dependency is not None and dependency in self._bindings:
            return self._resolve(dependency, scope, resolution)
        # A parameter with a default gets a service only if it is registered: so a default
        # (e.g. `logger: Logger | None = None`) stays in effect until someone registers that type.
        if has_default:
            return _USE_DEFAULT
        if dependency is not None and not optional:
            self._raise_if_explained(dependency, _name(binding.factory))
        if dependency is not None and _is_autowirable(dependency):
            return self._resolve(dependency, scope, resolution)
        if optional:
            return None
        raise UnresolvableDependencyError(
            f"Cannot resolve parameter '{param.name}: {_name(param.annotation)}' of "
            f"'{_name(binding.factory)}': register the type in the Container or give the parameter a default."
        )

    def _raise_if_explained(self, key: Any, requested_by: str | None) -> None:
        """A service with an explanation (e.g. its module is not active) is not built automatically."""
        if self.explain_missing is not None:
            message = self.explain_missing(key, requested_by)
            if message is not None:
                raise ServiceNotRegisteredError(message)

    def _signature_of(self, binding: Binding) -> inspect.Signature | None:
        if binding.signature is None:
            try:
                binding.signature = inspect.signature(binding.factory, eval_str=True)
            except (ValueError, TypeError):
                return None  # factory without a readable signature (e.g. a builtin): called with no arguments
            except NameError as exc:
                raise UnresolvableDependencyError(
                    f"The annotations of '{_name(binding.factory)}' cannot be resolved ({exc}). "
                    "Define the classes used in annotations at module level."
                ) from exc
        return binding.signature

    # -- teardown ------------------------------------------------------------

    def close_singletons(self) -> None:
        """Close the ``app_singleton`` instances that have a ``close()`` (end of the Application's life)."""
        for key, instance in self._pop_singletons():
            close_sync(_name(key), instance)

    async def aclose_singletons(self) -> None:
        """``async`` version of :meth:`close_singletons`, for clients that close asynchronously."""
        for key, instance in self._pop_singletons():
            await close_async(_name(key), instance)

    def _pop_singletons(self) -> list[tuple[type[Any], Any]]:
        """Remove the ``app_singleton`` instances created by Remige and return them in reverse order."""
        with self._lock:
            owned = [
                (key, instance) for key, instance in self._app_singletons.items() if self._bindings[key].owned
            ]
            for key, _ in owned:
                del self._app_singletons[key]
        return list(reversed(owned))


class _UseDefault:
    """Placeholder: do not pass the parameter, let its default apply."""


_USE_DEFAULT = _UseDefault()


def _as_key(key: Callable[..., Any]) -> type[Any]:
    if not isinstance(key, type):
        raise TypeError(f"A service key must be a class, not {key!r}.")
    return key


def _is_protocol(cls: type[Any]) -> bool:
    return bool(getattr(cls, "_is_protocol", False))


def _is_autowirable(cls: object) -> bool:
    """A concrete, user-defined class: it can be built without registering it."""
    return (
        isinstance(cls, type)
        and cls.__module__ != builtins.__name__
        and not inspect.isabstract(cls)
        and not _is_protocol(cls)
    )


def _unwrap_optional(annotation: Any) -> tuple[type[Any] | None, bool]:
    """``X | None`` -> ``(X, True)``; ``X`` -> ``(X, False)``; anything else -> ``(None, ...)``."""
    if isinstance(annotation, type):
        return annotation, False
    if get_origin(annotation) in (Union, types.UnionType):
        members = [arg for arg in get_args(annotation) if arg is not type(None)]
        optional = len(members) < len(get_args(annotation))
        if len(members) == 1 and isinstance(members[0], type):
            return members[0], optional
        return None, optional
    return None, False


def _name(obj: object) -> str:
    return getattr(obj, "__qualname__", None) or repr(obj)
