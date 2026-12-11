"""Container dei servizi, scope e contesto di esecuzione.

- :mod:`.container`: registra i servizi per classe e li costruisce (autowiring) secondo lo scope.
- :mod:`.scope`: lo :class:`Scope`, che contiene le istanze ``scoped`` di un contesto, e i
  ``ContextVar`` che lo rendono attivo nel contesto corrente.
"""

from __future__ import annotations

from .container import VALID_SCOPES, Binding, Container, ScopeType
from .scope import Scope, activate_scope, get_active_app, get_active_scope, resolve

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
