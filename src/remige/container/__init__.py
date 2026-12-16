"""Service container, scopes and execution context.

- :mod:`.container`: registers services by class and builds them (autowiring) according to their scope.
- :mod:`.scope`: the :class:`Scope`, which holds the ``scoped`` instances of a context, and the
  ``ContextVar`` objects that make it active in the current context.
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
