"""Decoratori per l'iniezione delle dipendenze: ``@inject`` e ``@with_db``."""

from __future__ import annotations

from .injection import inject, with_db

__all__ = ["inject", "with_db"]
