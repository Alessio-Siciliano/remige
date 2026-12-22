"""The ``Application``: owns the Container, loads the providers and opens scopes.

Unlike a global Singleton, the ``Application`` can be instantiated: you can
have several isolated applications in the same Python process (useful in tests
and for multiple configurations).

No module is active on its own: you activate them by listing their providers::

    app = Application(providers=[DatabaseProvider, MailProvider])

    with app.scope():
        service = app.resolve(UserService)
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator, Iterable
from contextlib import asynccontextmanager, contextmanager
from typing import Any, ParamSpec, TypeVar

from .config import Config, _misspelled_settings
from .console import ConsoleApp
from .container import Container, Scope, ScopeType, activate_scope
from .exceptions import ConfigError
from .modules.log import _configure_logging
from .provider import ServiceProvider

T = TypeVar("T")
#: the type of the object passed to ``override`` (e.g. ``FakeMailer`` instead of ``Mailer``).
S = TypeVar("S")
R = TypeVar("R")
P = ParamSpec("P")


class Application:
    """The main application instance: container, providers, CLI and scope management."""

    def __init__(
        self,
        providers: Iterable[type[ServiceProvider]] = (),
        config: Config | None = None,
    ) -> None:
        """Creates the application.

        Args:
            providers: the providers to load: those of the modules to activate (e.g.
                ``DatabaseProvider``) and your own. No module is active unless it is here.
            config: the settings. If omitted, :meth:`Config.load` reads ``.env`` (if it
                exists) and the environment variables.
        """
        #: the file where the application was created (e.g. ``bootstrap/app.py``): messages that
        #: say to add a provider point to it. ``None`` if it is not a file.
        self.defined_in = _caller_file()
        self.container = Container()
        self.container.explain_missing = self._explain_missing
        #: the application settings, injectable as ``Config``.
        self.config = config if config is not None else Config.load()
        #: the CLI interface: ``app.console.add(MyCommand)``.
        self.console = ConsoleApp(self)
        self.providers: list[ServiceProvider] = []
        self._booted = False

        # A service can ask for the Application itself in its constructor.
        self.container.instance(Application, self)
        self.container.instance(Container, self.container)
        self.container.instance(ConsoleApp, self.console)
        self.container.instance(Config, self.config)
        # Logging is always on: the application logger can be asked for in a constructor, and
        # Remige's lines (emails with MAIL_DRIVER=log, job errors...) are visible.
        self.container.instance(logging.Logger, _configure_logging(self.config))
        # A wrong value stops the startup; a wrong name would be ignored, so it is said here.
        for name, close in _misspelled_settings(self.config):
            logging.getLogger("remige").warning(
                "%s is not a Remige setting: did you mean %s?",
                name,
                close,
                extra={"event.name": "remige.config.unknown_setting", "remige.config.setting": name},
            )

        for provider_cls in providers:
            self.register_provider(provider_cls)
        self.boot()

    # -- provider ------------------------------------------------------------

    def register_provider(self, provider_cls: type[ServiceProvider]) -> ServiceProvider:
        """Registers a provider. If the application has already booted, calls its ``boot()`` right away."""
        provider = provider_cls(self)
        provider.register()
        self.providers.append(provider)
        if self._booted:
            provider.boot()
            self._check_modules()
        return provider

    def boot(self) -> None:
        """Calls ``boot()`` of all providers (only once)."""
        if self._booted:
            return
        self._booted = True
        self._check_modules()
        for provider in self.providers:
            provider.boot()

    def _check_modules(self) -> None:
        """Fails if a provider uses an inactive module (``schedule()``, ``listen``, ``health()``)."""
        from .modules._activation import check_hooks

        message = check_hooks(self)
        if message is not None:
            raise ConfigError(message)

    def _explain_missing(self, key: Any, requested_by: str | None) -> str | None:
        from .modules._activation import missing_service

        return missing_service(self, key, requested_by)

    # -- registration (shortcuts to the Container) ---------------------------

    def register(
        self,
        key: Callable[..., T],
        factory: Callable[..., T] | None = None,
        scope: ScopeType = "transient",
    ) -> Application:
        """Registers a service. See :meth:`Container.register`."""
        self.container.register(key, factory, scope)
        return self

    def singleton(self, key: Callable[..., T], factory: Callable[..., T] | None = None) -> Application:
        """Registers an ``app_singleton``: a single instance for the whole application."""
        return self.register(key, factory, "app_singleton")

    def scoped(self, key: Callable[..., T], factory: Callable[..., T] | None = None) -> Application:
        """Registers a ``scoped`` service: one instance per request / task / command."""
        return self.register(key, factory, "scoped")

    def transient(self, key: Callable[..., T], factory: Callable[..., T] | None = None) -> Application:
        """Registers a ``transient`` service: a new instance on every resolution."""
        return self.register(key, factory, "transient")

    def instance(self, key: Callable[..., Any], obj: object) -> Application:
        """Registers an already created object (e.g. the configuration) as an ``app_singleton``."""
        self.container.instance(key, obj)
        return self

    @contextmanager
    def override(self, key: Callable[..., Any], obj: S) -> Generator[S, None, None]:
        """Replaces a service inside the ``with`` block, then restores the original (for tests).

        Example::

            with app.override(Mailer, FakeMailer()) as mailer:
                app.resolve(Signup).sign_up("ada@example.com")
                assert mailer.sent_to("ada@example.com")
            # the real Mailer is back here
        """
        with self.container.override(key, obj) as replaced:
            yield replaced

    def resolve(self, key: Callable[..., T]) -> T:
        """Resolves a service in the current context (``scoped`` ones need an active scope)."""
        return self.container.resolve(key)

    # -- scope management ----------------------------------------------------

    @contextmanager
    def scope(self) -> Generator[Scope, None, None]:
        """Opens an isolated scope and makes it active in the current context.

        On exit it closes the ``scoped`` resources and restores the ``contextvar``.

        Example::

            with app.scope():
                service = app.resolve(UserService)
        """
        scope = Scope(self)
        with activate_scope(self, scope):
            try:
                yield scope
            finally:
                scope.close()

    @asynccontextmanager
    async def scope_async(self) -> AsyncGenerator[Scope, None]:
        """The ``async`` version of :meth:`scope`, for use with ``async with``.

        On exit it closes the ``scoped`` resources, awaiting asynchronous closes
        (``aclose()`` or a coroutine ``close()``), as async drivers need.
        """
        scope = Scope(self)
        with activate_scope(self, scope):
            try:
                yield scope
            finally:
                await scope.aclose()

    def run_in_context(self, func: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
        """Runs ``func`` inside an isolated scope, with automatic cleanup."""
        with self.scope():
            return func(*args, **kwargs)

    async def run_in_context_async(
        self, func: Callable[P, Awaitable[R]], *args: P.args, **kwargs: P.kwargs
    ) -> R:
        """Runs a coroutine ``func`` inside an isolated scope, with automatic cleanup."""
        async with self.scope_async():
            return await func(*args, **kwargs)

    # -- teardown ------------------------------------------------------------

    def shutdown(self) -> None:
        """Closes the ``app_singleton`` services (call it when the app terminates)."""
        self.container.close_singletons()

    async def shutdown_async(self) -> None:
        """The ``async`` version of :meth:`shutdown`, for clients with an asynchronous close."""
        await self.container.aclose_singletons()


def _caller_file() -> str | None:
    """The file that created the ``Application``, relative to the current folder if it is inside it."""
    filename = sys._getframe(2).f_code.co_filename  # 0: this function, 1: __init__
    if filename.startswith("<"):
        return None  # python -c, an interactive console
    try:
        relative = os.path.relpath(filename)
    except ValueError:  # on Windows, another drive
        return filename
    return filename if relative.startswith("..") else relative
