"""Container dei servizi, scope e contesto di esecuzione.

- :mod:`.container`: registra le factory e risolve i servizi secondo lo scope.
- :mod:`.scope`: lo :class:`Scope`, che contiene le istanze ``scoped`` di un contesto.
- :mod:`.context`: i ``ContextVar`` che rendono attivo uno scope nel contesto corrente.
"""

from __future__ import annotations

from .container import VALID_SCOPES, Container, ScopeType
from .context import activate_scope, get_active_app, get_active_scope
from .scope import Scope

__all__ = [
    "VALID_SCOPES",
    "Container",
    "Scope",
    "ScopeType",
    "activate_scope",
    "get_active_app",
    "get_active_scope",
]
