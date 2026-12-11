"""Eccezioni del framework Remige.

Tutte derivano da :class:`RemigeError`, così un'applicazione può intercettare
qualunque errore del framework con un solo ``except RemigeError``.
"""

from __future__ import annotations


class RemigeError(Exception):
    """Classe base di tutte le eccezioni di Remige."""


class ServiceNotRegisteredError(RemigeError):
    """Il servizio richiesto non è registrato e non si può costruire da solo.

    Succede con classi astratte, ``Protocol`` e tipi predefiniti (``str``, ``int``...):
    vanno registrati indicando l'implementazione o la factory.
    """


class UnresolvableDependencyError(RemigeError):
    """Un parametro del costruttore (o della factory) non si può risolvere.

    Per esempio perché non ha un'annotazione di tipo, o il suo tipo non è registrato
    e il parametro non ha un valore di default.
    """


class CircularDependencyError(RemigeError):
    """Due o più servizi dipendono l'uno dall'altro (``A -> B -> A``)."""


class ScopeMismatchError(RemigeError):
    """Un servizio dipende da un altro che vive meno di lui.

    Il caso tipico: un ``app_singleton`` che riceve una connessione ``scoped``. La
    terrebbe viva oltre la fine della richiesta, condividendola tra richieste diverse.
    """


class NoActiveScopeError(RemigeError):
    """Si è tentato di risolvere una dipendenza ``scoped`` fuori da uno scope attivo.

    Succede quando si risolve un servizio ``scoped`` (o si chiama un metodo
    ``@transactional``) senza prima essere entrati in ``app.scope()`` o
    ``app.run_in_context(...)``.
    """


class InvalidScopeError(RemigeError, ValueError):
    """È stato registrato un servizio con uno scope non valido."""


class AsyncResourceError(RemigeError, TypeError):
    """Una risorsa asincrona (es. ``commit()`` coroutine) è usata da codice sincrono.

    Succede, per esempio, decorando con ``@transactional`` una funzione ``def`` mentre
    la connessione registrata è asincrona (asyncpg, ``AsyncSession`` di SQLAlchemy, ...):
    il commit non potrebbe essere atteso. Soluzione: usare una funzione ``async def``.
    """


class ConfigError(RemigeError, ValueError):
    """Un'impostazione obbligatoria manca o ha un valore non valido."""


class UnsafePathError(RemigeError, ValueError):
    """Un percorso esce dalla cartella consentita (es. ``../../etc/passwd``).

    Lo solleva lo storage per i percorsi dei file e l'estrazione degli archivi zip
    per i nomi dei file contenuti (attacco *zip slip*).
    """


class MigrationError(RemigeError):
    """Una migrazione del database non è valida o è fallita.

    Le modifiche della migrazione fallita sono annullate; quelle eseguite prima restano.
    """


class SeederError(RemigeError):
    """Un seeder non esiste o è fallito.

    Tutto quello che i seeder hanno scritto in quell'esecuzione è annullato.
    """


class DataTransferError(RemigeError):
    """Un ``db:export``/``db:import`` (o un file SQL di un seeder) non è valido o è fallito.

    Un import fallito non lascia nulla: il file è eseguito in un'unica transazione.
    """
