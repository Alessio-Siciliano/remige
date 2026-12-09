"""Integrazione web: middleware ASGI che apre uno scope Remige per ogni richiesta.

Uso::

    from remige.http import RemigeMiddleware
"""

from __future__ import annotations

from .asgi import RemigeMiddleware

__all__ = ["RemigeMiddleware"]
