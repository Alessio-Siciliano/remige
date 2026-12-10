"""Isolamento del contesto di esecuzione tramite ``contextvars``.

Il cuore di Remige: lo *scope* attivo non vive sul Container (che è condiviso),
ma in un :class:`~contextvars.ContextVar`. Ogni task asincrono e ogni thread
riceve la **propria copia** di questi ContextVar, quindi due richieste
concorrenti non condividono mai le stesse istanze ``scoped``.

- asyncio copia il contesto alla creazione di ogni Task, quindi ogni task ha il
  proprio scope.
- i ContextVar sono per-thread, quindi anche con i thread l'isolamento vale.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

from ..exceptions import NoActiveScopeError

if TYPE_CHECKING:  # solo per i type checker: evita import circolari a runtime
    from ..application import Application
    from .scope import Scope


# Nessun valore di default condiviso: il default è `None`, e ogni scope viene
# impostato esplicitamente da `Application.scope()`.
_active_app: ContextVar[Application | None] = ContextVar("remige_active_app", default=None)
_active_scope: ContextVar[Scope | None] = ContextVar("remige_active_scope", default=None)


@contextmanager
def activate_scope(app: Application, scope: Scope) -> Generator[Scope, None, None]:
    """Attiva ``app`` e ``scope`` nei ``ContextVar`` per la durata del blocco ``with``."""
    token_app = _active_app.set(app)
    token_scope = _active_scope.set(scope)
    try:
        yield scope
    finally:
        _active_scope.reset(token_scope)
        _active_app.reset(token_app)


def get_active_scope() -> Scope:
    """Restituisce lo scope attivo nel contesto corrente.

    Raises:
        NoActiveScopeError: se non si è dentro ``app.scope()`` /
            ``app.run_in_context(...)``.
    """
    scope = _active_scope.get()
    if scope is None:
        raise NoActiveScopeError(
            "Nessuno scope attivo nel contesto corrente. "
            "Esegui la funzione dentro `app.scope()` o `app.run_in_context(...)`."
        )
    return scope


def resolve[T](key: Callable[..., T]) -> T:
    """Risolve un servizio nello scope attivo del contesto corrente.

    Serve dove non c'è un costruttore in cui chiedere le dipendenze: un endpoint a
    funzione, uno script. Nelle classi, preferisci dichiararle nel costruttore.

    Raises:
        NoActiveScopeError: se non si è dentro uno scope.
    """
    return get_active_scope().resolve(key)


def get_active_app() -> Application:
    """Restituisce l'``Application`` attiva nel contesto corrente."""
    app = _active_app.get()
    if app is None:
        raise NoActiveScopeError("Nessuna Application attiva nel contesto corrente.")
    return app
