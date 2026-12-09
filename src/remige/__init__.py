"""Remige — framework Python modulare, leggero e stile Laravel.

Dependency injection a decoratori con scope isolati per contesto (``contextvars``).

Esempio minimo::

    from remige import Application, inject

    app = Application()
    app.register("saluto", lambda: "Ciao da Remige!", scope="app_singleton")

    @inject("saluto")
    def main(saluto=None):
        print(saluto)

    app.run_in_context(main)
"""

from __future__ import annotations

from .application import Application
from .console import ConsoleApp
from .container import VALID_SCOPES, Container, Scope, ScopeType, get_active_app, get_active_scope
from .decorators import inject, with_db
from .exceptions import (
    AsyncResourceError,
    InvalidScopeError,
    NoActiveScopeError,
    RemigeError,
    ServiceNotRegisteredError,
)

__version__ = "0.1.0.dev1"

__all__ = [
    "Application",
    "Container",
    "ConsoleApp",
    "Scope",
    "ScopeType",
    "VALID_SCOPES",
    "inject",
    "with_db",
    "get_active_scope",
    "get_active_app",
    "RemigeError",
    "ServiceNotRegisteredError",
    "NoActiveScopeError",
    "InvalidScopeError",
    "AsyncResourceError",
    "__version__",
]
