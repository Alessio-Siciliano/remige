"""L'``Application``: l'istanza che possiede il Container e apre gli scope.

A differenza di un Singleton globale, l'``Application`` è istanziabile: puoi
avere più applicazioni isolate nello stesso processo Python (utile nei test e
per configurazioni multiple).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

from .console import ConsoleApp
from .container import Container, ScopeType
from .context import _active_app, _active_scope
from .scope import Scope


class Application:
    """Istanza principale dell'applicazione: container + gestione degli scope."""

    def __init__(self) -> None:
        self.container = Container()
        #: interfaccia CLI per registrare comandi custom (``@app.console.command(...)``).
        self.console = ConsoleApp(self)

    # -- registrazione (comoda scorciatoia verso il Container) ---------------

    def register(self, name: str, factory: Callable[[], Any], scope: ScopeType = "transient") -> Application:
        """Registra un servizio. Restituisce ``self`` per il concatenamento."""
        self.container.register(name, factory, scope)
        return self

    def resolve(self, name: str) -> Any:
        """Risolve un servizio nel contesto corrente (richiede uno scope attivo per i ``scoped``)."""
        return self.container.resolve(name)

    # -- gestione dello scope ------------------------------------------------

    @contextmanager
    def scope(self) -> Iterator[Scope]:
        """Apre uno scope isolato e lo rende attivo nel contesto corrente.

        All'uscita chiude le risorse ``scoped`` e ripristina i ``contextvar``.

        Esempio::

            with app.scope():
                servizio = app.resolve("servizio")
        """
        scope = Scope(self)
        token_app = _active_app.set(self)
        token_scope = _active_scope.set(scope)
        try:
            yield scope
        finally:
            scope.close()
            _active_scope.reset(token_scope)
            _active_app.reset(token_app)

    @asynccontextmanager
    async def scope_async(self):
        """Versione ``async`` di :meth:`scope`, per usarla con ``async with``."""
        scope = Scope(self)
        token_app = _active_app.set(self)
        token_scope = _active_scope.set(scope)
        try:
            yield scope
        finally:
            scope.close()
            _active_scope.reset(token_scope)
            _active_app.reset(token_app)

    def run_in_context(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Esegue ``func`` dentro uno scope isolato, con pulizia automatica."""
        with self.scope():
            return func(*args, **kwargs)

    async def run_in_context_async(
        self, func: Callable[..., Awaitable[Any]], *args: Any, **kwargs: Any
    ) -> Any:
        """Esegue una coroutine ``func`` dentro uno scope isolato, con pulizia automatica."""
        async with self.scope_async():
            return await func(*args, **kwargs)

    # -- teardown ------------------------------------------------------------

    def shutdown(self) -> None:
        """Chiude gli ``app_singleton`` (da chiamare alla terminazione dell'app)."""
        self.container.close_singletons()
