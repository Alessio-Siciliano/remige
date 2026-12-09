"""Container delle dipendenze.

Registra *factory* indicizzate per nome e le risolve secondo lo *scope*
richiesto. Il Container è **condiviso** per tutta l'``Application`` e contiene
solo stato sicuro da condividere:

- ``_factories``: le factory registrate (sola lettura dopo il bootstrap);
- ``_app_singletons``: le istanze ``app_singleton`` (una per Application).

Lo stato ``scoped`` NON vive qui: vive nello :class:`~remige.container.scope.Scope`
legato al contesto di esecuzione corrente (vedi :mod:`remige.container.context`).
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal

from .._lifecycle import close_async, close_sync
from ..exceptions import InvalidScopeError, ServiceNotRegisteredError

if TYPE_CHECKING:
    from .scope import Scope

#: I tre cicli di vita supportati da una dipendenza.
ScopeType = Literal["transient", "scoped", "app_singleton"]

VALID_SCOPES: tuple[str, ...] = ("transient", "scoped", "app_singleton")


class Container:
    """Container di dipendenze istanziabile, con gestione esplicita degli scope."""

    def __init__(self) -> None:
        self._factories: dict[str, tuple[Callable[[], Any], ScopeType]] = {}
        self._app_singletons: dict[str, Any] = {}
        # Protegge la creazione pigra dei singleton quando si usano i thread.
        self._lock = threading.Lock()

    # -- registrazione -------------------------------------------------------

    def register(self, name: str, factory: Callable[[], Any], scope: ScopeType = "transient") -> Container:
        """Registra un servizio indicandone la factory e lo scope.

        Returns:
            Il Container stesso, per permettere il concatenamento (fluent API).
        """
        if scope not in VALID_SCOPES:
            raise InvalidScopeError(
                f"Scope '{scope}' non valido per il servizio '{name}'. Ammessi: {', '.join(VALID_SCOPES)}."
            )
        if not callable(factory):
            raise TypeError(f"La factory del servizio '{name}' deve essere callable.")
        self._factories[name] = (factory, scope)
        return self

    def is_registered(self, name: str) -> bool:
        """``True`` se il servizio è registrato."""
        return name in self._factories

    def scope_of(self, name: str) -> ScopeType:
        """Lo scope con cui è registrato il servizio."""
        try:
            return self._factories[name][1]
        except KeyError:
            raise ServiceNotRegisteredError(f"Servizio '{name}' non registrato nel Container.") from None

    # -- risoluzione ---------------------------------------------------------

    def resolve(self, name: str, scope: Scope | None = None) -> Any:
        """Risolve e restituisce la dipendenza secondo il suo scope.

        Args:
            name: nome del servizio.
            scope: lo scope attivo (necessario per i servizi ``scoped``). Se
                ``None`` viene preso quello del contesto corrente.
        """
        try:
            factory, scope_type = self._factories[name]
        except KeyError:
            raise ServiceNotRegisteredError(f"Servizio '{name}' non registrato nel Container.") from None

        # 1. app_singleton: unica per l'istanza dell'Application (creazione thread-safe).
        if scope_type == "app_singleton":
            with self._lock:
                if name not in self._app_singletons:
                    self._app_singletons[name] = factory()
                return self._app_singletons[name]

        # 2. scoped: unica per il ciclo di vita del contesto/richiesta corrente.
        if scope_type == "scoped":
            if scope is None:
                from .context import get_active_scope  # import pigro: evita cicli

                scope = get_active_scope()
            return scope.get_or_create(name, factory)

        # 3. transient: nuova istanza a ogni richiesta.
        return factory()

    # -- teardown ------------------------------------------------------------

    def close_singletons(self) -> None:
        """Chiude gli ``app_singleton`` che espongono ``close()`` (fine vita Application)."""
        for name, instance in self._pop_singletons():
            close_sync(name, instance)

    async def aclose_singletons(self) -> None:
        """Versione ``async`` di :meth:`close_singletons`, per i client con chiusura asincrona."""
        for name, instance in self._pop_singletons():
            await close_async(name, instance)

    def _pop_singletons(self) -> list[tuple[str, Any]]:
        """Svuota gli ``app_singleton`` e li restituisce in ordine inverso di creazione."""
        with self._lock:
            singletons = list(reversed(self._app_singletons.items()))
            self._app_singletons.clear()
        return singletons
