"""L'``Application``: possiede il Container, carica i provider e apre gli scope.

A differenza di un Singleton globale, l'``Application`` è istanziabile: puoi
avere più applicazioni isolate nello stesso processo Python (utile nei test e
per configurazioni multiple).

Nessun modulo è attivo da solo: si attivano elencando i loro provider::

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

from .config import Config
from .console import ConsoleApp
from .container import Container, Scope, ScopeType, activate_scope
from .exceptions import ConfigError
from .modules.log import configure_logging
from .provider import ServiceProvider

T = TypeVar("T")
#: il tipo dell'oggetto passato a ``override`` (es. ``FakeMailer`` al posto di ``Mailer``).
S = TypeVar("S")
R = TypeVar("R")
P = ParamSpec("P")


class Application:
    """Istanza principale dell'applicazione: container, provider, CLI e gestione degli scope."""

    def __init__(
        self,
        providers: Iterable[type[ServiceProvider]] = (),
        config: Config | None = None,
    ) -> None:
        """Crea l'applicazione.

        Args:
            providers: i provider da caricare: quelli dei moduli da attivare (es.
                ``DatabaseProvider``) e i tuoi. Nessun modulo è attivo se non è qui.
            config: le impostazioni. Se omesse, :meth:`Config.load` legge ``.env`` (se
                esiste) e le variabili d'ambiente.
        """
        #: il file in cui è stata creata l'applicazione (es. ``bootstrap/app.py``): lo citano i
        #: messaggi che dicono di aggiungere un provider. ``None`` se non è un file.
        self.defined_in = _caller_file()
        self.container = Container()
        self.container.explain_missing = self._explain_missing
        #: le impostazioni dell'applicazione, iniettabili come ``Config``.
        self.config = config if config is not None else Config.load()
        #: interfaccia CLI: ``app.console.add(MioComando)``.
        self.console = ConsoleApp(self)
        self.providers: list[ServiceProvider] = []
        self._booted = False

        # L'Application stessa si può chiedere nel costruttore di un servizio.
        self.container.instance(Application, self)
        self.container.instance(Container, self.container)
        self.container.instance(ConsoleApp, self.console)
        self.container.instance(Config, self.config)
        # Il log è sempre acceso: il logger dell'applicazione si può chiedere nel costruttore, e
        # le righe di Remige (email di MAIL_DRIVER=log, errori dei job...) si vedono.
        self.container.instance(logging.Logger, configure_logging(self.config))

        for provider_cls in providers:
            self.register_provider(provider_cls)
        self.boot()

    # -- provider ------------------------------------------------------------

    def register_provider(self, provider_cls: type[ServiceProvider]) -> ServiceProvider:
        """Registra un provider. Se l'applicazione è già avviata, ne chiama subito ``boot()``."""
        provider = provider_cls(self)
        provider.register()
        self.providers.append(provider)
        if self._booted:
            provider.boot()
            self._check_modules()
        return provider

    def boot(self) -> None:
        """Chiama ``boot()`` di tutti i provider (una volta sola)."""
        if self._booted:
            return
        self._booted = True
        self._check_modules()
        for provider in self.providers:
            provider.boot()

    def _check_modules(self) -> None:
        """Un provider usa un modulo non attivo (``schedule()``, ``listen``, ``health()``)? Errore."""
        from .modules._activation import check_hooks

        message = check_hooks(self)
        if message is not None:
            raise ConfigError(message)

    def _explain_missing(self, key: Any, requested_by: str | None) -> str | None:
        from .modules._activation import missing_service

        return missing_service(self, key, requested_by)

    # -- registrazione (scorciatoie verso il Container) ----------------------

    def register(
        self,
        key: Callable[..., T],
        factory: Callable[..., T] | None = None,
        scope: ScopeType = "transient",
    ) -> Application:
        """Registra un servizio. Vedi :meth:`Container.register`."""
        self.container.register(key, factory, scope)
        return self

    def singleton(self, key: Callable[..., T], factory: Callable[..., T] | None = None) -> Application:
        """Registra un ``app_singleton``: una sola istanza per tutta l'applicazione."""
        return self.register(key, factory, "app_singleton")

    def scoped(self, key: Callable[..., T], factory: Callable[..., T] | None = None) -> Application:
        """Registra un servizio ``scoped``: un'istanza per richiesta / task / comando."""
        return self.register(key, factory, "scoped")

    def transient(self, key: Callable[..., T], factory: Callable[..., T] | None = None) -> Application:
        """Registra un servizio ``transient``: una nuova istanza a ogni risoluzione."""
        return self.register(key, factory, "transient")

    def instance(self, key: Callable[..., Any], obj: object) -> Application:
        """Registra un oggetto già creato (es. la configurazione) come ``app_singleton``."""
        self.container.instance(key, obj)
        return self

    @contextmanager
    def override(self, key: Callable[..., Any], obj: S) -> Generator[S, None, None]:
        """Sostituisce un servizio dentro il blocco ``with``, poi ripristina l'originale (per i test).

        Esempio::

            with app.override(Mailer, FakeMailer()) as mailer:
                app.resolve(Registrazione).registra("ada@example.com")
                assert mailer.sent_to("ada@example.com")
            # qui torna il Mailer vero
        """
        with self.container.override(key, obj) as replaced:
            yield replaced

    def resolve(self, key: Callable[..., T]) -> T:
        """Risolve un servizio nel contesto corrente (i ``scoped`` richiedono uno scope attivo)."""
        return self.container.resolve(key)

    # -- gestione dello scope ------------------------------------------------

    @contextmanager
    def scope(self) -> Generator[Scope, None, None]:
        """Apre uno scope isolato e lo rende attivo nel contesto corrente.

        All'uscita chiude le risorse ``scoped`` e ripristina i ``contextvar``.

        Esempio::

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
        """Versione ``async`` di :meth:`scope`, per usarla con ``async with``.

        All'uscita chiude le risorse ``scoped`` attendendo le chiusure asincrone
        (``aclose()`` o ``close()`` coroutine), come serve ai driver async.
        """
        scope = Scope(self)
        with activate_scope(self, scope):
            try:
                yield scope
            finally:
                await scope.aclose()

    def run_in_context(self, func: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
        """Esegue ``func`` dentro uno scope isolato, con pulizia automatica."""
        with self.scope():
            return func(*args, **kwargs)

    async def run_in_context_async(
        self, func: Callable[P, Awaitable[R]], *args: P.args, **kwargs: P.kwargs
    ) -> R:
        """Esegue una coroutine ``func`` dentro uno scope isolato, con pulizia automatica."""
        async with self.scope_async():
            return await func(*args, **kwargs)

    # -- teardown ------------------------------------------------------------

    def shutdown(self) -> None:
        """Chiude gli ``app_singleton`` (da chiamare alla terminazione dell'app)."""
        self.container.close_singletons()

    async def shutdown_async(self) -> None:
        """Versione ``async`` di :meth:`shutdown`, per i client con chiusura asincrona."""
        await self.container.aclose_singletons()


def _caller_file() -> str | None:
    """Il file che ha creato l'``Application``, relativo alla cartella corrente se ci sta dentro."""
    filename = sys._getframe(2).f_code.co_filename  # 0: questa funzione, 1: __init__
    if filename.startswith("<"):
        return None  # python -c, una console interattiva
    try:
        relative = os.path.relpath(filename)
    except ValueError:  # su Windows, un altro disco
        return filename
    return filename if relative.startswith("..") else relative
