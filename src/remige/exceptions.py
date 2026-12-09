"""Eccezioni del framework Remige.

Tutte derivano da :class:`RemigeError`, così un'applicazione può intercettare
qualunque errore del framework con un solo ``except RemigeError``.
"""

from __future__ import annotations


class RemigeError(Exception):
    """Classe base di tutte le eccezioni di Remige."""


class ServiceNotRegisteredError(RemigeError):
    """Il servizio richiesto non è registrato nel Container."""


class NoActiveScopeError(RemigeError):
    """Si è tentato di risolvere una dipendenza ``scoped`` fuori da uno scope attivo.

    Succede quando una funzione decorata con ``@inject``/``@with_db`` viene
    chiamata senza prima essere entrati in ``app.scope()`` o
    ``app.run_in_context(...)``.
    """


class InvalidScopeError(RemigeError, ValueError):
    """È stato registrato un servizio con uno scope non valido."""


class AsyncResourceError(RemigeError, TypeError):
    """Una risorsa asincrona (es. ``commit()`` coroutine) è usata da codice sincrono.

    Succede, per esempio, decorando con ``@with_db`` una funzione ``def`` mentre la
    connessione registrata è asincrona (asyncpg, ``AsyncSession`` di SQLAlchemy, ...):
    il commit non potrebbe essere atteso. Soluzione: usare una funzione ``async def``.
    """
