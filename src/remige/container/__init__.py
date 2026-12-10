"""Container dei servizi, scope e contesto di esecuzione.

- :mod:`.container`: registra i servizi per classe e li costruisce (autowiring) secondo lo scope.
- :mod:`.scope`: lo :class:`Scope`, che contiene le istanze ``scoped`` di un contesto.
- :mod:`.context`: i ``ContextVar`` che rendono attivo uno scope nel contesto corrente.
"""

from __future__ import annotations

from .container import VALID_SCOPES, Binding, Container, ScopeType
from .context import activate_scope, get_active_app, get_active_scope, resolve
from .scope import Scope

__all__ = [
    "VALID_SCOPES",
    "Binding",
    "Container",
    "Scope",
    "ScopeType",
    "activate_scope",
    "get_active_app",
    "get_active_scope",
    "resolve",
]
