"""Log: sempre acceso, configurato dalle impostazioni.

Chiedi un ``logging.Logger`` nel costruttore, senza attivare niente::

    class Ordini:
        def __init__(self, log: logging.Logger) -> None:
            self.log = log

        def conferma(self, numero: int) -> None:
            self.log.info("Ordine %s confermato", numero)

È il ``logging`` della libreria standard: nessuna API nuova da imparare.

L'``Application``, quando nasce, collega a un'uscita il logger dell'applicazione e quello di
Remige (``remige`` e i suoi figli: ``remige.mail``, ``remige.queue``, ...). Così un'email di
``MAIL_DRIVER=log`` o l'errore di un job si vedono anche in un progetto appena creato.

Se il logging di Python è già configurato (``logging.basicConfig()``, un ``dictConfig`` sul logger
radice, pytest), l'uscita di Remige tace e le righe vanno a quella configurazione, una volta sola.

Impostazioni:

    ``LOG_NAME``    nome del logger dell'applicazione (default: ``APP_NAME``, oppure ``app``)
    ``LOG_LEVEL``   ``DEBUG``, ``INFO``, ``WARNING``, ``ERROR``, ``CRITICAL`` (default: ``DEBUG``,
                    oppure ``INFO`` con ``APP_ENV=production``)
    ``LOG_FILE``    file in cui scrivere (default: lo standard output)
    ``LOG_FORMAT``  formato delle righe (default: data, livello, nome, messaggio)
"""

from __future__ import annotations

import logging
import sys
from typing import TextIO

from ..config import Config
from ..exceptions import ConfigError
from ..provider import ServiceProvider

DEFAULT_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"

#: il logger di Remige: i moduli scrivono nei suoi figli (``remige.mail``, ``remige.queue``, ...).
REMIGE_LOGGER = "remige"

#: il nome dell'uscita che collega Remige: la riconosce quando va sostituita.
_HANDLER_NAME = "remige"


class LogProvider(ServiceProvider):
    """Non serve più: il log è sempre acceso. Resta perché i progetti che lo elencano funzionino."""


def configure_logging(config: Config) -> logging.Logger:
    """Collega il log alle impostazioni ``LOG_*`` e restituisce il logger dell'applicazione.

    La chiama l'``Application`` quando nasce. Il logger dell'applicazione e quello di Remige
    ricevono la stessa uscita: lo standard output, oppure ``LOG_FILE``. Un'impostazione
    sbagliata ferma l'avvio con un :class:`ConfigError`.
    """
    level = _level(config)  # prima di aprire LOG_FILE: un livello sbagliato non lascia file aperti
    handler = _handler(config)
    app_logger = logging.getLogger(config.get("LOG_NAME") or config.get("APP_NAME") or "app")
    for logger in (logging.getLogger(REMIGE_LOGGER), app_logger):
        _attach(logger, handler)
        logger.setLevel(level)
        # le righe proseguono verso il logger radice: se qualcuno l'ha configurato, vanno lì
        logger.propagate = True
    return app_logger


def _unless_configured(record: logging.LogRecord) -> bool:
    """Il filtro dell'uscita di Remige: scrive solo se nessuno ha configurato il logger radice.

    Si guarda a ogni riga, non una volta sola: un ``logging.basicConfig()`` chiamato dopo aver
    creato l'``Application`` prende il posto dell'uscita di Remige.
    """
    return not logging.getLogger().handlers


def _level(config: Config) -> int:
    """``LOG_LEVEL``; senza, ``DEBUG`` in sviluppo (si vede tutto) e ``INFO`` in produzione."""
    production = config.get_str("APP_ENV", "local").lower() == "production"
    name = config.get_str("LOG_LEVEL", "INFO" if production else "DEBUG").upper()
    level = logging.getLevelNamesMapping().get(name)
    if level is None:
        raise ConfigError(f"LOG_LEVEL '{name}' non valido. Ammessi: DEBUG, INFO, WARNING, ERROR, CRITICAL.")
    return level


def _handler(config: Config) -> logging.Handler:
    """Dove vanno le righe: ``LOG_FILE``, altrimenti lo standard output, con ``LOG_FORMAT``."""
    log_file = config.get("LOG_FILE")
    handler: logging.Handler = (
        logging.FileHandler(log_file, encoding="utf-8") if log_file else _StdoutHandler()
    )
    handler.setFormatter(logging.Formatter(config.get_str("LOG_FORMAT", DEFAULT_FORMAT)))
    handler.addFilter(_unless_configured)
    handler.set_name(_HANDLER_NAME)
    return handler


class _StdoutHandler(logging.StreamHandler[TextIO]):
    """Scrive sullo standard output di adesso, non su quello di quando è nata.

    Se qualcuno sostituisce ``sys.stdout`` (un server che lo reindirizza, i test), le righe
    seguono. È come fa Python con ``logging.lastResort`` per lo standard error.
    """

    def __init__(self) -> None:
        super().__init__(sys.stdout)

    @property
    def stream(self) -> TextIO:
        return sys.stdout

    @stream.setter
    def stream(self, value: TextIO) -> None:
        pass  # segue sempre sys.stdout


def _attach(logger: logging.Logger, handler: logging.Handler) -> None:
    """Mette ``handler`` su ``logger`` al posto di quello messo prima da Remige.

    Un'altra ``Application`` nello stesso processo (i test, un comando lanciato dal codice) non
    raddoppia le righe.
    """
    for old in [h for h in logger.handlers if h.get_name() == _HANDLER_NAME]:
        logger.removeHandler(old)
        old.close()
    logger.addHandler(handler)
