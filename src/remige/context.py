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

from contextvars import ContextVar
from typing import TYPE_CHECKING

from .exceptions import NoActiveScopeError

if TYPE_CHECKING:  # solo per i type checker: evita import circolari a runtime
    from .application import Application
    from .scope import Scope

# Nessun valore di default condiviso: il default è `None`, e ogni scope viene
# impostato esplicitamente da `Application.scope()`.
_active_app: ContextVar[Application | None] = ContextVar("remige_active_app", default=None)
_active_scope: ContextVar[Scope | None] = ContextVar("remige_active_scope", default=None)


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


def get_active_app() -> Application:
    """Restituisce l'``Application`` attiva nel contesto corrente."""
    app = _active_app.get()
    if app is None:
        raise NoActiveScopeError("Nessuna Application attiva nel contesto corrente.")
    return app
